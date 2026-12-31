import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import wave

import numpy as np
import montagem


class Montagem(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.raiz = Path(temp.name)
        self.destino = self.raiz/"saida"
        self.gravar("fundo.wav", np.tile([10, -10], (16000, 1)))
        self.x = np.arange(400, dtype="<i2")[:, None]
        self.gravar("a.wav", self.x)
        self.fala = dict(id="A", personagem="Ana", inicio=.975, wav="a.wav")

    def gravar(self, nome, x, sr=8000):
        with wave.open(str(self.raiz/nome), "wb") as out:
            out.setparams((x.shape[1], 2, sr, 0, "NONE", ""))
            out.writeframes(x.astype("<i2").tobytes())

    def executar(self, *falas):
        p = self.raiz/"cena.json"
        p.write_text(json.dumps(dict(fundo="fundo.wav", falas=falas)), encoding="utf-8")
        return montagem.montar(p, self.destino)

    def test_amostras_intactas_com_sobreposicao_e_mudanca_de_bloco(self):
        self.gravar("b.wav", np.tile([201, -100], (300, 1)))
        self.fala["sha256"] = hashlib.sha256((self.raiz/"a.wav").read_bytes()).hexdigest()
        outra = dict(id="B", personagem="Bia", inicio=1, wav="b.wav")
        self.assertEqual(self.executar(outra, self.fala), 2)
        with wave.open(str(self.destino/"mix.wav")) as w:
            saida = montagem.bloco(w, 16000)
        esperado = np.tile([10, -10], (16000, 1))
        esperado[7800:8200] += self.x
        esperado[8000:8300] += [201, -100]
        np.testing.assert_array_equal(saida, esperado)
        with self.assertRaises(FileExistsError):
            self.executar(self.fala)

    def test_recusa_substituicao_corte_ou_id_repetido(self):
        for ajuste in (dict(wav="falta.wav"), dict(inicio=-1), dict(inicio=1.99),
                       dict(sha256="mudou"), dict(wav="../a.wav")):
            with self.subTest(ajuste=ajuste), self.assertRaises(ValueError):
                self.executar(dict(self.fala, **ajuste))
        with self.assertRaises(ValueError):
            self.executar(self.fala, self.fala)
        self.gravar("a.wav", self.x, 16000)
        with self.assertRaises(ValueError):
            self.executar(self.fala)
        self.assertFalse(self.destino.exists())

    def test_recusa_pico_sem_cortar_o_sinal(self):
        self.gravar("a.wav", np.full_like(self.x, 32767))
        with self.assertRaisesRegex(ValueError, "Pico"):
            self.executar(self.fala)
        self.assertFalse((self.destino/"mix.wav").exists())

    def test_recusa_tomada_muda(self):
        self.gravar("a.wav", np.zeros_like(self.x))
        with self.assertRaisesRegex(ValueError, "silêncio"):
            self.executar(self.fala)
        self.assertFalse((self.destino/"mix.wav").exists())

    def test_auditoria_mede_voz_e_ignora_silencio(self):
        trilha = np.zeros_like(self.x)
        trilha[:160] = 4000
        self.gravar("fala.wav", trilha)
        p = self.raiz/"fala.wav"
        planos = [(0, 400, "A", p), (80, 480, "B", p), (240, 640, "C", p)]
        self.assertEqual(montagem.auditar(planos, 8000)["sobreposicoes"],
                         [dict(falas=("A", "B"), ms=10.)])
