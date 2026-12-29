import json
from pathlib import Path
import tempfile
import unittest
import wave
import zipfile

from pronuncia import executar, extrair, resumo, revisar


class Pronuncia(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.raiz = Path(tmp.name)
        self.saida = self.raiz/"resultado"
        self.nova = self.raiz/"nova.wav"
        for nome, valor in [("ambiente.wav", 0), ("a.wav", 1), ("b.wav", 2), ("nova.wav", 3)]:
            self.gravar(self.raiz/nome, valor)
        self.cena = dict(fundo="ambiente.wav", falas=[
            dict(id="A", inicio=0, personagem="Ana", wav="a.wav"),
            dict(id="B", inicio=.25, personagem="Bia", wav="b.wav")])

    def gravar(self, caminho, valor, n=400, sr=8000):
        with wave.open(str(caminho), "wb") as w:
            w.setparams((1, 2, sr, 0, "NONE", ""))
            w.writeframes(bytes([valor, 0])*n)

    def test_conserva_tempos_e_demais_pistas(self):
        antes = resumo(self.raiz/"b.wav")
        roteiro = revisar(self.raiz, self.cena, {"B": self.nova}, self.saida)
        esperado = json.loads(json.dumps(self.cena))
        esperado["falas"][1]["sha256"] = resumo(self.nova)
        self.assertEqual(json.loads(roteiro.read_text(encoding="utf-8")), esperado)
        self.assertEqual(resumo(self.saida/"b.wav"), resumo(self.nova))
        self.assertEqual(resumo(self.raiz/"b.wav"), antes)
        for nome in ["a.wav", "ambiente.wav"]:
            self.assertEqual(resumo(self.saida/nome), resumo(self.raiz/nome))

    def test_recusa_duracao_frequencia_ou_id(self):
        for chave, n, sr in [("B", 401, 8000), ("B", 400, 16000), ("C", 400, 8000)]:
            with self.subTest(chave=chave, n=n, sr=sr):
                self.gravar(self.nova, 4, n, sr)
                with self.assertRaises(ValueError):
                    revisar(self.raiz, self.cena, {chave: self.nova}, self.saida)
                self.assertFalse(self.saida.exists())

    def test_nao_sobrescreve_saida(self):
        with self.assertRaises(FileExistsError):
            executar(self.raiz/"ausente.zip", self.raiz)

    def test_recusa_zip_alterado_e_ignora_arquivos_extras(self):
        pacote = self.raiz/"pacote.zip"
        with zipfile.ZipFile(pacote, "w") as z:
            z.writestr("../extra", b"fora")
            z.writestr("aprovadas/08_l2.wav", b"alterada")
        with self.assertRaisesRegex(ValueError, "diferente"):
            extrair(pacote, self.saida, False)
        self.assertFalse((self.raiz/"extra").exists())
