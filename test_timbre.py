"""Testes com sinais artificiais, sem pesos ou gravações pessoais."""
import unittest
from unittest.mock import patch

import numpy as np

from motor import SR

try:
    import timbre
except ModuleNotFoundError as exc:
    if exc.name not in ("parselmouth", "scipy"):
        raise
    timbre = None


def tom(hz):
    return (.23 * np.sin(2 * np.pi * np.arange(SR) * hz / SR)).astype("f")


@unittest.skipUnless(timbre, "requer requirements-timbre.txt")
class Ajuste(unittest.TestCase):
    def test_tom_manual_e_automatico(self):
        x = tom(180)
        for pedido, esperado in [(-.8, -.8), ("auto", 1.7), (0, 0)]:
            y, info = timbre.ajustar(x, tom(240), semitons=pedido)
            self.assertEqual(y.shape, x.shape)
            self.assertTrue(np.isfinite(y).all())
            self.assertLessEqual(abs(y).max(), .981)
            self.assertEqual(info["semitons"], esperado)
            self.assertAlmostEqual(timbre._tom(y), 180 * 2**(esperado/12), delta=3)

    def test_sem_guia_util_mantem_a_voz(self):
        x = tom(185)
        for ref in [None, np.zeros(SR), tom(160)[:1200]]:
            y, info = timbre.ajustar(x, ref)
            self.assertFalse(info["aplicado"])
            np.testing.assert_array_equal(x, y)

    def test_preserva_silencios_externos(self):
        x = np.pad(tom(200), (2000, 3000))
        y, _ = timbre.ajustar(x, tom(157), semitons="auto")
        self.assertTrue(np.all(y[:2000] == 0))
        self.assertTrue(np.all(y[-3000:] == 0))

    def test_isola_papeis_e_exclui_ambos_os_lados_da_sobreposicao(self):
        linhas = [dict(start=a, end=b) for a, b in [(0,1), (1,2), (1.8,3), (3,4)]]
        rel = [dict(audio=True, id=str(i), personagem=c) for i, c in enumerate("AABB")]
        x = np.concatenate([tom(f) for f in (120,170,225,195)])
        with patch("timbre.equalizacao", side_effect=lambda a,b: round(timbre._tom(a))):
            perfis, ids = timbre.perfis(linhas, rel, x, x)
        self.assertEqual(perfis, {"A":120, "B":195})
        self.assertEqual(ids, {"0", "3"})


@unittest.skipUnless(timbre, "requer requirements-timbre.txt")
class Elenco(unittest.TestCase):
    def test_perfil_comum_por_papel_exclui_duvidas(self):
        linhas = [dict(start=i, end=i+1, semitons="auto") for i in range(4)]
        linhas[1]["speaker_status"] = "uncertain"
        rel = [dict(audio=True, id=str(i), personagem=c) for i, c in enumerate("AAAB")]
        original = np.concatenate([tom(f) for f in (185,120,190,155)])
        trilha = np.tile(tom(175), 4)
        _, ids = timbre.perfis(linhas, rel, trilha, original)
        self.assertEqual(ids, {"0", "2", "3"})
        tons = timbre.tons_por_personagem(linhas, rel, trilha, original, ids)
        self.assertGreater(tons["A"], 0)
        self.assertLess(tons["B"], 0)


if __name__ == "__main__":
    unittest.main()
