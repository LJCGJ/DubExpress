import unittest

from adaptar import aceitavel, corrigir_genero, escolher, escolher_minima, grupos, pedido, silabas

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
        self.assertIsNone(aceitavel("É, ele é... meu namorado.", "Yeah, he's... my boyfriend.", completa=True))

    def test_recusa_quem_muda_a_pontuacao_da_emocao(self):
        self.assertIn("pontuação", aceitavel("Você é bem malvada.", "Well, you're pretty..."))
        self.assertIn("pontuação", aceitavel("Chega.", "That's enough!"))
        self.assertIn("pergunta", aceitavel("Você vem.", "You coming?"))

    def test_recusa_quem_perde_a_pergunta_ou_a_hesitacao_do_meio(self):
        self.assertIn("pergunta", aceitavel("Precisamos verificar.", "Really? We gotta run these plates."))
        self.assertIsNone(aceitavel("Sério? Vou checar a placa.", "Really? We gotta run these plates."))
        self.assertIn("hesitação", aceitavel("É, é meu namorado.", "Yeah, he's... my boyfriend.", completa=True))
        self.assertIsNone(aceitavel("É, ele é... meu namorado.", "Yeah, he's... my boyfriend.", completa=True))

    def test_fidelidade_confere_o_que_o_modelo_diz_que_esta_la(self):
        from adaptar import fidelidade
        placa = "Really? We gotta run these plates."
        # O modelo inventou "elas": não está na tradução.
        self.assertEqual(fidelidade(placa, "Sério? Checar!", [{"en": "run", "pt": "checar"}, {"en": "plates", "pt": "elas"}]), ["plates"])
        self.assertEqual(fidelidade(placa, "Sério? Vou checar a placa.", [{"en": "run", "pt": "checar"}, {"en": "plates", "pt": "a placa"}]), [])
        # "Really?" é muleta e pode sumir; "Crazy?" é pergunta de verdade.
        self.assertEqual(fidelidade(placa, "Vou checar a placa.", [{"en": "plates", "pt": "placa"}]), [])
        self.assertEqual(fidelidade("Why? Crazy?", "Por quê?", [{"en": "Crazy?", "pt": "Por quê?"}]), ["crazy", "uma pergunta"])
        # Um trecho não vale para duas coisas.
        self.assertEqual(fidelidade("You're mean! And also crazy.", "Você é louca!",
                                    [{"en": "mean", "pt": "louca"}, {"en": "crazy", "pt": "louca"}]), ["crazy"])
        self.assertEqual(fidelidade("Don't call me crazy, bro.", "Não me chama de louca!",
                                    [{"en": "crazy", "pt": "louca"}, {"en": "bro", "pt": None}]), [])

    def test_glossario_pega_a_ameaca_que_virou_xingamento(self):
        from adaptar import fidelidade, perdas_do_glossario
        self.assertEqual(perdas_do_glossario("You're fucking dead!", "Vai se ferrar!"), ["dead"])
        self.assertEqual(perdas_do_glossario("You're fucking dead!", "Eu vou te matar!"), [])
        self.assertEqual(perdas_do_glossario("Really? We gotta run these plates.", "Sério? Checar!"), ["plates"])
        self.assertEqual(perdas_do_glossario("I'm driving.", "Eu vou."), ["driving"])
        self.assertEqual(perdas_do_glossario("I'm driving.", "Eu dirijo."), [])
        # Na nota de fidelidade, a perda do glossário não se repete com a que o modelo apontou.
        self.assertEqual(fidelidade("You're fucking dead!", "Sai!", [{"en": "fucking dead", "pt": None}]), ["dead"])
        self.assertEqual(fidelidade("You're fucking dead!", "Você tá morta!", [{"en": "dead", "pt": "morta"}]), [])

    def test_interrogacao_com_exclamacao_continua_pergunta(self):
        self.assertIsNone(aceitavel("Louca?!", "Crazy?"))
        self.assertIn("pergunta", aceitavel("Louca!", "Crazy?"))

    def test_parte_de_fala_interrompida_fala_com_quem_a_primeira_falava(self):
        from adaptar import _ouvinte
        cena = [dict(nome="Lucia", genero="female"), dict(nome="Jason", pai="S34"), dict(nome="Policial", genero="male"),
                dict(nome="Jason", pai="S34")]
        self.assertEqual(_ouvinte(cena, 3)["nome"], "Lucia")

    def test_em_fala_de_duas_palavras_a_proposta_so_entra_como_alternativa(self):
        from adaptar import escolher
        falas = [dict(nome="Ana", source_text="I'm driving.", target_text="Eu tô dirigindo.", start=0, end=1)]
        resposta = lambda t, r=None: {"normal": "Eu dirijo.", "curta": "Eu vou."}
        # O rascunho fica; a proposta vira a alternativa para quando ele não couber. A "curta" não entra.
        self.assertEqual(escolher(falas, 0, resposta)[:2], (None, "Eu dirijo."))
        falas[0].update(source_text="Why? Crazy?", target_text="Por quê?")
        self.assertEqual(escolher(falas, 0, lambda t, r=None: {"normal": "Por que não?", "curta": "Por quê?"})[:2], (None, None))

    def test_segunda_tentativa_conta_ao_modelo_o_que_foi_recusado(self):
        from adaptar import escolher
        falas = [dict(nome="Guarda", source_text="Really? We gotta run these plates.", target_text="Verificar as placas.", start=0, end=1)]
        pedidos = []

        def perguntar(temperatura, recusada=None):
            pedidos.append(recusada)
            return {"normal": "Sério? Vou checar a placa."} if recusada else {"normal": "Precisamos verificar.", "curta": "Vamos checar."}
        normal, curta, recusas = escolher(falas, 0, perguntar)
        self.assertEqual(normal, "Sério? Vou checar a placa.")
        self.assertEqual(pedidos, [None, "«Precisamos verificar.»: perdeu a pergunta"])

    def test_ponto_pode_virar_exclamacao_numa_ordem(self):
        self.assertIsNone(aceitavel("Eu disse que chega!", "I said that's enough."))
        self.assertIn("pontuação", aceitavel("Chega?", "That's enough."))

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
        normal, curta, recusas = escolher(CENA, 0, lambda t, r=None: {"normal": "Você conhece esse cara?", "curta": "Conhece ele?"})
        self.assertEqual((normal, curta, recusas), ("Você conhece esse cara?", "Conhece ele?", []))

    def test_tenta_de_novo_quando_a_primeira_reprova(self):
        respostas = iter([{"normal": "Bem, você parece horrível e velho.", "curta": "Você tá..."},
                          {"normal": "Olha, você tá...", "curta": "Você tá..."}])
        normal, curta, recusas = escolher(CENA, 1, lambda t, r=None: next(respostas))
        self.assertEqual((normal, curta), ("Olha, você tá...", "Você tá..."))
        self.assertEqual(len(recusas), 1)

    def test_sem_proposta_boa_vale_o_rascunho(self):
        normal, curta, recusas = escolher(CENA, 1, lambda t, r=None: {"normal": "You look terrible", "curta": 3})
        self.assertEqual((normal, curta), (None, None))
        self.assertEqual(len(recusas), 3)

    def test_fala_de_duas_palavras_fica_com_o_rascunho(self):
        normal, curta, _ = escolher(CENA, 3, lambda t, r=None: {"normal": "Já parou. Já.", "curta": "Já."})
        self.assertIsNone(normal)

    def test_curta_so_vale_se_for_mais_curta(self):
        _, curta, _ = escolher(CENA, 0, lambda t, r=None: {"normal": "Você conhece esse cara?", "curta": "Você conhece esse cara?"})
        self.assertIsNone(curta)


