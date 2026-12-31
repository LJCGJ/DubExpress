import unittest
from unittest.mock import patch

import numpy as np

import completo
from triagem import triagem


class Elenco(unittest.TestCase):
    def test_sobreposicao_aninhada_e_fronteira_exata(self):
        falas = [dict(segment_id=i, start=a, end=b) for i, a, b in
                 [("A", 0, 8), ("C", 5, 6), ("B", 1, 2), ("D", 8, 9)]]
        falas.append(dict(segment_id="E", start=10, end=11, overlapped=True))
        self.assertEqual(completo.sobreposicoes_originais(falas), {"A", "B", "C", "E"})

    def test_empate_entre_dois_outros_personagens_nao_muda_dono(self):
        f = dict(segment_id="S", character_id="A", start=1, end=3, speaker_status="uncertain")
        centros = {"A": np.array([0., 1.]), "B": np.array([1., 0.]), "C": np.array([.98, .199])}
        with patch("completo._vozes_tipicas", return_value=({"S": centros["B"]}, centros)):
            self.assertEqual(completo.revisar_personagens([f], {}, None, None), {})
            self.assertEqual(f["character_id"], "A")
            self.assertEqual(set(f["voz_ambigua"]), {"B", "C"})
            sem_empate = dict(f)
            sem_empate.pop("voz_ambigua")
            centros.pop("C")
            self.assertEqual(completo.revisar_personagens([sem_empate], {}, None, None), {"S": "A"})
            self.assertEqual(sem_empate["character_id"], "B")

    def test_guia_so_e_recuperada_com_margem_suficiente(self):
        falas = [dict(segment_id=i, character_id="A", start=0, end=2, speaker_status="uncertain") for i in "xy"]
        centros = {"A": np.array([1., 0.]), "B": np.array([0., 1.])}
        vetores = {"x": centros["A"], "y": np.array([.71, .704])}
        with patch("completo._vozes_tipicas", return_value=(vetores, centros)):
            completo.revisar_personagens(falas, {}, None, None)
        self.assertEqual(falas[0]["guia_confirmada_para"], "A")
        self.assertNotIn("guia_confirmada_para", falas[1])

    def test_regra_de_dialogo_respeita_revisao_e_direcao(self):
        for marca in ("reviewed", "direcao"):
            falas = [dict(segment_id="A", character_id="X", start=0., end=1., source_text="He went out."),
                     dict(segment_id="B", character_id="Y", start=1., end=1.4, source_text="What?", **{marca: True}),
                     dict(segment_id="C", character_id="Z", start=2., end=4., source_text="Stop.")]
            self.assertEqual(completo.reacao_do_citado(falas, {}, {"Z": "male"}), {})


class Revisao(unittest.TestCase):
    def setUp(self):
        self.rs = [dict(id=i, personagem="A", inicio=t, texto="Oi", audio=True) for t, i in enumerate("abc")]

    def test_pior_primeiro_e_sem_falso_cem_por_cento(self):
        self.rs[0].update(referencia_compativel=False, tom_instavel_final=True)
        self.rs[1].update(faixa="aprovada", faixa_final="rejeitada", palavras_finais=0., ouvido_final="outra fala")
        q = triagem(self.rs, [], {})
        self.assertEqual([f["id"] for f in q["fila"]], ["b", "a"])
        self.assertIn("outra fala", q["fila"][0]["alertas"][0]["motivo"])
        self.assertEqual(len(q["fila"][1]["alertas"]), 2)
        self.assertEqual(q["personagens"]["A"]["reconferidas"], 1)
        self.assertEqual(q["personagens"]["A"]["revisar_pronuncia"], 1)

    def test_conflito_ativo_separado_da_janela_e_pendencia(self):
        self.rs[0].update(passa_da_janela_s=.09)
        self.rs[1].update(audio=False)
        q = triagem(self.rs, [], {"c": .07})
        self.assertEqual([(f["id"], f["prioridade"]) for f in q["fila"]],
                         [("b", "P0"), ("c", "P0"), ("a", "P1")])

    def test_guia_vetada_e_referencia_emprestada(self):
        linhas = [dict(segment_id="b", guias_recusadas=["b"], referencia_emergencial=True)]
        q = triagem(self.rs, linhas, {})
        self.assertEqual(q["personagens"]["A"]["guias_recusadas"], 1)
        self.assertEqual(q["fila"][0]["prioridade"], "P0")
