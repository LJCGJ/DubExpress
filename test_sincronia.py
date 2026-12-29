"""Regressões de sincronia, pausas e seleção de tomadas.

Os testes usam sinais artificiais e um sintetizador simulado.
"""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import dub
import motor


def som(ms):
    t = np.arange(round(ms * motor.SR / 1000)) / motor.SR
    return (0.15 * np.sin(2 * np.pi * 210 * t)).astype("f")


def silencio(ms):
    return np.zeros(round(ms * motor.SR / 1000), dtype="f")


def fala(id_, inicio, fim, estilo="auto"):
    return dict(segment_id=id_, start=inicio, end=fim, character_id="LIA",
                target_text="Você veio?", estilo=estilo)


class RevisaoDubExpress(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name)

    def montar(self, nome, linhas, *opcoes):
        entrada = self.raiz / "cena.json"
        saida = self.raiz / nome
        dub.json_gravar(entrada, linhas)
        args = dub.parser().parse_args([str(entrada), str(saida), *map(str, opcoes)])
        with contextlib.redirect_stdout(io.StringIO()):
            dub.executar(args)
        return dub.json_ler(saida / "relatorio.json")

    def test_continuacao_usa_tomada_inteira(self):
        partes = [fala("A", 0, .6, "tenso"), fala("B", .8, 1.8, "urgente")]
        partes[1]["continuacao_de"] = "A"
        with patch("neural.Neural") as modelo:
            gerar = modelo.return_value.gerar
            gerar.return_value = som(1700)
            item, = self.montar("continua", partes, "--neural", "--tomadas", "1")
        gerar.assert_called_once()
        self.assertEqual(gerar.call_args.args[0], "Você veio? Você veio?")
        self.assertEqual(item["segmentos_origem"], ["A", "B"])
        self.assertEqual(item["estilo"], "tenso")
        self.assertEqual(item["fim"], 1.8)
        self.assertTrue(item["audio"])

    def test_recusa_continuacao_indevida(self):
        for alteracao in ({"character_id":"OUTRO"}, {"start":.3}, {"overlapped":True},
                          {"continuacao_de":"sem_id"}, {"kind":"singing"}):
            partes = [fala("A", 0, .6), fala("B", .8, 1.8)]
            partes[1]["continuacao_de"] = "A"
            partes[1].update(alteracao)
            with self.assertRaises(ValueError):
                dub.agrupar_continuacoes(partes)

    def test_desvios_na_guia(self):
        motor.salvar(self.raiz/"A.wav", som(620))
        guia = self.raiz/"guia.wav"
        motor.salvar(guia, som(1000))
        item, = self.montar("desvios", [fala("A", 0, 1)], "--wavs", self.raiz, "--guia", guia)
        self.assertEqual(item["inicio_ms"], 60)
        self.assertLessEqual(item["desvio_inicio_ms"], 60)
        self.assertLess(item["desvio_fim_ms"], 0)
        html = (self.raiz/"desvios"/"painel.html").read_text(encoding="utf-8")
        self.assertIn("diferença para a guia", html)

    def test_guia_alinha_inicio(self):
        """Com guia, o sinal deve entrar perto de 450 ms, com margem de 30 ms."""
        guia = self.raiz / "guia.wav"
        motor.salvar(guia, np.r_[silencio(450), som(920), silencio(130)])
        motor.salvar(self.raiz / "D.wav", som(880))
        inicios = []
        for pasta, extra in [("sem", []), ("com", ["--guia", guia])]:
            self.montar(pasta, [fala("D", 0, 1.5)], "--wavs", self.raiz, *extra)
            y = motor.ler(self.raiz / pasta / "previa.wav")
            inicios.append(1000 * np.flatnonzero(abs(y) > .005)[0] / motor.SR)
        self.assertLess(inicios[0], 5)
        self.assertAlmostEqual(inicios[1], 450, delta=30)

    def test_fala_recusada_nao_reserva_tempo(self):
        """B sobrepõe A e C. A termina antes de C e B ficou fora da prévia."""
        cena = [fala("A", 0, 1), fala("B", .8, 2), fala("C", 1.6, 2.4)]
        for i in "ABC":
            motor.salvar(self.raiz / (i + ".wav"), som(720))
        a, b, c = self.montar("saida", cena, "--wavs", self.raiz)
        self.assertTrue(a["audio"])
        self.assertFalse(b["audio"])
        self.assertTrue(c["audio"], "A janela rejeitada de B bloqueou C sem áudio concorrente.")

    def test_falta_de_arquivo_nao_ocupa_janela(self):
        cena = [fala("A", 0, 1), fala("B", .8, 2)]
        motor.salvar(self.raiz / "B.wav", som(990))
        a, b = self.montar("saida", cena, "--wavs", self.raiz)
        self.assertFalse(a["audio"])
        self.assertTrue(b["audio"])
        self.assertNotIn("expressao", b)

    def test_roteiro_ainda_informa_sobreposicoes(self):
        cena = [fala("A", 0, 1), fala("B", .8, 2), fala("C", 1.6, 2.4)]
        linhas = self.montar("texto", cena, "--roteiro")
        self.assertEqual([any("Sobreposição" in a for a in r["avisos"]) for r in linhas],
                         [False, True, True])

    def test_pausa_igual_na_guia_e_na_tomada(self):
        for duracao, esperado in [(210, 1), (260, 2)]:
            with self.subTest(duracao=duracao):
                x = np.r_[som(360), silencio(duracao), som(320)]
                _, info, avisos = motor.posicionar(x, len(x), x)
                self.assertEqual(info["blocos"], esperado)
                self.assertEqual(avisos, [])

    def test_tomada_sem_pausa_extra(self):
        """A guia é contínua e só a primeira opção contém 320 ms de silêncio."""
        interrompida = np.r_[som(360), silencio(320), som(320)]
        opcoes = [("interrompida", interrompida), ("continua", som(980))]
        _, nome, *_ = dub.escolher(opcoes, motor.SR, som(1000))
        self.assertEqual(nome, "continua", "A pausa extra teve vantagem por preencher a janela.")

    def test_intensidade_da_tomada_escolhida(self):
        """O relatório deve reproduzir o parâmetro enviado para a tomada selecionada."""
        with patch("neural.Neural") as modelo:
            gerar = modelo.return_value.gerar
            gerar.side_effect = [som(620), som(990)]
            linha, = self.montar("neural", [fala("N", 0, 1, "urgente")],
                                  "--neural", "--tomadas", "2")
        self.assertEqual(linha["tomada"], "N_t2")
        self.assertEqual(linha["expressao_solicitada"], .72)
        painel = (self.raiz / "neural" / "painel.html").read_text(encoding="utf-8")
        self.assertIn("intensidade aplicada 0.65", painel)
        aplicada = gerar.call_args_list[1].args[2]
        self.assertAlmostEqual(linha["expressao"], aplicada, places=4,
                               msg="O relatório registrou a intensidade inicial.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
