"""Edição manual da cena V4. Os tempos em segundos valem só para estas gravações."""
import json

import numpy as np
import parselmouth as pm
from parselmouth.praat import call
from scipy import signal
from scipy.io import wavfile

from motor import SR, tempo
from timbre import _transpor


def unir(*partes):
    saida = []
    for trecho in partes:
        if np.isscalar(trecho):
            saida.append(np.zeros(round(trecho*SR)))
            continue
        x = trecho.copy()
        n = min(len(x)//2, 115)
        t = np.linspace(0, np.pi/2, n)
        x[:n] *= np.sin(t)**2
        x[-n:] *= np.cos(t)**2
        saida.append(x)
    return np.concatenate(saida)


def fundir(a, b, duracao, alinhar=False):
    n = round(duracao*SR)
    if alinhar:
        # Ajusta a junção entre vogais em até 9 ms pela correlação das ondas.
        i = signal.correlate(b[:n+round(.009*SR)], a[-n:], "valid").argmax()
        b = b[i:]
    t = np.linspace(0, 1, n)
    return np.r_[a[:-n], a[-n:]*np.cos(t*np.pi/2) + b[:n]*np.sin(t*np.pi/2), b[n:]]


def vogal(x, *janelas):
    """Equalização local. Cada banda informa centro e largura em Hz e ganho em dB."""
    janela = dict(nperseg=768, noverlap=720, nfft=1536)
    f, t, espectro = signal.stft(x, SR, **janela)
    ganho = np.zeros_like(abs(espectro))
    for inicio, fim, borda, bandas in janelas:
        peso = np.clip(np.minimum(t-inicio, fim-t)/borda, 0, 1)
        for hz, largura, db in bandas:
            ganho += db*peso[None, :]*np.exp(-.5*((f-hz)/largura)**2)[:, None]
    y = signal.istft(espectro * 10**(ganho/20), SR, **janela)[1][:len(x)]

    def energia(z):
        return np.sqrt(1e-7 + signal.fftconvolve(z*z, np.hanning(1051)/525, mode="same"))

    return y * np.clip(energia(x)/energia(y), .42, 2)


def entoar(x, tons, ritmo=()):
    som = pm.Sound(x, SR)
    m = call(som, "To Manipulation", .01, 70, 480)
    curva = call(m, "Extract pitch tier")
    duracao = call(m, "Extract duration tier")
    for t, fator in ritmo:
        call(duracao, "Add point", t, fator)
    call([m, duracao], "Replace duration tier")
    call(curva, "Remove points between", 0, som.duration)
    for t, hz in tons:
        call(curva, "Add point", t, hz)
    call([m, curva], "Replace pitch tier")
    return call(m, "Get resynthesis (overlap-add)").values[0].copy()


def recortes(fontes):
    def trecho(nome, inicio=0, fim=7):
        sr, x = wavfile.read(fontes/(nome+".wav"))
        if sr != SR or x.ndim != 1 or x.dtype != np.int16:
            raise ValueError(f"Fonte incompatível: {nome}")
        return x[round(inicio*SR):round(fim*SR)].astype(float)/32768

    # Lucia, “minha vó” e “repete isso”.
    vo = vogal(trecho("l2", 0, 2.071),
               (.895, 1.055, .033, [(460, 115, -10.8), (660, 102, 13.5), (1060, 160, 4.05)]))
    e = entoar(trecho("91.66", .146, .282), [(.01, 320), (.066, 345), (.132, 336)])*1.6
    e = vogal(e, (0, len(e)/SR, .018,
                  [(630, 115, 6), (900, 128, -9), (1550, 150, -6), (2000, 234, 8)]))
    repete = unir(trecho("p", 0, .148), e, trecho("p", .288))

    # Jason, “sério?” e a ligação entre “você” e “é”.
    inicio = vogal(trecho("e3", 0, .386),
                   (.16, .392, .05, [(420, 110, -9.72), (610, 85, 19.44),
                                      (1860, 175, 9.72), (2440, 180, 4.32)]),
                   (.378, .49, .032, [(1070, 360, -12.96), (1900, 310, 14.04),
                                      (375, 140, -7.56), (280, 100, 5.4)]))
    rio = _transpor(trecho("84.42", .264, .445), 1.5)*10**.25
    voce = vogal(trecho("e3"),
                 (1.101, 1.231, .02, [(565, 100, -12), (335, 96, 8), (1075, 170, -4)]),
                 (1.331, 1.459, .024, [(1900, 220, 3), (500, 110, 2)]))
    voce = voce[round(.962*SR):round(1.401*SR)]
    eh = entoar(trecho("25.04", .254, .377), [(0, 154), (.053, 161), (.118, 173)])
    eh = vogal(eh, (0, .123, .02, [(520, 125, 2), (2000, 170, -1),
                                   (2520, 188, -4), (3200, 370, -4)]))
    eh *= np.std(voce[-950:])/np.std(eh)*.8
    frase = fundir(fundir(voce, eh, .03, True), trecho("e3", 1.424, 2.29), .024, True)
    serio = unir(fundir(inicio, rio, .012), .55, frase, .182, trecho("e3", 2.328, 3.21))

    # Recupera “só” e “pra” com fragmentos de outras tomadas de Jason.
    o = entoar(trecho("e3", 1.792, 1.928), [(0, 154), (.048, 165), (.092, 155), (.13, 143)],
               [(0, .83), (.13, .8)])
    o *= .62*np.interp(np.arange(len(o))/len(o), [0, .19, .57, .78, 1], [.28, 1, 1, .7, .13])
    calma = unir(trecho("q2", 0, .59), .04, fundir(trecho("q2", .61, .865), o, .014),
                 .016, trecho("q2", .928, 2.049))
    pra = unir(trecho("r", 0, .441), .012, trecho("95.06", .414, .602)*2.6,
               .02, trecho("r", .627, 1.21))
    # Amostra, filtro, nível em dB, ataque na cena, semitons, velocidade.
    return {"F08": (vo, "L", -23, 18.3176, -.85, .96),
            "F10": (serio, "J", -23, 21.098, 0, 1),
            "F15": (repete, "L", -21, 28.4184, -1.7, .95),
            "F16": (calma, "J", -23, 29.374, 0, 1.065),
            "F17": (pra, "J", -25, 31.6636, 0, 1.02)}


def finalizar(x, filtro, db, ataque, semitons, taxa, tamanho):
    """Reconstrói o nível e as reflexões estéreo da V4 na mesma janela de 44,1 kHz."""
    sr = 44100
    if semitons:
        x = _transpor(x, semitons)
    x = signal.fftconvolve(x, filtro, mode="same")
    passa = signal.butter(2, [82, 10200], btype="bandpass", fs=SR, output="sos")
    x = signal.sosfilt(passa, x)
    if taxa != 1:
        x = tempo(np.pad(x, (0, 2400)), taxa)
    rms = np.sqrt(np.mean(x[:len(x)//240*240].reshape(-1, 240)**2, 1))
    ativos = np.flatnonzero(rms > rms.max()*.035)
    inicio, fim = ativos[0]*.01, (ativos[-1]+1)*.01
    x = signal.resample_poly(x, 147, 80)
    x *= 10**(db/20)/np.sqrt(np.mean(x[int(inicio*sr):int(fim*sr)]**2))
    x = .69*np.tanh(x/.69)
    x[:120] *= np.linspace(0, 1, 120)
    x[-660:] *= np.linspace(1, 0, 660)
    p = round((ataque-inicio)*sr)
    saida = np.zeros((tamanho, 2))
    for c in range(2):
        for atraso, ganho in [(0, 1), (.019+c*.009, .065), (.038+c*.011, -.044),
                              (.071+c*.008, .035), (.144+c*.017, .017)]:
            u = p + round(sr*atraso)
            a, b = max(u, 0), min(u+len(x), tamanho)
            saida[a:b, c] += x[a-u:b-u]*ganho*1.33
    saida[-512:] *= np.linspace(1, 0, 512)[:, None]
    if not np.isfinite(saida).all() or abs(saida).max() >= 1:
        raise ValueError("Sinal inválido ou acima do limite.")
    return np.rint(saida*32767).astype("int16")


def editar(fontes, cena, base):
    filtros = json.loads((fontes/"filtros.json").read_text(encoding="utf-8"))
    falas = {f["id"]: f for f in cena["falas"]}
    tomadas = {}
    for chave, (x, voz, db, alvo, delta, taxa) in recortes(fontes).items():
        fala = falas[chave]
        sr, anterior = wavfile.read(base/fala["wav"])
        audio = finalizar(x, filtros[voz], db, alvo-fala["inicio"], delta, taxa, len(anterior))
        tomadas[chave] = fontes/(chave+".wav")
        wavfile.write(tomadas[chave], sr, audio)
    return tomadas
