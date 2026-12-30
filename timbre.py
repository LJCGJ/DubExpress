"""Ajuste leve da voz dublada usando fala isolada, mono, a 24 kHz."""
import numpy as np
import parselmouth as pm
from parselmouth.praat import call
from scipy import signal
from scipy.ndimage import gaussian_filter1d

from motor import SR


def _tom(x):
    # Desconsidera silêncio e trechos sem vibração regular das cordas vocais.
    f = pm.Sound(x, SR).to_pitch(.01, 70, 500).selected_array["frequency"]
    f = f[f > 0]
    return float(np.median(f)) if len(f) >= 12 else None


def instavel(x):
    """Fração da fala com o tom a mais de 7 semitons da mediana.

    Alta quando a gravação tem duas vozes ou a tomada pula de grave para agudo.
    """
    f = pm.Sound(np.asarray(x, "float64"), SR).to_pitch(.01, 70, 600).selected_array["frequency"]
    f = f[f > 0]
    return float(np.mean(np.abs(12 * np.log2(f / np.median(f))) > 7)) if len(f) >= 15 else 0.


def variacao(x):
    """Quanto o tom sobe e desce na fala, em semitons (desvio em torno da mediana).

    Fala lida sem emoção fica perto de 1 a 2; discussão e grito passam de 3. Os pontos
    a mais de 7 semitons da mediana ficam de fora: são erro de medida ou troca de voz.
    """
    f = pm.Sound(np.asarray(x, "float64"), SR).to_pitch(.01, 70, 600).selected_array["frequency"]
    f = f[f > 0]
    if len(f) < 15:
        return 0.
    st = 12 * np.log2(f / np.median(f))
    st = st[np.abs(st) <= 7]
    return float(np.std(st)) if len(st) >= 10 else 0.


def _cores(x):
    # Espectro médio suavizado em escala logarítmica. Não tenta replicar
    # as harmônicas nem os fonemas do idioma original.
    f, p = signal.welch(x, SR, nperseg=1024, noverlap=768)
    escala = np.geomspace(75, 10500, 128)
    nivel = 10 * np.log10(np.maximum(p / max(p.sum(), 1e-12), 1e-9))
    return escala, gaussian_filter1d(np.interp(escala, f, nivel), 6)


def equalizacao(original, dublado):
    """Um filtro por personagem quando há várias tomadas disponíveis."""
    if min(len(original), len(dublado)) < SR * .5:
        return None
    if min(np.std(original), np.std(dublado)) < 1e-4:
        return None
    freq, alvo = _cores(original)
    _, atual = _cores(dublado)
    diferenca = alvo - atual
    ganho = np.clip(.65 * (diferenca - np.median(diferenca)), -3, 3)
    return signal.firwin2(513, np.r_[0, freq, SR / 2], np.r_[1, 10**(ganho/20), 1], fs=SR)


def _transpor(x, semitons):
    # Move a curva inteira mantendo a variação melódica da tomada em português.
    som = pm.Sound(x, SR)
    manipulacao = call(som, "To Manipulation", .01, 70, 500)
    curva = call(manipulacao, "Extract pitch tier")
    call(curva, "Multiply frequencies", 0., som.duration, 2**(semitons / 12))
    call([manipulacao, curva], "Replace pitch tier")
    return call(manipulacao, "Get resynthesis (overlap-add)").values[0].copy()


def ajustar(x, guia, filtro=None, semitons=0):
    """Retorna áudio de mesma duração e um diagnóstico. A guia deve ser só de um falante."""
    def manter(motivo):
        return x.copy(), {"aplicado": False, "motivo": motivo}

    if guia is None or min(len(x), len(guia)) < .20 * SR:
        return manter("Guia ausente ou trecho curto")
    if not np.isfinite(x).all() or not np.isfinite(guia).all():
        return manter("Amostras inválidas")
    if min(np.std(x), np.std(guia)) < 1e-4:
        return manter("Sinal insuficiente")
    atual, alvo = _tom(x), _tom(guia)
    if not atual or not alvo:
        return manter("Tom sem medição confiável")
    distancia = 12 * np.log2(alvo / atual)
    # Evita corrigir possíveis erros de oitava do detector.
    if semitons == "auto":
        delta = float(np.clip(.6 * distancia, -1.7, 1.7)) if .6 <= abs(distancia) < 10 else 0.
    else:
        if type(semitons) not in (int, float) or not -2 <= semitons <= 2:
            raise ValueError("Use semitons entre -2 e 2 ou auto.")
        delta = float(semitons)
    if filtro is None:
        filtro = equalizacao(guia, x)
    if not delta and filtro is None:
        return manter("Sem ajuste seguro")
    y = _transpor(x, delta) if delta else x.astype(float)
    if filtro is not None:
        y = signal.fftconvolve(y, filtro, mode="same")
    if len(y) != len(x) or not np.isfinite(y).all() or np.std(y) < 1e-6:
        return manter("Síntese instável")
    # Respeita os silêncios da montagem inclusive antes e depois da fala.
    seco = np.flatnonzero(x)
    y[:seco[0]] = 0
    y[seco[-1]+1:] = 0
    if not np.any(y):
        return manter("Sem áudio após ajuste")
    y *= min(np.linalg.norm(x) / np.linalg.norm(y), .98 / np.max(np.abs(y)))
    return y.astype("f"), dict(aplicado=True, semitons=round(delta, 2),
                               f0_guia_hz=round(alvo, 1), f0_antes_hz=round(atual, 1),
                               equalizacao=filtro is not None)


def perfis(linhas, relatorio, trilha, original):
    """Agrega até 20 s por personagem. Ignora janelas com mais de uma voz."""
    grupos = {}
    elegiveis = set()
    anterior = 0
    for i, (l, r) in enumerate(zip(linhas, relatorio)):
        ini, fim = (round(l[k] * SR) for k in ("start", "end"))
        proximo = round(linhas[i+1]["start"] * SR) if i+1 < len(linhas) else fim
        conflito = ini < anterior or fim > proximo or l.get("overlapped")
        anterior = max(anterior, fim)
        if conflito or not r["audio"] or not r["personagem"] or fim > len(original):
            continue
        elegiveis.add(r["id"])
        grupos.setdefault(r["personagem"], []).append((ini, fim))

    filtros = {}
    for personagem, janelas in grupos.items():
        pares = []
        restante = 20 * SR
        for ini, fim in janelas:
            fim = min(fim, ini + restante)
            a, b = original[ini:fim], trilha[ini:fim]
            if min(np.std(a), np.std(b)) < 1e-4:
                continue
            pares.append((a / np.std(a), b / np.std(b)))
            restante -= fim - ini
            if not restante:
                break
        if pares:
            filtros[personagem] = equalizacao(*(np.concatenate(lado) for lado in zip(*pares)))
    return filtros, elegiveis
