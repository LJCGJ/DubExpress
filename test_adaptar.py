import unittest

from adaptar import aceitavel, corrigir_genero, escolher, escolher_grupo, grupos, pedido, pedido_do_grupo

CENA = [dict(nome="Guarda", genero="male", source_text="Do you know this guy?", target_text="Esse cara?", start=0., end=1.),
        dict(nome="Ana", genero="female", source_text="Well, you look...", target_text="Bem, você parece...", start=1., end=2.),
        dict(nome="Ana", genero="female", source_text="terrible! And also old.", target_text="terrível! E também velho.", start=2., end=3.5),
        dict(nome="Beto", genero="male", source_text="That's enough.", target_text="Chega.", start=4., end=4.5, expressao=.9)]


class Checagens(unittest.TestCase):
    def test_aceita_o_que_esta_certo(self):
        self.assertIsNone(aceitavel("Você conhece esse cara?", "Do you know this guy?"))
        self.assertIsNone(aceitavel("Olha, você tá...", "Well, you look..."))

    def test_recusa_fala_que_cresceu_demais(self):
        self.assertIn("longa", aceitavel("Tudo bem, senhorita? Ele é seu namorado mesmo, de verdade?", "You okay, miss?"))

    def test_recusa_frase_a_mais(self):
        # O modelo emendou a pergunta seguinte da cena, ou repetiu a resposta.
        self.assertIn("mais frases", aceitavel("Tudo bem, senhorita? Ele é seu?", "You okay, miss?"))
        self.assertIn("mais frases", aceitavel("Tô, sim. Tô tudo bem.", "Yeah, I'm good."))
        self.assertIsNone(aceitavel("Tá bom, beleza. Sim, só tô brincando.", "Okay, alright. Yeah, just messing around."))
        self.assertIsNone(aceitavel("É, ele é... meu namorado.", "Yeah, he's... my boyfriend."))

    def test_recusa_quem_muda_a_pontuacao_da_emocao(self):
        self.assertIn("pontuação", aceitavel("Você é bem malvada.", "Well, you're pretty..."))
        self.assertIn("pontuação", aceitavel("Chega.", "That's enough!"))
        self.assertIn("pontuação", aceitavel("Você vem.", "You coming?"))

    def test_recusa_ingles_que_sobrou_mas_nao_nome_proprio(self):
        self.assertIn("inglês", aceitavel("Não me chama de louca, bro.", "Don't call me crazy, bro."))
        self.assertIsNone(aceitavel("Cadê a Lucia agora?", "Where is Lucia now?"))

    def test_recusa_outra_escrita(self):
        self.assertIn("escrita", aceitavel("Ele dirige como 逼迫.", "He drives really bad."))

    def test_recusa_quem_traz_a_fala_vizinha(self):
        self.assertIn("vizinha", aceitavel("Eu disse chega, mais uma vez, cara, anda.", "I said that's enough, right now, okay.",
                                           ["Mais uma vez, cara."]))


