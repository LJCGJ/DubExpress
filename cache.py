"""Guarda cada tomada sintetizada para não gerar de novo o que não mudou.

Uma rodada só refaz as falas cujo texto, referência, intensidade, semente ou
guia mudaram. O resto volta do disco, idêntico: dá para experimentar uma
correção em poucas falas sem dublar a cena inteira outra vez.
"""
import hashlib
from pathlib import Path
import shutil

import numpy as np

from motor import ler


def _resumo_do_arquivo(caminho, vistos={}):
    p = Path(caminho).resolve()
    marca = (str(p), p.stat().st_mtime_ns, p.stat().st_size)
    if marca not in vistos:
        vistos[marca] = hashlib.sha256(p.read_bytes()).hexdigest()
    return vistos[marca]


class ComCache:
    """Embrulha um sintetizador que tenha `gerar(texto, ref, expressao, destino, seed, **extra)`."""

    def __init__(self, sintetizador, pasta, motor="onnx"):
        self.sintetizador, self.pasta, self.motor = sintetizador, Path(pasta), motor
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.reaproveitadas = self.geradas = 0

    def chave(self, texto, ref, expressao, seed, estilo):
        partes = [self.motor, texto, _resumo_do_arquivo(ref) if ref else "-", f"{float(expressao):.2f}", str(seed),
                  hashlib.sha256(np.ascontiguousarray(estilo, "<f4").tobytes()).hexdigest() if estilo is not None else "-"]
        return hashlib.sha256("\x1f".join(partes).encode("utf-8")).hexdigest()

    def gerar(self, texto, ref, expressao, destino, seed, estilo=None):
        guardada = self.pasta / (self.chave(texto, ref, expressao, seed, estilo) + ".wav")
        if guardada.is_file():
            shutil.copyfile(guardada, destino)
            self.reaproveitadas += 1
            return ler(destino)
        extra = {} if estilo is None else {"estilo": estilo}
        x = self.sintetizador.gerar(texto, ref, expressao, destino, seed, **extra)
        # Grava com outro nome e renomeia: uma rodada interrompida não deixa tomada pela metade.
        parcial = guardada.with_suffix(".parcial")
        shutil.copyfile(destino, parcial)
        parcial.replace(guardada)
        self.geradas += 1
        return x

    def __getattr__(self, nome):
        return getattr(self.sintetizador, nome)
