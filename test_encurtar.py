import unittest

from encurtar import corrigir, versoes


class Encurtar(unittest.TestCase):
    def test_do_menos_ao_mais_curto(self):
        self.assertEqual(versoes("Você está bem, senhorita?"),
                         ["Você tá bem, senhorita?", "Tá bem, senhorita?", "Tá bem?"])

    def test_muleta_sujeito_e_vocativo(self):
        self.assertEqual(versoes("Sim, eu estou dirigindo.")[-1], "Tô dirigindo.")
        self.assertEqual(versoes("Não me chama de louca, mano.")[-1], "Não me chama de louca.")
        self.assertEqual(versoes("Bem, você é bonita...")[-1], "Você é bonita...")
        self.assertEqual(versoes("Uma vez mais, cara.")[-1], "De novo.")

    def test_nao_tira_o_sujeito_quando_o_verbo_nao_basta(self):
        self.assertEqual(versoes("Você é bonita."), [])
        self.assertEqual(versoes("Eu disse que chega."), ["Disse que chega."])
        self.assertEqual(versoes("Você vai morrer!"), ["Vai morrer!"])

    def test_pontuacao_e_emocao_ficam(self):
        self.assertEqual(versoes("Ei, você está louco?!")[-1], "Tá louco?!")

    def test_fala_que_ja_e_curta_nao_muda(self):
        for texto in ("Chega.", "O quê?", "Tá bom.", "Por quê?"):
            self.assertEqual(versoes(texto), [])

    def test_nunca_sobra_fala_vazia(self):
        self.assertEqual(versoes("Sim, cara."), ["Sim."])


class Corrigir(unittest.TestCase):
    def test_tudo_bem_depois_de_estar_na_primeira_pessoa_perde_o_tudo(self):
        self.assertEqual(corrigir("Sim, tô tudo bem."), "Sim, tô bem.")
        self.assertEqual(corrigir("Estamos tudo bem."), "Estamos bem.")

    def test_tudo_bem_com_tudo_de_sujeito_fica(self):
        for texto in ("Tudo bem?", "Tá tudo bem?", "Está tudo bem aí?", "Tudo bem, vamos."):
            self.assertEqual(corrigir(texto), texto)


if __name__ == "__main__":
    unittest.main()