class Escolha(unittest.TestCase):
    def test_pedido_leva_cena_genero_tempo_e_rascunho(self):
        p = pedido(CENA, 2)
        self.assertIn(">> Ana: terrible! And also old.", p)
        self.assertIn("   Ana: Well, you look...", p)
        self.assertIn("Quem fala: Ana (mulher). Fala com: Beto (homem).", p)
        self.assertIn("Tempo disponível: 1.5 s", p)
        self.assertIn('Rascunho: "terrível! E também velho."', p)
        self.assertIn("muito intensa", pedido(CENA, 3))

    def test_fica_com_a_proposta_que_passa(self):
        normal, curta, recusas = escolher(CENA, 0, lambda t: {"normal": "Você conhece esse cara?", "curta": "Conhece ele?"})
        self.assertEqual((normal, curta, recusas), ("Você conhece esse cara?", "Conhece ele?", []))

    def test_tenta_de_novo_quando_a_primeira_reprova(self):
        respostas = iter([{"normal": "Bem, você parece horrível e velho.", "curta": "Você tá..."},
                          {"normal": "Olha, você tá...", "curta": "Você tá..."}])
        normal, curta, recusas = escolher(CENA, 1, lambda t: next(respostas))
        self.assertEqual((normal, curta), ("Olha, você tá...", "Você tá..."))
        self.assertEqual(len(recusas), 1)

    def test_sem_proposta_boa_vale_o_rascunho(self):
        normal, curta, recusas = escolher(CENA, 1, lambda t: {"normal": "You look terrible", "curta": 3})
        self.assertEqual((normal, curta), (None, None))
        self.assertEqual(len(recusas), 3)

    def test_fala_de_duas_palavras_fica_com_o_rascunho(self):
        normal, curta, _ = escolher(CENA, 3, lambda t: {"normal": "Já parou. Já.", "curta": "Já."})
        self.assertIsNone(normal)

    def test_curta_so_vale_se_for_mais_curta(self):
        _, curta, _ = escolher(CENA, 0, lambda t: {"normal": "Você conhece esse cara?", "curta": "Você conhece esse cara?"})
        self.assertIsNone(curta)


class FrasePartida(unittest.TestCase):
    def test_acha_a_frase_partida_em_falas_do_mesmo_personagem(self):
        self.assertEqual(grupos(CENA), [[1, 2]])
        # Outro personagem, ou a seguinte começando com maiúscula, não forma grupo.
        solta = [dict(CENA[1]), dict(CENA[2], source_text="Terrible! And also old.")]
        self.assertEqual(grupos(solta), [])
        longe = [dict(CENA[1]), dict(CENA[2], start=4., end=5.)]
        self.assertEqual(grupos(longe), [])

    def test_pedido_do_grupo_marca_os_pedacos_e_quem_ouve(self):
        p = pedido_do_grupo(CENA, [1, 2])
        self.assertIn(">> Ana: Well, you look...", p)
        self.assertIn(">> Ana: terrible! And also old.", p)
        self.assertIn("Fala com: Guarda (homem).", p)
        self.assertIn('{"partes": ["...", "..."]}', p)

    def test_aceita_os_pedacos_quando_todos_passam(self):
        partes, recusas = escolher_grupo(CENA, [1, 2], lambda t: {"partes": ["Olha, você tá...", "horrível! E velho também."]})
        self.assertEqual((partes, recusas), (["Olha, você tá...", "horrível! E velho também."], []))

    def test_recusa_numero_errado_de_pedacos_ou_pedaco_ruim(self):
        respostas = iter([{"partes": ["Olha, você tá horrível e velho."]},
                          {"partes": ["Olha, você tá horrível.", "E velho também."]},
                          {"partes": ["Olha, você tá...", "horrível! E velho."]}])
        partes, recusas = escolher_grupo(CENA, [1, 2], lambda t: next(respostas))
        self.assertEqual(partes, ["Olha, você tá...", "horrível! E velho."])
        self.assertEqual(len(recusas), 2)


class Genero(unittest.TestCase):
    def test_adjetivo_solto_concorda_com_quem_ouve(self):
        self.assertEqual(corrigir_genero("Maldoso! E também louco.", "female"),
                         ("Maldosa! E também louca.", ["Maldoso → maldosa", "louco → louca"]))
        self.assertEqual(corrigir_genero("Você é bem... grossa!", "male")[0], "Você é bem... grosso!")

    def test_nao_mexe_quando_fala_de_si_ou_de_outra_pessoa(self):
        for texto in ("Eu tô louco.", "Ele é louco.", "Não me chama de louca.", "Esse cara é maluco."):
            self.assertEqual(corrigir_genero(texto, "female"), (texto, []))

    def test_sem_genero_conhecido_nao_mexe(self):
        self.assertEqual(corrigir_genero("E também louco.", None), ("E também louco.", []))

    def test_o_que_ja_concorda_fica(self):
        self.assertEqual(corrigir_genero("Tá louca?", "female"), ("Tá louca?", []))


if __name__ == "__main__":
    unittest.main()
