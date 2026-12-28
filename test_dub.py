import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import numpy as np
import dub
import motor as m


def sinal(s, f=187):
    return (.12*np.sin(2*np.pi*f*np.arange(round(s*m.SR))/m.SR)).astype("f")


def pausa(s):
    return np.zeros(round(s*m.SR), dtype="f")


class Testes(TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.p = Path(t.name)
        self.src = self.p/"dub"
        self.out = self.p/"saida"
        self.src.mkdir()
        (self.src/"audio_cache").mkdir()
        self.linhas = [dict(segment_id="A", character_id="c1", audio_hash="abc",
                            start=.5, end=1.5, target_text="Eu voltei."),
                       dict(segment_id="B", character_id="c2", audio_hash="def",
                            start=2., end=3., target_text="Já é tarde!")]
        dub.json_gravar(self.src/"project.json", {"separated": False})
        self.montar()

    def montar(self):
        dub.json_gravar(self.src/"segments.json", self.linhas)

    def rodar(self, *opcoes):
        a = dub.parser().parse_args([str(self.src), str(self.out), *opcoes])
        return dub.executar(a)

    def cache(self, nome, x):
        m.salvar(self.src/"audio_cache"/f"{nome}.wav", x)

    def test_atempo_real(self):
        y, taxa = m.encaixar(sinal(1.04), m.SR)
        self.assertLessEqual(len(y), m.SR)
        self.assertLessEqual(taxa, 1.08)
        self.assertGreaterEqual(len(y), len(sinal(1.04))/1.08)
        freq = np.argmax(abs(np.fft.rfft(y)))*m.SR/len(y)
        self.assertAlmostEqual(freq, 187, delta=3)

    def test_rejeita_sem_truncar(self):
        with self.assertRaises(ValueError):
            m.encaixar(sinal(1.09), m.SR)

    def test_pausa_interna(self):
        guia = np.r_[pausa(.1), sinal(.6), pausa(.5), sinal(.6), pausa(.2)]
        x = np.r_[sinal(.54), pausa(.28), sinal(.54)]
        y, r, _ = m.posicionar(x, len(guia), guia)
        self.assertEqual(len(y), len(guia))
        self.assertEqual(r["blocos"], 2)
        self.assertFalse(np.any(y[int(.8*m.SR):int(1.15*m.SR)]))
        self.assertTrue(np.any(y[int(1.25*m.SR):int(1.5*m.SR)]))

    def test_dinamica(self):
        x = sinal(1)
        g = np.r_[sinal(.5)*.25, sinal(.5)]
        y = m.dinamica(x,g)
        self.assertGreater(m.rms(y[15000:]),m.rms(y[:9000]))
        self.assertLessEqual(m.rms(y)/m.rms(x), 1.414)

    def test_nunca_reutiliza_pendente(self):
        self.linhas[0]["pending_audio"] = True
        self.montar()
        self.cache("abc", sinal(.98))
        self.assertEqual(self.rodar(), 2)
        self.assertFalse((self.out/"previa.wav").exists())

    def test_sem_deriva_e_sem_alterar_fonte(self):
        self.cache("abc", sinal(1.4))
        self.cache("def", sinal(.89))
        antes = {p:p.read_bytes() for p in self.src.rglob("*") if p.is_file()}
        self.assertEqual(self.rodar(), 2)
        x = m.ler(self.out/"previa.wav")
        self.assertEqual(len(x), 3*m.SR)
        self.assertFalse(x[:2*m.SR].any())
        self.assertTrue(x[2*m.SR:2*m.SR+30].any())
        self.assertEqual(antes, {p:p.read_bytes() for p in self.src.rglob("*") if p.is_file()})

    def test_sobreposicao(self):
        self.linhas[1]["start"] = 1.3
        self.montar()
        self.cache("abc", sinal(.95))
        self.cache("def", sinal(.79))
        self.assertEqual(self.rodar(), 2)
        self.assertFalse(m.ler(self.out/"previa.wav")[m.SR*3//2:].any())

    def test_escolha(self):
        _, nome, *_ = dub.escolher([("longa", sinal(2)), ("curta", sinal(.4)),
                                   ("boa", sinal(.96))], m.SR, None)
        self.assertEqual(nome, "boa")

    def test_silencio(self):
        with self.assertRaises(ValueError):
            m.recorte(pausa(.3))

    def test_srt(self):
        p = self.p/"teste.srt"
        p.write_text("1\n00:01:05,123 --> 00:01:07,345\nOi!\n", encoding="utf8")
        self.assertEqual(dub.importar(p)[1][0]["start"], 65.123)

    def test_id_inseguro(self):
        self.linhas[0]["segment_id"] = "../errado"
        self.montar()
        with self.assertRaises(ValueError):
            dub.importar(self.src)

    def test_varios_personagens(self):
        with self.assertRaises(ValueError):
            dub.referencias(self.linhas, None, False)
        with self.assertRaises(ValueError):
            dub.referencias(self.linhas, self.p/"mapa.json", False)

    def test_adapter_simulado(self):
        for c in ("c1", "c2"):
            m.salvar(self.p/f"{c}.wav", sinal(.8))
        mapa = self.p/"vozes.json"
        dub.json_gravar(mapa, {"c1":"c1.wav", "c2":"c2.wav"})
        with patch("neural.Neural") as fake:
            fake.return_value.gerar.return_value = sinal(.95)
            self.assertEqual(self.rodar("--neural", "--vozes", str(mapa), "--autorizo-vozes"), 0)
            chamadas = fake.return_value.gerar.call_args_list
            self.assertEqual([c.args[1].name for c in chamadas], ["c1.wav"]*2 + ["c2.wav"]*2)
            self.assertGreater(chamadas[-1].args[2], chamadas[0].args[2])

    def test_referencias_por_interpretacao(self):
        mapa = self.p/"vozes.json"
        for nome in ["ana", "ana_urgente", "bia"]:
            m.salvar(self.p/f"{nome}.wav", sinal(1.5))
        dub.json_gravar(mapa, {"c1":{"natural":"ana.wav","urgente":"ana_urgente.wav"},
                               "c2":"bia.wav"})
        self.linhas[0]["estilo"] = "urgente"
        self.linhas.append(dict(segment_id="C", character_id="c1", start=4., end=5.,
                                target_text="Tudo bem?", estilo="curioso"))
        self.montar()
        with patch("neural.Neural") as fake:
            fake.return_value.gerar.return_value = sinal(.94)
            self.assertEqual(self.rodar("--neural", "--vozes", str(mapa),
                                        "--autorizo-vozes", "--tomadas", "1"), 0)
        calls = fake.return_value.gerar.call_args_list
        self.assertEqual([x.args[1].name for x in calls], ["ana_urgente.wav","bia.wav","ana.wav"])
        rel = dub.json_ler(self.out/"relatorio.json")
        self.assertEqual([x["referencia_estilo"] for x in rel], ["urgente","natural","natural"])

    def test_auto_seleciona_so_estilos_configurados(self):
        perfil = {"natural":"a", "curioso":"b", "urgente":"c", "tenso":"d", "contido":"e"}
        for texto, valor, esperado in [("Oi?", .5, "b"),("Ei!", .54, "c"),
                                       ("Oi.", .68, "d"),("Oi.", .38, "e"),("Oi.", .5, "a")]:
            self.assertEqual(dub.referencia_da_fala(perfil, "auto", texto, valor)[0], esperado)
        self.assertEqual(dub.referencia_da_fala(perfil, "natural", "Ei!", .72)[0], "a")

    def test_perfil_invalido_antes_de_carregar_motor(self):
        mapa = self.p/"mapa.json"
        m.salvar(self.p/"a.wav", sinal(1.5))
        for perfil in [{"urgente":"a.wav"}, {"natural":"a.wav","tenso":"sumiu.wav"},
                       {"natural":"a.wav","errado":"a.wav"}, {"natural":42}]:
            dub.json_gravar(mapa, {"c1":perfil, "c2":"a.wav"})
            with self.assertRaises(ValueError):
                dub.referencias(self.linhas, mapa, True)

    def test_avisa_se_dois_personagens_usam_mesma_gravacao(self):
        mapa = self.p/"mapa.json"
        m.salvar(self.p/"a.wav", sinal(1.5))
        dub.json_gravar(mapa, {"c1":"a.wav","c2":"./a.wav"})
        with patch("neural.Neural") as fake:
            fake.return_value.gerar.return_value = sinal(.95)
            self.rodar("--neural", "--vozes", str(mapa), "--autorizo-vozes")
        for fala in dub.json_ler(self.out/"relatorio.json"):
            self.assertTrue(any("compartilhada" in a for a in fala["avisos"]))

    def test_onnx_sem_referencia_nao_usa_voz_generica(self):
        self.linhas = self.linhas[:1]
        self.montar()
        with self.assertRaisesRegex(ValueError, "referências"):
            self.rodar("--neural", "--modelo-onnx", str(self.p))

    def test_onnx_avanca_para_tomada_seguinte(self):
        self.linhas = self.linhas[:1]
        self.montar()
        mapa = self.p/"mapa.json"
        m.salvar(self.p/"fala.wav", sinal(1.5))
        dub.json_gravar(mapa, {"c1":"fala.wav"})
        with patch("neural_onnx.NeuralOnnx") as fake:
            fake.return_value.gerar.side_effect = [ValueError("sem término"), sinal(.95)]
            self.assertEqual(self.rodar("--neural", "--modelo-onnx", str(self.p),
                                        "--vozes", str(mapa), "--autorizo-vozes"), 0)
        item, = dub.json_ler(self.out/"relatorio.json")
        self.assertEqual(item["tomada"], "A_t2")
        self.assertTrue(any("sem término" in a for a in item["avisos"]))

    def test_protege_projeto(self):
        self.out = self.src/"nova"
        with self.assertRaises(ValueError):
            self.rodar()


    def test_rejeitada_disponivel_para_escuta(self):
        self.cache("abc", sinal(1.3))
        self.assertEqual(self.rodar(), 2)
        self.assertTrue((self.out/"trechos"/"A_antes.wav").exists())
        self.assertFalse((self.out/"previa.wav").exists())

    def test_roteiro_nao_injeta_html(self):
        self.linhas[0]["target_text"] = "<script>alert(0)</script>"
        self.montar()
        self.assertEqual(self.rodar("--roteiro"), 0)
        html = (self.out/"painel.html").read_text(encoding="utf8")
        self.assertNotIn("<script>alert", html)

    def test_bloqueia_video_sem_mapeamento(self):
        s = self.p/"legenda.srt"
        s.write_text("1\n00:00:01,000 --> 00:00:03,000\nOi!\n", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "personagens"):
            dub.executar(dub.parser().parse_args([str(s), str(self.out), "--neural"]))
