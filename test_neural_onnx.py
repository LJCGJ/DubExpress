import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np

try:
    import neural_onnx
except ImportError:  # sem onnxruntime ou tokenizers
    neural_onnx = None


@unittest.skipIf(neural_onnx is None, "requirements-onnx.txt não instalado")
class Sorteio(unittest.TestCase):
    def test_nunca_sorteia_um_codigo_que_o_decodificador_recusa(self):
        # O modelo prefere, de longe, um código de texto (8153). O sorteio deve
        # ficar nos sons de fala e terminar no código de fim.
        n = neural_onnx.NeuralOnnx.__new__(neural_onnx.NeuralOnnx)
        n.tokenizador = MagicMock()
        n.tokenizador.encode.return_value = SimpleNamespace(ids=[6563, 10, 11, 0, 6561])
        n.embed = MagicMock()
        n.embed.run.side_effect = lambda _, d: [np.zeros((1, d["input_ids"].size, 8), "f")]
        n.lm = MagicMock()
        n.lm.get_inputs.return_value = [SimpleNamespace(name="past_key_values.0.key")]
        passo = iter(range(100))

        def lm(_, dados):
            z = np.full((1, 1, 8194), -20., "f")
            z[0, 0, 8153] = 30
            z[0, 0, 6561] = 25
            k = next(passo)
            z[0, 0, 6562 if k >= 5 else 100 + k] = 10
            return [z, np.zeros((1, 16, 0, 64), "f")]

        n.lm.run.side_effect = lm
        tokens = n._tokens("oi", np.zeros((1, 3, 8), "f"), .5, 1)
        self.assertEqual(tokens.tolist(), [[100, 101, 102, 103, 104]])


if __name__ == "__main__":
    unittest.main()
