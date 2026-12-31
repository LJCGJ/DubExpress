"""Testes locais de seleção e sincronia sem modelos ou vozes pessoais."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from cache import Melhores, contexto_voz
from dub import selecionar
from interpretacao import Audicao, contorno, pm, refinar_entradas
from motor import SR, salvar


def tom(inicio=150, fim=150, duracao=1.):
    hz = np.linspace(inicio, fim, round(SR*duracao))
    return (.18 * np.sin(2*np.pi*np.cumsum(hz)/SR)).astype("f")


def escolher(opcoes, audicao, **kw):
    for nome, x in opcoes:
        audicao.medir(nome, x)
    return selecionar(opcoes, kw.pop("notas", {}), .85, 6, SR, None, 1.08, audicao=audicao, **kw)[0][1]


class Selecao(unittest.TestCase):
    def test_voz_do_personagem_desempata_sem_afrouxar_pronuncia(self):
        a = Audicao(None, lambda x: np.array([1., 0.]) if x is familiar else np.array([0., 1.]),
                    np.array([1., 0.]))
        familiar = tom(170)
        opcoes = [("outra", tom()), ("mesma", familiar)]
        self.assertEqual(escolher(opcoes, a), "mesma")
        self.assertEqual(escolher(opcoes, a, notas={"mesma": .2, "outra": 1.}), "outra")

    def test_medida_ausente_nao_pune_tomada(self):
        a = Audicao(None, Mock(side_effect=[None, np.array([1., 0.])]), np.array([1., 0.]))
        self.assertEqual(escolher([("a", tom()), ("b", tom())], a), "a")

    def test_firme_tem_prioridade_mesmo_quando_a_instavel_tem_o_estilo_pedido(self):
        self.assertEqual(escolher([("a", tom()), ("b", tom())], Audicao(None),
                                  fracas={"a"}, casadas={"a"}), "b")

    def test_cache_separa_referencias_homonimas_e_cenas(self):
        with tempfile.TemporaryDirectory() as d:
            pasta = Path(d)
            cache = Melhores(pasta / "cache")
            a, b = [pasta / n / "voz.wav" for n in ("projeto1", "projeto2")]
            for p, hz in ((a, 150), (b, 180)):
                p.parent.mkdir()
                salvar(p, tom(hz))
            ca, cb = contexto_voz(a, tom()), contexto_voz(b, tom())
            cache.guardar("J", "Sim!", b, palavras=1.)
            self.assertIsNone(cache.obter("J", "Sim!", ca))
            cache.guardar("J", "Sim!", a, contexto=ca)
            self.assertIsNone(cache.obter("J", "Sim!", cb))
            self.assertIsNone(cache.obter("J", "Sim!", contexto_voz(a, tom(180))))
            self.assertIsNotNone(cache.obter("J", "Sim!", ca))


@unittest.skipUnless(pm, "requer praat-parselmouth")
class Entonacao(unittest.TestCase):
    def test_fala_ascendente_vence_a_descendente_mesmo_em_outro_registro(self):
        a = Audicao(tom(180, 260))
        opcoes = [("cai", tom(190, 120)), ("sobe", tom(120, 190))]
        self.assertEqual(escolher(opcoes, a), "sobe")
        self.assertEqual(escolher(opcoes, a, fracas={"sobe"}), "cai")

    def test_silencio_e_fala_curta_nao_geram_nota(self):
        self.assertIsNone(contorno(np.zeros(SR)))
        self.assertIsNone(contorno(tom(duracao=.20)))

    def test_melodia_limitada_com_a_mesma_duracao(self):
        from timbre import ajustar
        x = np.pad(tom(185, 145), (3000, 4000))
        y, d = ajustar(x, tom(130, 200), seguir=True)
        self.assertEqual(len(y), len(x))
        self.assertLessEqual(abs(d["inclinacao_st"]), 1.5)
        self.assertLess(d["erro_depois_st"], d["erro_antes_st"])
        self.assertFalse(y[:3000].any() or y[-4000:].any())

    def test_rejeita_transformacao_que_nao_melhora(self):
        from timbre import ajustar
        x = tom(180, 140)
        with patch("timbre._transpor", return_value=x.copy()):
            _, d = ajustar(x, tom(130, 200), seguir=True)
        self.assertNotIn("inclinacao_st", d)

    def entrada(self, ruido, ouvir=None, **dados):
        x = np.r_[ruido, np.zeros(SR*2), tom(170, 240)]
        linha = dict(start=0., end=len(x)/SR, source_text="Are you okay?", **dados)
        refinar_entradas([linha], x, ouvir)
        return linha

    def test_ruido_breve_antes_da_pausa(self):
        linha = self.entrada(.3*tom(duracao=.13))
        self.assertAlmostEqual(linha["start"], 2., delta=.05)
        self.assertEqual(linha["end"], 3.13)

    def test_preserva_direcao_e_guias_duvidosas(self):
        for item in ("direcao", "reviewed", "overlapped", "guia_inicio", "inicio_do_ator"):
            self.assertEqual(self.entrada(.3*tom(duracao=.13), **{item: True})["start"], 0.)
        self.assertEqual(self.entrada(tom())["start"], 0.)

    def test_entrada_ambigua_exige_frase_inteira_no_fim_e_nada_antes(self):
        for reconhecido in (["Are you?", ""], ["Are you okay?", "Hey!"]):
            self.assertEqual(self.entrada(tom(), Mock(side_effect=reconhecido))["start"], 0.)
        linha = self.entrada(tom(), Mock(side_effect=["Are you okay?", ""]))
        self.assertTrue(linha["entrada_automatica"]["confirmada_por_texto"])


class Pausas(unittest.TestCase):
    def test_aproveita_silencio_interno_sem_acelerar_ou_atrasar_a_resposta(self):
        from motor import posicionar
        guia = np.r_[tom(duracao=.4), np.zeros(round(.5*SR)), tom(duracao=.6)]
        x = np.r_[tom(duracao=.56), np.zeros(round(.3*SR)), tom(duracao=.6)]
        with self.assertRaises(ValueError):
            posicionar(x, len(guia), guia)
        y, info, avisos = posicionar(x, len(guia), guia, ate_o_fim=True)
        self.assertEqual((len(y), info["blocos"], info["taxa"]), (len(guia), 2, 1.))
        self.assertTrue(avisos)
        self.assertFalse(y[round(.6*SR):round(.88*SR)].any())
        self.assertTrue(y[round(.9*SR):round(.93*SR)].any())


class Auditoria(unittest.TestCase):
    def test_sem_reconhecimento_nao_publica_cem_por_cento(self):
        from completo import resumo
        fala = dict(id="a", audio=True, avisos=[], tom_instavel_final=True)
        dados = resumo([fala], [])
        self.assertIsNone(dados["entendimento_medio"])
        self.assertEqual(dados["tom_instavel_final"], ["a"])
        self.assertEqual(resumo([dict(fala, palavras=0.)], [])["entendimento_medio"], 0.)
