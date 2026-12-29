"""DubExpress • processamento local, mono a 24 kHz. Durações internas em amostras."""
import os
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 24000
STEP = SR // 100
LIMITE = 1.08


def ff(*args, dados=None):
    exe = os.getenv("DUB_FFMPEG") or shutil.which("ffmpeg")
    if not exe:
        opcao = Path(__file__).with_name("ffmpeg.exe")
        if not opcao.is_file():
            raise RuntimeError("Disponibilize ffmpeg no PATH ou ffmpeg.exe junto de motor.py.")
        exe = str(opcao)
    p = subprocess.run([exe, "-nostdin", "-loglevel", "error", *map(str, args)],
                       input=dados, capture_output=True)
    if p.returncode:
        raise ValueError(p.stderr.decode(errors="replace")[-900:])
    return p.stdout


def ler(p):
    data = ff("-i", p, "-map", "0:a:0", "-ac", 1, "-ar", SR, "-f", "f32le", "-")
    return np.nan_to_num(np.frombuffer(data, "<f4"), posinf=0, neginf=0)


def salvar(p, x):
    with wave.open(str(p), "wb") as w:
        w.setparams((1, 2, SR, 0, "NONE", ""))
        for i in range(0, len(x), 10 * SR):
            w.writeframes((np.clip(x[i:i+10*SR], -1, 1) * 32767).round().astype("<i2").tobytes())


def rms(x):
    return np.sqrt(np.mean(np.square(x), dtype=np.float64) + 1e-12)


def envelope(x):
    if not len(x):
        return np.array([])
    y = np.pad(x, (0, -len(x) % STEP)).reshape(-1, STEP)
    return np.sqrt(np.mean(y*y, axis=1))


def blocos(x, pausa=18, margem=2):
    """Limiar relativo em quadros de 10 ms. Não substitui reconhecimento de fala."""
    e = envelope(x)
    if not len(e):
        return []
    ativo = e > max(.001, .045 * e.max())
    limites = np.flatnonzero(np.diff(np.r_[0, ativo, 0])).reshape(-1, 2)
    grupos = []
    for a, b in limites:
        if b-a < 2:
            continue
        if grupos and a-grupos[-1][1] < pausa:
            grupos[-1][1] = b
        else:
            grupos.append([a, b])
    return [(max(0, int(a-margem)*STEP), min(len(x), int(b+margem)*STEP))
            for a, b in grupos if b-a >= 4]


def recorte(x):
    b = blocos(x, margem=3)
    if not b:
        raise ValueError("Sem sinal de fala utilizável")
    return x[b[0][0]:b[-1][1]]


def intensidade(x):
    """Controla variação expressiva, sem atribuir uma emoção pelo volume."""
    r = envelope(x)
    forte = r[r > max(0.001, r.max(initial=0)*.15)]
    if len(forte) < 10:
        return .5
    d = 20*np.log10(np.percentile(forte, 90)/np.percentile(forte, 15))
    return round(float(np.clip(.48 + .025*(d-8), .38, .68)), 2)


def dinamica(x, guia):
    # Transfere apenas a tendência lenta do nível. Preserva consoantes e identidade.
    if guia is None or min(len(guia), len(x)) < SR*.3:
        return x
    def curva(y):
        e = envelope(y)
        suave = np.convolve(np.pad(e, (10, 10), mode="edge"), np.ones(21)/21, "valid")
        db = 20*np.log10(suave + 1e-5)
        return db - np.median(db)
    a, b = curva(guia), curva(x)
    alvo = np.interp(np.linspace(0, 1, len(b)), np.linspace(0, 1, len(a)), a)
    delta = np.clip(.38*(alvo-b), -3, 3)
    ganho = np.interp(np.arange(len(x)), np.arange(len(delta))*STEP, delta)
    return (x * 10**(ganho/20)).astype("f")


def tempo(x, taxa):
    raw = ff("-f", "f32le", "-ar", SR, "-ac", 1, "-i", "-", "-af",
             f"atempo={taxa:.8f}", "-f", "f32le", "-", dados=x.astype("<f4").tobytes())
    return np.frombuffer(raw, dtype="<f4").copy()


