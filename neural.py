"""Adaptador opcional para Chatterbox Multilingual. Um modelo por execução."""
import os
from pathlib import Path
from motor import SR, salvar
import numpy as np


class Neural:
    def __init__(self, dispositivo, baixar=False):
        os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parent/"modelos"))
        if not baixar:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["TRANSFORMERS_OFFLINE"] = "1"
        import torch
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS
        self.torch = torch
        if dispositivo == "auto":
            dispositivo = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = ChatterboxMultilingualTTS.from_pretrained(device=dispositivo)

    def gerar(self, texto, ref, expressao, destino, seed, estilo=None):
        # `estilo` existe só no adaptador ONNX. Aqui a referência já define a leitura.
        self.torch.manual_seed(seed)
        if not ref and getattr(self, "usou_ref", False):
            raise ValueError("Defina uma voz para todos os personagens desta sessão.")
        self.usou_ref = bool(ref)
        wav = self.model.generate(text=texto, language_id="pt",
                                  audio_prompt_path=str(ref) if ref else None,
                                  exaggeration=expressao, cfg_weight=.32)
        x = wav.detach().cpu().numpy().reshape(-1).astype("f")
        if self.model.sr != SR or not len(x) or not np.isfinite(x).all():
            raise ValueError("Saída neural inválida ou diferente de 24 kHz")
        salvar(destino, x)
        return x

