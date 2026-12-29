"""Chatterbox Multilingual ONNX em CPU, com referências locais por personagem."""
from functools import lru_cache
import os
from pathlib import Path

import numpy as np

from motor import SR, ler, salvar


class NeuralOnnx:
    """Implementa o contrato de Neural. Não baixa arquivos durante a síntese."""

    def __init__(self, pasta):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        pasta = Path(pasta)
        op = ort.SessionOptions()
        op.intra_op_num_threads = min(4, os.cpu_count() or 1)
        op.inter_op_num_threads = 1
        op.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.tokenizador = Tokenizer.from_file(str(pasta / "tokenizer.json"))

        def abrir(nome):
            caminho = pasta / "onnx" / (nome + ".onnx")
            if not caminho.is_file() or not Path(str(caminho) + "_data").is_file():
                raise ValueError(f"Modelo ou pesos ausentes para {caminho.name}")
            return ort.InferenceSession(str(caminho), op, providers=["CPUExecutionProvider"])

        self.encoder = abrir("speech_encoder")
        self.embed = abrir("embed_tokens")
        self.lm = abrir("language_model_q4")
        self.decoder = abrir("conditional_decoder")
        self.referencia = lru_cache(maxsize=16)(self._codificar)

    def _codificar(self, caminho):
        x = ler(caminho)
        pico = np.max(np.abs(x), initial=0)
        if not 1 * SR <= len(x) <= 15 * SR or pico < .001:
            raise ValueError("Use uma referência audível com 1 a 15 segundos de fala isolada.")
        return self.encoder.run(None, {"audio_values": (x * (.75 / pico))[None].astype("f")})

    def _tokens(self, texto, cond, expressao, seed):
        # Formato do modelo onnx-community/chatterbox-multilingual-ONNX.
        rng = np.random.default_rng(seed)
        ids = np.array([self.tokenizador.encode("[pt]" + texto).ids], np.int64)
        pos = np.where(ids < 6561, np.arange(ids.size, dtype=np.int64)[None] - 1, 0)
        cache = {entrada.name: np.zeros((1, 16, 0, 64), "f")
                 for entrada in self.lm.get_inputs() if entrada.name.startswith("past_key_values.")}
        tokens = [6561]
        for i in range(256):
            x = self.embed.run(None, {"input_ids": ids, "position_ids": pos,
                                      "exaggeration": np.array([expressao], "f")})[0]
            if i == 0:
                x = np.concatenate((cond, x), axis=1)
                contexto = x.shape[1]
            mascara = np.ones((1, contexto + i), dtype=np.int64)
            logits, *novos = self.lm.run(None, {"inputs_embeds": x, "attention_mask": mascara, **cache})
            z = logits[0, -1].copy()
            # Só valem os 6561 sons de fala e o fim (6562). O modelo às vezes sorteia
            # um código de texto, que o decodificador não aceita e derrubava a execução.
            z[6561] = -np.inf
            z[6563:] = -np.inf
            z[tokens] = np.where(z[tokens] < 0, z[tokens] * 1.2, z[tokens] / 1.2)
            indices = np.argsort(-z)[:100]
            pesos = np.exp((z[indices] - z[indices[0]]) / .68)
            pesos[pesos < .05] = 0
            novo = int(rng.choice(indices, p=pesos / pesos.sum()))
            if novo == 6562:
                if len(tokens) < 4:
                    raise ValueError("Tomada sem fala utilizável.")
                return np.array([tokens[1:]], dtype=np.int64)
            tokens.append(novo)
            ids = np.array([[novo]], np.int64)
            pos = np.array([[i + 1]], np.int64)
            cache = dict(zip(cache, novos, strict=True))
        raise ValueError("A geração não terminou. Divida a fala ou troque a referência.")

    def identidade(self, audio):
        """Vetor de locutor de um trecho em memória, normalizado. Compara vozes entre falas."""
        x = np.asarray(audio, "f")
        pico = np.max(np.abs(x), initial=0)
        if len(x) < .4 * SR or pico < .001:
            return None
        if len(x) < SR:
            x = np.tile(x, int(np.ceil(SR / len(x))) + 1)
        x = x[:15 * SR - 1]
        v = self.encoder.run(None, {"audio_values": (x * (.75 / pico))[None].astype("f")})[2].reshape(-1)
        return v / max(float(np.linalg.norm(v)), 1e-9)

    def _entonacao(self, audio):
        """Condição de fala tirada de um áudio em memória. Só orienta o ritmo e a melodia."""
        x = np.asarray(audio, "f")
        pico = np.max(np.abs(x), initial=0)
        if not 1 * SR <= len(x) <= 15 * SR or pico < .001:
            return None
        return self.encoder.run(None, {"audio_values": (x * (.75 / pico))[None].astype("f")})[0]

    def gerar(self, texto, ref, expressao, destino, seed, estilo=None):
        """`estilo` é um trecho de fala que guia a entonação. O timbre vem sempre de `ref`."""
        if not ref:
            raise ValueError("Chatterbox ONNX exige uma referência por personagem.")
        cond, prefixo, identidade, contexto = self.referencia(ref)
        guiada = self._entonacao(estilo) if estilo is not None else None
        if guiada is not None:
            cond = guiada
        tokens = self._tokens(texto, cond, expressao, seed)
        dados = {"speech_tokens": np.concatenate((prefixo, tokens), axis=1),
                 "speaker_embeddings": identidade, "speaker_features": contexto}
        audio = self.decoder.run(None, dados)[0].reshape(-1).astype("f")
        if not np.isfinite(audio).all() or np.max(np.abs(audio), initial=0) < .001:
            raise ValueError("Saída neural inválida ou silenciosa.")
        salvar(destino, audio)
        return audio