class FrasePartida(unittest.TestCase):
    def test_acha_a_frase_partida_em_falas_do_mesmo_personagem(self):
        self.assertEqual(grupos(CENA), [[1, 2]])
        # Outro personagem, ou a seguinte começando com maiúscula, não forma grupo.
        solta = [dict(CENA[1]), dict(CENA[2], source_text="Terrible! And also old.")]
        self.assertEqual(grupos(solta), [])
        longe = [dict(CENA[1]), dict(CENA[2], start=4., end=5.)]
        self.assertEqual(grupos(longe), [])


class Minima(unittest.TestCase):
    def test_conta_silabas_por_grupo_de_vogais(self):
        self.assertEqual([silabas(t) for t in ("Tô bem.", "Sério? Vou checar a placa.", "É.")], [2, 8, 1])

    def test_aceita_a_que_cabe_e_encurta(self):
        self.assertEqual(escolher_minima("Really? We gotta run these plates.", "Sério? A gente verifica as placas.", 8,
                                         lambda t: {"minima": "Sério? Vou checar a placa."}), ("Sério? Vou checar a placa.", []))

    def test_recusa_a_que_passa_das_silabas_ou_nao_encurta(self):
        respostas = iter([{"minima": "Sério? A gente tem que verificar todas as placas."}, {"minima": "Sério? A gente verifica as placas."},
                          {"minima": "Sério? Vou ver a placa."}])
        texto, recusas = escolher_minima("Really? We gotta run these plates.", "Sério? A gente verifica as placas.", 8,
                                         lambda t: next(respostas))
        self.assertEqual(texto, "Sério? Vou ver a placa.")
        self.assertEqual(len(recusas), 2)

    def test_nao_aceita_quem_troca_pergunta_por_afirmacao(self):
        texto, _ = escolher_minima("You good over there?", "Tudo certo aí?", 4, lambda t: {"minima": "Tá bem."})
        self.assertIsNone(texto)


class Genero(unittest.TestCase):
    def test_adjetivo_solto_concorda_com_quem_ouve(self):
        self.assertEqual(corrigir_genero("Maldoso! E também louco.", "female"),
                         ("Maldosa! E também louca.", ["Maldoso → maldosa", "louco → louca"]))
        self.assertEqual(corrigir_genero("Você é bem... grossa!", "male")[0], "Você é bem... grosso!")

    def test_frase_sobre_si_concorda_com_quem_fala(self):
        # Uma mulher falando com um homem: o adjetivo é dela.
        self.assertEqual(corrigir_genero("Não me chama de louco.", "male", "female")[0], "Não me chama de louca.")
        self.assertEqual(corrigir_genero("Eu tô louco.", "female", "male"), ("Eu tô louco.", []))
        self.assertEqual(corrigir_genero("Eu tô cansado.", "male", None), ("Eu tô cansado.", []))

    def test_nao_mexe_quando_fala_de_outra_pessoa(self):
        for texto in ("Ele é louco.", "Esse cara é maluco.", "Ela é louca mesmo, hein."):
            self.assertEqual(corrigir_genero(texto, "female", "male"), (texto, []))

    def test_sem_genero_conhecido_nao_mexe(self):
        self.assertEqual(corrigir_genero("E também louco.", None), ("E também louco.", []))

    def test_o_que_ja_concorda_fica(self):
        self.assertEqual(corrigir_genero("Tá louca?", "female"), ("Tá louca?", []))


if __name__ == "__main__":
    unittest.main()
