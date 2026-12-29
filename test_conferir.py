import unittest

from conferir import CORTE, nota, palavras, parecidas


class Conferir(unittest.TestCase):
    def test_acento_pontuacao_e_fala_coloquial_nao_contam(self):
        self.assertEqual(palavras("Tá tudo certo aí?"), ["esta", "tudo", "certo", "ai"])
        self.assertEqual(nota("Eu tô dirigindo.", "Eu estou dirigindo"), 1.)

    def test_uma_letra_trocada_passa_em_palavra_longa(self):
        self.assertTrue(parecidas("brincando", "brincanda"))
        self.assertTrue(parecidas("louco", "louca"))
        self.assertFalse(parecidas("que", "quem"))
        self.assertFalse(parecidas("avo", "arvore"))

    def test_palavra_trocada_derruba_a_nota(self):
        self.assertLess(nota("Eu disse que chega.", "O disco chega."), CORTE)
        self.assertLess(nota("Tá tudo certo aí?", "O tu usar tuai?"), CORTE)
        self.assertGreaterEqual(nota("Pior que a minha avó. E ela tem catarata.",
                                     "pior que a minha avo e ela tem catarata"), CORTE)

    def test_ordem_importa(self):
        self.assertLess(nota("ele queria dirigir", "dirigir queria ele"), CORTE)

    def test_fala_inventada_pesa_contra(self):
        self.assertLess(nota("Por quê?", "Por quê? Eu não sei o que dizer agora"), CORTE)

    def test_texto_vazio_nao_reprova(self):
        self.assertEqual(nota("...", "qualquer coisa"), 1.)


if __name__ == "__main__":
    unittest.main()
