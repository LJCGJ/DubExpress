"""Testes de integração com dados sintéticos e síntese simulada."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import dub
import exportar
import motor
from test_sincronia import som, silencio, fala


class Projeto(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.raiz = Path(temp.name)
        self.fonte = self.raiz / "p"
        self.fonte.mkdir()
        self.linhas = [fala("A", 0, 1), fala("B", 1.5, 2.5)]
        self.meta = {"separated": True, "background_path": "fundo.wav"}
        self.elenco = [dict(character_id="LIA", name="Lia <script>", voice_id="pf_dora")]
        self.mapa = self.raiz / "vozes.json"
        dub.json_gravar(self.mapa, {"LIA":"lia.wav"})
        motor.salvar(self.raiz/"lia.wav", som(1250))

    def rodar(self, nome, *opcoes, codigo=0):
        for arq, obj in [("project", self.meta), ("characters", self.elenco), ("segments", self.linhas)]:
            dub.json_gravar(self.fonte/(arq+".json"), obj)
        destino = self.raiz / nome
        args = dub.parser().parse_args([str(self.fonte), str(destino), *map(str, opcoes)])
        self.assertEqual(dub.executar(args), codigo)
        return dub.json_ler(destino/"relatorio.json")

    def test_elenco_duvidas_lacunas_e_avisos(self):
        self.linhas[0].update(speaker_status="unknown", dub_end=1.6, source_text="<img src=x>")
        self.linhas[1].update(speaker_status="uncertain", reviewed=True)
        self.meta["unrecognized"] = [[2.6, 3]]
        a, b = self.rodar("rev", "--roteiro")
        self.assertTrue(a["confirmar_personagem"])
        self.assertFalse(b["confirmar_personagem"])
        self.assertTrue(any("avançou" in av for av in a["avisos"]))
        resumo = dub.json_ler(self.raiz/"rev"/"resumo.json")
        self.assertEqual(resumo["personagens"][0]["confirmar"], 1)
        self.assertEqual(resumo["sem_transcricao"], [[2.6, 3]])
        painel = (self.raiz/"rev"/"painel.html").read_text(encoding="utf-8")
        self.assertNotIn("<img src=x>", painel)
        self.assertIn("Lia &lt;script&gt;", painel)

    def test_folga_sem_deslocar_proxima(self):
        for nome, ms in [("A", 1140), ("B", 800)]:
            motor.salvar(self.raiz/(nome+".wav"), som(ms))
        a, b = self.rodar("teste", "--wavs", self.raiz, "--folga-ms", 200)
        self.assertEqual(a["extensao_ms"], 140)
        self.assertEqual(a["taxa"], 1)
        self.assertEqual(b["inicio"], 1.5)
        audio = motor.ler(self.raiz/"teste"/"previa.wav")
        self.assertFalse(audio[round(1.14*motor.SR):int(1.5*motor.SR)].any())
        self.assertIn("00:00:01,140", (self.raiz/"teste"/"previa.srt").read_text(encoding="utf-8"))

    def test_folga_nao_ultrapassa_margem_ou_guia(self):
        s = motor.SR
        self.assertEqual(motor.espaco_livre(s, s+int(.2*s), 250, None), int(.05*s))
        self.assertEqual(motor.espaco_livre(s, 2*s, 250, np.r_[som(1000), silencio(90), som(300)]),
                         round(.09*s))
        self.assertEqual(motor.espaco_livre(s, 2*s, 250, som(1500)), 0)
        with self.assertRaises(ValueError):
            self.rodar("erro", "--roteiro", "--folga-ms", 251)

    def test_prefere_opcao_que_cabe_sem_folga(self):
        for nome, ms in [("A_t1", 1140), ("A_t2", 900), ("B", 800)]:
            motor.salvar(self.raiz/(nome+".wav"), som(ms))
        a, _ = self.rodar("teste", "--wavs", self.raiz, "--folga-ms", 200)
        self.assertEqual(a["tomada"], "A_t2")
        self.assertNotIn("extensao_ms", a)

    @staticmethod
    def gerar(texto, ref, intensidade, destino, seed):
        x = som(910)
        motor.salvar(destino, x)
        return x

    def neural(self, nome, *args, versao="v1"):
        return self.rodar(nome, "--neural", "--vozes", self.mapa, "--autorizo-vozes",
                          "--tomadas", 1, "--versao-modelo", versao, *args)

    @patch("neural.Neural")
    def test_reusa_sem_carregar_motor_e_recalcula_tempo(self, motor_falso):
        motor_falso.return_value.gerar.side_effect = self.gerar
        self.neural("primeira")
        motor_falso.reset_mock()
        self.linhas[0]["end"] = 1.25
        a, b = self.neural("segunda", "--reutilizar", self.raiz/"primeira")
        motor_falso.assert_not_called()
        self.assertEqual(a["reutilizadas"], ["A_t1"])
        self.assertEqual(a["folga_ms"], 340)
        self.assertEqual(b["reutilizadas"], ["B_t1"])

    @patch("neural.Neural")
    def test_invalida_so_alteradas_ou_corrompidas(self, motor_falso):
        motor_falso.return_value.gerar.side_effect = self.gerar
        self.neural("primeira")
        self.linhas[0]["target_text"] = "Tudo certo?"
        args = ["--reutilizar", self.raiz/"primeira"]
        a, b = self.neural("segunda", *args)
        self.assertEqual(a["reutilizadas"], [])
        self.assertEqual(b["reutilizadas"], ["B_t1"])
        self.assertEqual(motor_falso.return_value.gerar.call_count, 3)
        (self.raiz/"primeira"/"trechos"/"B_t1.wav").write_bytes(b"truncado")
        _, b = self.neural("terceira", *args)
        self.assertFalse(b["reutilizadas"])

    @patch("neural.Neural")
    def test_referencia_e_versao_diferentes(self, motor_falso):
        motor_falso.return_value.gerar.side_effect = self.gerar
        self.neural("primeira")
        args = ["--reutilizar", self.raiz/"primeira"]
        self.assertFalse(any(r["reutilizadas"] for r in self.neural("segunda", *args, versao="v2")))
        motor.salvar(self.raiz/"lia.wav", som(1320))
        self.assertFalse(any(r["reutilizadas"] for r in self.neural("terceira", *args)))

    def test_fundo_externo_nao_e_importado_automaticamente(self):
        motor.salvar(self.raiz/"fundo.wav", som(1000))
        self.meta["background_path"] = "../fundo.wav"
        with self.assertRaisesRegex(ValueError, "dentro do projeto"):
            self.rodar("erro", "--video", "teste.mp4", "--fundo-projeto")

    @unittest.skipUnless(shutil.which("ffprobe"), "requer FFprobe")
    def test_mp4_estereo_com_legenda_e_original_sem_cortar_imagem(self):
        entrada = self.raiz/"fonte.mp4"
        motor.ff("-f", "lavfi", "-i", "color=s=160x90:d=4:r=25", "-f", "lavfi",
                 "-i", "anullsrc=r=24000:cl=mono", "-t", "4", "-c:v", "mpeg4", "-c:a", "aac", entrada)
        motor.salvar(self.fonte/"fundo.wav", som(4000))
        for nome in ("A", "B"):
            motor.salvar(self.raiz/(nome+".wav"), som(930))
        self.rodar("filme", "--wavs", self.raiz, "--video", entrada, "--fundo-projeto")
        saida = self.raiz/"filme"/"comparar.mp4"
        info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams",
                                                   "-show_format", "-of", "json", saida]))
        v, pt, original, legenda = info["streams"]
        self.assertAlmostEqual(float(v["duration"]), 4, delta=.05)
        self.assertEqual(pt["channels"], 2)
        self.assertEqual(pt["disposition"]["default"], 1)
        self.assertEqual(original["codec_type"], "audio")
        self.assertEqual(legenda["codec_name"], "mov_text")
        self.assertIn("inteligência artificial", info["format"]["tags"]["comment"])
        self.assertGreater(motor.rms(motor.ler(saida)[3*motor.SR:]), .03)

    def test_legenda_ignora_pendencias(self):
        a = dict(audio=True, texto="Olá!", inicio=59.9998, fim=61.3)
        saida = exportar.legendar(self.raiz, [a, dict(a, audio=False, texto="pendente")])
        self.assertIn("00:01:00,000", saida.read_text(encoding="utf-8"))
        self.assertNotIn("pendente", saida.read_text(encoding="utf-8"))

    def test_grupo_preservado_sem_duplicar_voz(self):
        self.linhas[0]["dub_end"] = 1.61
        self.linhas[1]["dub_end"] = 2.45
        self.linhas.append(dict(fala("C", 3, 4), dub_end=4))
        motor.salvar(self.fonte/"voice_dubbed.wav", som(4000))
        motor.salvar(self.raiz/"A.wav", som(780))
        motor.salvar(self.raiz/"C.wav", som(840))
        a,b,c = self.rodar("preservar", "--wavs", self.raiz, "--preservar-dub", codigo=2)
        self.assertEqual(a["grupo_dub"], b["grupo_dub"])
        self.assertEqual(b["estado"], "preservada")
        self.assertNotIn("grupo_dub", c)
        self.assertNotIn("tomada", a)
        trilha = motor.ler(self.raiz/"preservar"/"previa.wav")
        np.testing.assert_allclose(trilha[:2*motor.SR], som(2000), atol=.0001)
        self.assertFalse(trilha[-1200:].any())

    def test_preservar_recusa_projeto_desatualizado(self):
        motor.salvar(self.fonte/"voice_dubbed.wav", som(4000))
        self.meta["pending_changes"] = True
        with self.assertRaisesRegex(ValueError, "pendentes"):
            self.rodar("pendente", "--preservar-dub")
        self.meta["pending_changes"] = False
        with self.assertRaisesRegex(ValueError, "dub_end"):
            self.rodar("incompleto", "--preservar-dub")
        with self.assertRaisesRegex(ValueError, "completo"):
            self.rodar("parcial", "--preservar-dub", "--limite", 1)

    @patch("neural_onnx.NeuralOnnx")
    def test_troca_de_pesos_onnx(self, modelo):
        modelo.return_value.gerar.side_effect = self.gerar
        pasta = self.raiz / "modelo"
        (pasta/"onnx").mkdir(parents=True)
        (pasta/"tokenizer.json").write_text("{}")
        for nome in ("speech_encoder", "embed_tokens", "language_model_q4", "conditional_decoder"):
            for sufixo in (".onnx", ".onnx_data"):
                (pasta/"onnx"/(nome+sufixo)).write_bytes(b"teste")
        args = ["--neural", "--vozes", self.mapa, "--autorizo-vozes", "--tomadas", 1, "--modelo-onnx", pasta]
        self.rodar("um", *args)
        modelo.reset_mock()
        self.rodar("dois", *args, "--reutilizar", self.raiz/"um")
        modelo.assert_not_called()
        (pasta/"onnx"/"speech_encoder.onnx_data").write_bytes(b"novos pesos")
        self.rodar("tres", *args, "--reutilizar", self.raiz/"um")
        self.assertEqual(modelo.return_value.gerar.call_count, 2)

    def test_volume_por_atividade_sem_amplificar_silencio(self):
        x = np.r_[som(700), silencio(300)]
        y, db = motor.equilibrar(x, np.r_[silencio(900), som(400)*.5])
        self.assertAlmostEqual(db, -6.02, delta=.05)
        self.assertFalse(y[-300:].any())
        y, db = motor.equilibrar(x, silencio(1000))
        self.assertIsNone(db)
        np.testing.assert_array_equal(y, x)