def encaixar(x, n, guia=None):
    """Retorna uma tomada inteira ou recusa. Nunca corta o fim para fazê-la caber."""
    if n <= 0 or len(x) > n*LIMITE:
        raise ValueError("Excede 1,08×. Encurte o texto ou grave outra tomada.")
    taxa = 1.
    y = x.copy()
    if len(x) > n:
        # O atempo não garante uma quantidade exata de amostras.
        # Cada tentativa recomeça do áudio intacto.
        for reserva in (0.008, .025):
            taxa = min(LIMITE, len(x)/n + reserva)
            y = tempo(x, taxa)
            if len(y) <= n:
                break
        if len(y) > n:
            raise ValueError("Resultado do atempo longo demais. Regrave ou adapte a fala.")
        if len(y) < len(x)/LIMITE - 1 or not blocos(y):
            raise ValueError("Duração efetiva fora da tolerância. Tente outra tomada.")
    y = dinamica(y, guia)
    m = min(72, len(y)//2)
    if m:
        r = np.linspace(0, 1, m)
        y[:m] *= r
        y[-m:] *= r[::-1]
    return y, taxa


def espaco_livre(fim, proximo, maximo_ms, original):
    """Reserva 150 ms antes da fala seguinte. A guia pode vetar o uso da pausa."""
    extra = min(round(maximo_ms*SR/1000), max(0, proximo - fim - round(.15*SR)))
    if extra and original is not None:
        if fim + extra > len(original):
            return 0
        # O fundo residual da separação pode preencher o intervalo inteiro.
        # Pare no primeiro quadro acima de aproximadamente -46 dBFS.
        ativos = np.flatnonzero(envelope(original[fim:fim+extra]) > .005)
        if len(ativos):
            extra = int(ativos[0]) * STEP
    return extra


def posicionar(x, n, guia=None, extra=0):
    src = blocos(x, pausa=24)
    alvo = blocos(guia, pausa=24) if guia is not None else []
    avisos = []
    if guia is not None and not alvo:
        avisos.append("Guia sem voz detectável")
    a, b = (alvo[0][0], alvo[-1][1]) if alvo else (0, n)
    if len(src) == len(alvo) and len(src) > 1:
        pares = list(zip(src, alvo))
    else:
        if alvo and len(src) != len(alvo):
            avisos.append("Pausas diferentes. Confira ou divida a fala.")
        pares = [((0, len(x)), (a, b))]
    if extra:
        # Só a última parte pode avançar. As pausas internas continuam ancoradas.
        (u, v), (i, j) = pares[-1]
        pares[-1] = ((u, v), (i, j + min(extra, max(0, v-u - (j-i)))))
    out = np.zeros(n + extra, dtype="f")
    usadas, inicios, fins = [], [], []
    for (u, v), (i, j) in pares:
        ref = guia[i:j] if alvo else None
        y, taxa = encaixar(x[u:v], j-i, ref)
        # Distribua uma pequena parte da sobra sem atrasar outras falas.
        # A folga original continua sendo usada para comparar tomadas.
        folga = j - i - len(y)
        atraso = min(round(.06 * SR), round(.35 * folga)) if alvo else 0
        inicio = i + atraso
        out[inicio:inicio+len(y)] = y
        inicios.append(inicio)
        usadas.append(taxa)
        fins.append(inicio+len(y))
        if j-i-len(y) > max(.22*SR, .15*(j-i)):
            avisos.append("Termina cedo. Confira a intenção e as pausas.")
    info = dict(taxa=round(max(usadas), 4), blocos=len(pares), inicio_ms=round(inicios[0]*1000/SR),
                folga_ms=round(folga*1000/SR), fim_ms=round(fins[-1]*1000/SR))
    if extra:
        usado = max(0, fins[-1] - b)
        info["extensao_ms"] = round(usado*1000/SR)
        if usado:
            avisos.append(f'Usou {info["extensao_ms"]} ms de pausa. Confira o fim da fala.')
        out = out[:max(n, fins[-1])]
    return out, info, list(dict.fromkeys(avisos))



def equilibrar(voz, referencia):
    """Compara só os quadros ativos para não compensar o silêncio entre palavras."""
    def nivel(x):
        e = envelope(x)
        ativo = e[e > max(.001, e.max(initial=0)*.08)]
        return rms(ativo) if len(ativo) >= 8 else None

    atual, alvo = nivel(voz), nivel(referencia)
    if not atual or not alvo:
        return voz, None
    ganho = min(float(np.clip(alvo / atual, .25, 1.6)), .97 / np.max(np.abs(voz)))
    return voz * ganho, round(float(20*np.log10(ganho)), 2)
