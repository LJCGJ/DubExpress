"""Reutilização explícita de tomadas brutas entre prévias independentes."""
from hashlib import sha256
from importlib import metadata
import json
from pathlib import Path
import shutil
import wave

import numpy as np

from motor import SR


def hash_arquivo(p):
    h = sha256()
    with p.open("rb") as f:
        for bloco in iter(lambda: f.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest()


def assinatura(*dados):
    return sha256(json.dumps(dados, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def modelo(a):
    """Identifica os pesos ONNX locais. No PyTorch o usuário versiona o pacote de pesos."""
    onnx = a.modelo_onnx
    pacotes = ("onnxruntime", "tokenizers") if onnx else ("chatterbox-tts", "torch")
    versoes = []
    for nome in pacotes:
        try:
            versoes.append(metadata.version(nome))
        except metadata.PackageNotFoundError:
            versoes.append(None)
    adaptador = Path(__file__).with_name("neural_onnx.py" if onnx else "neural.py")
    if onnx:
        arquivos = [onnx / "tokenizer.json"]
        for nome in ("speech_encoder", "embed_tokens", "language_model_q4", "conditional_decoder"):
            arquivos.extend(onnx / "onnx" / (nome + s) for s in (".onnx", ".onnx_data"))
        pesos = [hash_arquivo(p) for p in arquivos]
    else:
        pesos = a.versao_modelo
    return assinatura("pt", SR, a.device, hash_arquivo(adaptador), versoes, pesos)


class Tomadas:
    def __init__(self, a):
        self.anterior = a.reutilizar.resolve() if a.reutilizar else None
        self.habilitado = bool(a.modelo_onnx or a.versao_modelo)
        self.modelo = None
        self.referencias = {}
        self.arquivos = {}
        if self.anterior:
            if not self.habilitado:
                raise ValueError("Para reutilizar com PyTorch, informe --versao-modelo nas duas execuções.")
            itens = json.loads((self.anterior / "tomadas.json").read_text(encoding="utf-8"))
            if not isinstance(itens, dict):
                raise ValueError("Índice de tomadas inválido.")
            self.arquivos = itens
        self.novas = {}

    def chave(self, a, nome, personagem, texto, ref, intensidade, seed):
        if not self.habilitado:
            return None
        if self.modelo is None:
            self.modelo = modelo(a)
        if ref and ref not in self.referencias:
            self.referencias[ref] = hash_arquivo(ref)
        return assinatura(self.modelo, nome, personagem, texto, self.referencias.get(ref), intensidade, seed)

    def recuperar(self, chave, destino):
        if not chave or chave not in self.arquivos:
            return None
        p = (self.anterior / "trechos" / destino.name).resolve()
        if not p.is_relative_to(self.anterior) or not p.is_file():
            return None
        try:
            if hash_arquivo(p) != self.arquivos[chave]:
                return None
            with wave.open(str(p)) as w:
                if (w.getnchannels(), w.getframerate(), w.getsampwidth()) != (1, SR, 2):
                    return None
                if not 0 < w.getnframes() <= 120 * SR:
                    return None
                x = np.frombuffer(w.readframes(w.getnframes()), "<i2")
                if len(x) != w.getnframes() or not x.any():
                    return None
            shutil.copyfile(p, destino)
            return x.astype("f") / 32767
        except (OSError, wave.Error, EOFError):
            return None

    def registrar(self, chave, caminho):
        if chave and caminho.is_file():
            self.novas[chave] = hash_arquivo(caminho)
