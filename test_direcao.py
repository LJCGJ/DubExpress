import tempfile
import unittest
from pathlib import Path

import numpy as np

import adaptar
import completo
import direcao
import dub
import intencao
from motor import SR


class Direcao(unittest.TestCase):
    def setUp(self):
        self.plano = dub.json_ler(Path(__file__).parent/"exemplos/direcao.json")
        self.falas = [dict(segment_id=k, start=p, end=f, source_text=t, character_id=c,
                           target_text="Original.", audio_hash="velha")
                      for k, p, f, t, c in [
                          ("SEG_0034", 89.58, 90.28, "Why? Crazy?", "J"),
                          ("SEG_0035", 90.32, 91.56, "I said that's enough.", "P"),
                          ("SEG_0036", 91.56, 92.84, "One more time, man.", "L")]]
        self.nomes = dict(J="Jason", P="Policial", L="Lucia")

    def aplicar(self):
        return direcao.aplicar(self.falas, self.nomes, self.plano, 95)

    def test_interrupcao_e_tempos_travados(self):
        falas = self.aplicar()
        self.assertEqual(completo.juntar_frases(falas), 0)
        with tempfile.TemporaryDirectory() as pasta:
            linhas = completo.montar_roteiro(Path(pasta), falas, self.nomes)
        self.assertEqual([l["target_text"] for l in linhas],
                         ["Por quê?", "Eu disse chega!", "Maluca?", "Repete isso!"])
        self.assertEqual([l["character_id"] for l in linhas], ["Jason", "Policial", "Jason", "Lucia"])
        self.assertEqual(completo.replanejar(linhas, {l["segment_id"]: 2 for l in linhas}), {})
        self.assertEqual([l["start"] for l in linhas], [89.58, 90.09, 91.10, 91.76])
        self.assertTrue(all(not f["audio_hash"] for f in falas))
        self.assertEqual(self.falas[0]["audio_hash"], "velha")

    def test_identidade_e_texto_protegidos(self):
        self.plano["SEG_0034"][0]["personagem"] = "Lucia"
        falas = self.aplicar()
        self.assertEqual(falas[0]["character_id"], "L")
        self.assertEqual(completo.revisar_traducao(falas, self.nomes, {}, {}, object()), ({}, {}, []))

    def test_recusa_outro_video_e_choque(self):
        for campo, valor in [("ingles", "Outro"), ("inicio", 89.95), ("fim", 98),
                             ("personagem", "Z"), ("estilo", "novo")]:
            parte = self.plano["SEG_0035"][0]
            original = parte.copy()
            with self.subTest(campo=campo), self.assertRaises(ValueError):
                parte[campo] = valor
                self.aplicar()
            self.plano["SEG_0035"][0] = original

    def test_diagnostico_temporal(self):
        self.assertNotIn("não coube", dub.motivo_descarte([1.71], 2.08, 1.15))
        self.assertIn("não coube", dub.motivo_descarte([2.19], 1.52, 1.15))

    def test_intencao_preservada(self):
        for en, ruim, bom in [("You're fucking dead!", "Vai se ferrar!", "Eu vou te matar!"),
                              ("Wanna get out of here?", "Sai daqui?", "Vamos sair daqui?"),
                              ("That's enough.", "É o suficiente.", "Chega!"),
                              ("Really? We gotta run these plates.", "Sério? Checar placas.", "Sério? Vou ver a placa.")]:
            self.assertTrue(intencao.alertas(en, ruim))
            self.assertFalse(intencao.alertas(en, bom))
        self.assertFalse(intencao.alertas("Get out of here!", "Sai daqui!"))
        self.assertIn("avaliação inconclusiva", adaptar.fidelidade("Take the car.", "Vai.", None))

    def test_convite_calmo_vai_ao_maior_e_ordem_e_recusada(self):
        class Modelo:
            def adaptar(self, cena, k, recusada=None):
                return None, "Sai daqui?", []
            def fidelidade(self, en, pt):
                return []
        fala = dict(self.falas[0], source_text="Wanna get out of here?", target_text="Vamos sair daqui?")
        _, recusas, ids = completo.revisar_traducao([fala], self.nomes, {}, {}, Modelo(), maior=Modelo(), regras=False)
        self.assertEqual(ids, ["SEG_0034"])
        self.assertEqual(fala["alternativas"], [])
        self.assertIn("convite virou ordem", recusas[ids[0]][0])

    def test_preserva_alternativa_curta_em_empate(self):
        class Pequeno:
            def adaptar(self, cena, k):
                return None, None, []
            def fidelidade(self, en, pt):
                return []
        class Maior:
            def adaptar(self, cena, k):
                return None, "Eu dirijo.", []
        fala = dict(self.falas[0], source_text="I'm driving.", target_text="Eu tô dirigindo.")
        completo.revisar_traducao([fala], self.nomes, {}, {}, Pequeno(), maior=Maior(), regras=False)
        self.assertIn("Eu dirijo.", fala["alternativas"])

    def test_separa_tensao_e_grito_com_material_suficiente(self):
        falas, medidas, ondas = [], {}, []
        for i, nivel in enumerate([.10]*6 + [.40]*4):
            ondas.append(nivel*np.sin(2*np.pi*180*np.arange(SR*2)/SR))
            falas.append(dict(segment_id=str(i), character_id="J", start=i*2, end=i*2+1.8))
            medidas[str(i)] = .5 if i < 6 else .76 if i < 8 else .9
        with tempfile.TemporaryDirectory() as tmp:
            mapa, _, _ = completo.referencias_originais(falas, self.nomes, np.concatenate(ondas),
                                                         Path(tmp), {}, medida=medidas)
            self.assertNotEqual(mapa["Jason"]["tenso"], mapa["Jason"]["urgente"])
