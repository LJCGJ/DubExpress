import unittest

from alinhamento import alinhar, frases, localizar


def palavras(texto, inicio=0., passo=.3):
    """Uma palavra a cada `passo` segundos; "|1.5" pula para um tempo."""
    saida, t = [], inicio
    for p in texto.split():
        if p.startswith("|"):
            t = float(p[1:])
            continue
        saida.append((round(t, 2), round(t + passo - .05, 2), p))
        t += passo
    return saida


class Alinhamento(unittest.TestCase):
    def cena(self):
        # Como a segmentação entrega: as duas perguntas juntas, antes da ordem.
        return [dict(segment_id="S33", character_id="L", start=8.2, end=9.6, source_text="Don't you call me crazy, bro.", target_text="Não me chama de louca!"),
                dict(segment_id="S34", character_id="J", start=9.6, end=10.1, source_text="Why? Crazy?", target_text="Por quê? Louca?"),
                dict(segment_id="S35", character_id="P", start=10.1, end=11.7, source_text="I said that's enough.", target_text="Eu disse que chega."),
                dict(segment_id="S36", character_id="L", start=11.7, end=12.6, source_text="One more time, man.", target_text="De novo, cara!")]

    ouvido = palavras("|7.9 don't you call me crazy bro |9.55 why |9.95 I said that's enough |11.0 crazy |11.4 one more time man")

    def test_interrupcao_divide_a_fala_e_respeita_a_ordem_do_original(self):
        falas, movidas, divididas = alinhar(self.cena(), self.ouvido)
        self.assertEqual([f["segment_id"] for f in falas], ["S33", "S34a", "S35", "S34b", "S36"])
        a, b = falas[1], falas[3]
        self.assertEqual((a["source_text"], a["target_text"], b["source_text"], b["target_text"]),
                         ("Why?", "Por quê?", "Crazy?", "Louca?"))
        self.assertEqual((a["pai"], b["pai"], a["character_id"], b["nao_juntar"]), ("S34", "S34", "J", True))
        self.assertAlmostEqual(b["start"], 10.95)
        self.assertEqual(divididas[0]["no_meio"], ["S35"])
        # Cada conteúdo uma vez só.
        self.assertEqual(sum(f["source_text"].count("Crazy?") for f in falas), 1)

    def test_duas_perguntas_do_mesmo_personagem_sem_ninguem_no_meio_ficam_juntas(self):
        cena = self.cena()
        ouvido = palavras("|7.9 don't you call me crazy bro |9.55 why crazy |10.2 I said that's enough |11.4 one more time man")
        falas, _, divididas = alinhar(cena, ouvido)
        self.assertEqual([f["segment_id"] for f in falas], ["S33", "S34", "S35", "S36"])
        self.assertEqual(divididas, [])

    def test_sem_traducao_frase_a_frase_a_segunda_parte_fica_para_traduzir(self):
        cena = self.cena()
        cena[1]["target_text"] = "Por quê?"
        falas, _, _ = alinhar(cena, self.ouvido)
        self.assertEqual((falas[1]["target_text"], falas[3]["target_text"]), ("Por quê?", ""))

    def test_fala_que_entrou_tarde_volta_para_onde_foi_dita(self):
        cena = [dict(segment_id="A", character_id="L", start=1., end=4.8, source_text="She has cataracts.", target_text="x"),
                dict(segment_id="B", character_id="P", start=5.6, end=6., source_text="That's enough.", target_text="Chega."),
                dict(segment_id="C", character_id="J", start=6.2, end=7.5, source_text="Oh, yeah? Well, you're pretty mean!", target_text="y")]
        ouvido = palavras("|3.0 she has cataracts |4.1 that's enough |4.6 yeah well you're pretty mean")
        falas, movidas, _ = alinhar(cena, ouvido)
        b = next(f for f in falas if f["segment_id"] == "B")
        self.assertAlmostEqual(b["start"], 4.05)
        self.assertEqual(b["inicio_do_dub"], 5.6)
        self.assertIn("B", [m["id"] for m in movidas])
        # Ninguém fica por cima de ninguém.
        for antes, depois in zip(falas, falas[1:]):
            self.assertLessEqual(antes["end"], depois["start"] + 1e-6)

    def test_comeco_e_fim_encostam_no_som(self):
        import numpy as np
        from alinhamento import ajustar_ao_som
        sr = 1000
        audio = np.zeros(5 * sr)
        audio[1300:2100] = .5 * np.sin(np.arange(800) * .3)   # som de 1,30 a 2,10 s
        falas = [dict(segment_id="A", start=1., end=2.4), dict(segment_id="B", start=3., end=4.)]
        ajustar_ao_som(falas, {"A", "B"}, audio, sr)
        self.assertAlmostEqual(falas[0]["start"], 1.27, places=2)
        self.assertAlmostEqual(falas[0]["end"], 2.16, places=2)
        self.assertEqual((falas[1]["start"], falas[1]["end"]), (3., 4.))  # silêncio: fica como está

    def test_fala_revisada_a_mao_nao_muda(self):
        cena = self.cena()
        for f in cena:
            f["reviewed"] = True
        falas, movidas, divididas = alinhar(cena, self.ouvido)
        self.assertEqual((movidas, divididas, len(falas)), ([], [], 4))

    def test_palavra_repetida_fica_com_a_ocorrencia_certa(self):
        achadas, dono = localizar(self.cena(), self.ouvido)
        self.assertEqual(self.ouvido[achadas["S34"][1][0]][0], 11.0)
        self.assertEqual(frases("Oh, yeah? Well, you're pretty..."), ["Oh, yeah?", "Well, you're pretty..."])


if __name__ == "__main__":
    unittest.main()
