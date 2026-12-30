import unittest

from conferir import CORTE, analisar, nota, palavras, parecidas


class Conferir(unittest.TestCase):
    def test_hifen_no_meio_da_palavra_nao_conta_como_erro(self):
        self.assertEqual(analisar("Precisamos verificar.", "Precisa-mos verificar.")[0], 1.)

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


class Sentido(unittest.TestCase):
    def test_palavra_de_sentido_trocada_nao_passa_de_074(self):
        valor, problemas = analisar("Pior que minha avó. E ela tem catarata.", "pior que minha árvore, e ela tem catarata.")
        self.assertEqual((valor, problemas), (.74, ["faltou: avo"]))

    def test_negacao_que_some_derruba_para_rejeitada(self):
        valor, problemas = analisar("Não vou dirigir", "Vou dirigir")
        self.assertLess(valor, .5)
        self.assertIn("negação mudou", problemas)
        self.assertLess(analisar("Vou dirigir agora", "Não vou dirigir agora")[0], .5)

    def test_formas_faladas_equivalentes_passam(self):
        self.assertEqual(analisar("Está tudo bem", "Tá tudo bem")[0], 1.)
        self.assertEqual(analisar("Você conhece ele?", "Cê conhece ele?")[0], 1.)

    def test_fala_inventada_pesa_mesmo_com_o_texto_todo_la(self):
        valor, problemas = analisar("Tudo certo aí?", "Tá doce. Tudo certo, A.")
        self.assertLess(valor, .5)
        self.assertTrue(problemas[0].startswith("a mais:"))

    def test_palavra_leve_que_falta_so_pesa_na_media(self):
        valor, problemas = analisar("Eu disse que chega.", "Então disse que chega.")
        self.assertEqual((valor, problemas), (.75, []))


if __name__ == "__main__":
    unittest.main()
