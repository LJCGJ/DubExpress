"""Mixagem por blocos. Só remove a voz original onde há uma substituição pronta."""
from contextlib import ExitStack
import wave

import numpy as np

from motor import ff

TAXA = 44100


def _pcm(pilha, origem, pasta, nome):
    try:
        w = pilha.enter_context(wave.open(str(origem), "rb"))
        if w.getparams()[:3] == (2, 2, TAXA):
            return w
    except (wave.Error, EOFError):
        pass
    temporario = pasta / (nome + ".tmp.wav")
    pilha.callback(temporario.unlink, missing_ok=True)
    pan = ["-af", "pan=stereo|c0=c0|c1=c0"] if nome == "voz" else []
    ff("-y", "-i", origem, "-map", "0:a:0", *pan, "-ac", 2, "-ar", TAXA,
       "-c:a", "pcm_s16le", temporario)
    return pilha.enter_context(wave.open(str(temporario), "rb"))


def _ler(w, n):
    dados = np.frombuffer(w.readframes(n), "<i2").reshape(-1, 2)
    if len(dados) < n:
        dados = np.pad(dados, ((0, n-len(dados)), (0, 0)))
    return dados.astype("f")


def _unir(intervalos):
    saida = []
    for a, b in sorted(intervalos):
        if saida and a <= saida[-1][1]:
            saida[-1] = (saida[-1][0], max(saida[-1][1], b))
        else:
            saida.append((a, b))
    return saida


def _mascara(ini, n, janelas, rampa):
    peso = np.zeros(n, "f")
    for i, j in janelas:
        a, b = max(ini, i), min(ini+n, j)
        if a >= b:
            continue
        t = np.arange(a, b)
        peso[a-ini:b-ini] = np.minimum(1, np.minimum(t-i+1, j-t)/rampa)
    return peso[:, None]


def montar(pasta, fonte, fundo, linhas, relatorio, ganho, proteger):
    ativas = {r["id"]: r for r in relatorio if r["audio"]}
    # A reamostragem pode espalhar amostras para antes do início da voz.
    falas = _unir((round(l["start"]*TAXA),
                   round((l["end"] + ativas[l["segment_id"]].get("passa_da_janela_s", 0))*TAXA))
                  for l in linhas if l["segment_id"] in ativas)
    intervalos = _unir((round(l.get("inicio_do_ator", l["start"])*TAXA),
                       round(l.get("fim_do_ator", l["end"])*TAXA))
                      for l in linhas if l["segment_id"] in ativas)
    vetos = _unir((round(i*TAXA), round(j*TAXA)) for i, j in proteger)
    destino = pasta / "dublagem.wav"
    with ExitStack() as pilha:
        original = _pcm(pilha, fonte, pasta, "original")
        base = _pcm(pilha, fundo, pasta, "fundo") if ativas else None
        voz = _pcm(pilha, pasta / "previa.wav", pasta, "voz") if ativas else None
        saida = pilha.enter_context(wave.open(str(destino), "wb"))
        saida.setparams(original.getparams())
        total = original.getnframes()
        if base and abs(base.getnframes()-total) > TAXA//4:
            raise ValueError("A duração do fundo difere do original. Confira o projeto.")
        for ini in range(0, total, TAXA*5):
            n = min(total-ini, TAXA*5)
            orig = _ler(original, n)
            if voz:
                peso = _mascara(ini, n, intervalos, round(.015*TAXA))
                pt = _ler(voz, n) * _mascara(ini, n, falas, 1)
                mix = orig + (_ler(base, n)-orig)*peso + ganho*pt
                # Última barreira, inclusive para a cauda do filtro de reamostragem.
                np.copyto(mix, orig, where=_mascara(ini, n, vetos, 1).astype(bool))
                orig = np.clip(np.rint(mix), -32768, 32767)
            saida.writeframesraw(orig.astype("<i2").tobytes())
    return destino
