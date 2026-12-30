from pathlib import Path
import tempfile
import unittest

import numpy as np

import motor
from cache import ComCache, Melhores


class Falso:
    def __init__(self):
        self.chamadas = 0

    def gerar(self, texto, ref, expressao, destino, seed, estilo=None):
        self.chamadas += 1
        x = (.1 * np.sin(np.arange(4800) * .05 * (1 + len(texto)))).astype("f")
        motor.salvar(destino, x)
        return x


class Cache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.ref = self.raiz / "ref.wav"
        motor.salvar(self.ref, np.ones(2400, "f") * .1)
        self.falso = Falso()
        self.c = ComCache(self.falso, self.raiz / "cache")

    def tearDown(self):
        self.tmp.cleanup()

    def test_mesma_tomada_volta_do_disco_identica(self):
        a = self.c.gerar("Oi.", self.ref, .5, self.raiz / "a.wav", 7)
        b = self.c.gerar("Oi.", self.ref, .5, self.raiz / "b.wav", 7)
        self.assertEqual((self.falso.chamadas, self.c.geradas, self.c.reaproveitadas), (1, 1, 1))
        np.testing.assert_allclose(a, b, atol=1e-4)
        self.assertTrue((self.raiz / "b.wav").is_file())

    def test_qualquer_mudanca_gera_de_novo(self):
        guia = np.ones(2400, "f") * .2
        self.c.gerar("Oi.", self.ref, .5, self.raiz / "a.wav", 7)
        for texto, expressao, seed, estilo in (("Olá.", .5, 7, None), ("Oi.", .6, 7, None),
                                               ("Oi.", .5, 8, None), ("Oi.", .5, 7, guia)):
            self.c.gerar(texto, self.ref, expressao, self.raiz / "b.wav", seed, estilo)
        self.assertEqual(self.falso.chamadas, 5)
        # Outra gravação de referência com o mesmo nome também conta como mudança.
        motor.salvar(self.ref, np.ones(2400, "f") * .3)
        self.c.gerar("Oi.", self.ref, .5, self.raiz / "c.wav", 7)
        self.assertEqual(self.falso.chamadas, 6)

    def test_o_cache_sobrevive_a_outra_rodada(self):
        self.c.gerar("Oi.", self.ref, .5, self.raiz / "a.wav", 7)
        outra = ComCache(Falso(), self.raiz / "cache")
        outra.gerar("Oi.", self.ref, .5, self.raiz / "b.wav", 7)
        self.assertEqual((outra.sintetizador.chamadas, outra.reaproveitadas), (0, 1))


class Guardadas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.m = Melhores(self.raiz / "melhores")

    def tearDown(self):
        self.tmp.cleanup()

    def tomada(self, nome, ms, nivel=.2):
        x = (nivel * np.sin(np.arange(ms * 24) * .05)).astype("f")
        motor.salvar(self.raiz / nome, x)
        return self.raiz / nome

    def test_guarda_e_devolve_por_personagem_e_texto(self):
        self.assertTrue(self.m.guardar("Lucia", "Oi, tudo bem?", self.tomada("a.wav", 900), palavras=1., guiada=True))
        audio, meta = Melhores(self.raiz / "melhores").obter("Lucia", "Oi, tudo bem? ")
        self.assertEqual((len(audio), meta["guiada"]), (900 * 24, True))
        self.assertIsNone(self.m.obter("Jason", "Oi, tudo bem?"))
        self.assertIsNone(self.m.obter("Lucia", "Oi."))

    def test_so_troca_por_uma_melhor(self):
        self.m.guardar("Lucia", "Oi.", self.tomada("a.wav", 900), palavras=.8)
        self.assertFalse(self.m.guardar("Lucia", "Oi.", self.tomada("b.wav", 500), palavras=.8))
        self.assertFalse(self.m.guardar("Lucia", "Oi.", self.tomada("c.wav", 500), palavras=.6))
        self.assertEqual(len(self.m.obter("Lucia", "Oi.")[0]), 900 * 24)
        self.assertTrue(self.m.guardar("Lucia", "Oi.", self.tomada("d.wav", 700), palavras=1.))
        self.assertEqual(len(self.m.obter("Lucia", "Oi.")[0]), 700 * 24)

    def test_ritmo_da_voz_sai_das_tomadas_guardadas(self):
        for n, texto in enumerate(("um dois três quatro", "cinco seis sete oito", "nove dez onze doze")):
            self.m.guardar("Lucia", texto, self.tomada(f"{n}.wav", 2000), palavras=1.)
        self.m.guardar("Jason", "uma só fala longa", self.tomada("j.wav", 1000), palavras=1.)
        ritmos = self.m.ritmos(lambda t: len(t.split()) * 2)
        self.assertEqual(list(ritmos), ["Lucia"])       # Jason tem uma tomada só: pouco para medir
        self.assertAlmostEqual(ritmos["Lucia"], 4., delta=.2)


if __name__ == "__main__":
    unittest.main()
