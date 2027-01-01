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
    # Uma fricativa final fraca pode cair abaixo do limiar do corpo da fala.
    # Estenda apenas se há sinal contíguo. Nunca busque outra palavra após a pausa.
    fim = b[-1][1]
    cauda = envelope(x[fim:fim+10*STEP])
    if len(cauda) >= 2:
        limiar = max(.001, .009*float(np.max(envelope(x))))
        quieto = cauda <= limiar
        pausas = np.flatnonzero(quieto[:-1] & quieto[1:])
        ativo = int(pausas[0]) if len(pausas) else len(cauda)
        if ativo >= 2:
            fim += ativo*STEP
    return x[b[0][0]:fim]


def compactar(x, maximo=.22):
    """Encurta as pausas internas maiores que `maximo` segundos. Devolve (áudio, segundos tirados).

    O sintetizador às vezes para meio segundo entre duas frases curtas. A pausa
    continua lá, com a interpretação, só que do tamanho de uma respiração.
    """
    b = blocos(x, pausa=10)
    if len(b) < 2:
        return x, 0.
    teto, partes, tirado = round(maximo * SR), [x[:b[0][1]]], 0
    for (_, fim), (ini, fim_seguinte) in zip(b, b[1:]):
        pausa = ini - fim
        if pausa > teto:
            corte = pausa - teto
            # Tira do meio do silêncio, com uma emenda curta para não estalar.
            meio = fim + pausa // 2
            antes, depois = x[fim:meio - corte // 2], x[meio + (corte - corte // 2):ini]
            n = min(240, len(antes), len(depois))
            if n:
                rampa = np.linspace(0, 1, n, dtype="f")
                antes = np.r_[antes[:-n], antes[-n:] * (1 - rampa) + depois[:n] * rampa]
                depois = depois[n:]
            partes += [antes, depois]
            tirado += corte + n
        else:
            partes.append(x[fim:ini])
        partes.append(x[ini:fim_seguinte])
    partes.append(x[b[-1][1]:])
    return np.concatenate(partes).astype("f"), tirado / SR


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


def encaixar(x, n, guia=None, limite=LIMITE):
    """Retorna uma tomada inteira ou recusa. Nunca corta o fim para fazê-la caber."""
    if n <= 0 or len(x) > n*limite:
        raise ValueError(f"Excede {limite:.2f}×. Encurte o texto ou grave outra tomada.".replace(".", ",", 1))
    taxa = 1.
    y = x.copy()
    if len(x) > n:
        # O atempo não garante uma quantidade exata de amostras.
        # Cada tentativa recomeça do áudio intacto.
        for reserva in (0.008, .025):
            taxa = min(limite, len(x)/n + reserva)
            y = tempo(x, taxa)
            if len(y) <= n:
                break
        if len(y) > n:
            raise ValueError("Resultado do atempo longo demais. Regrave ou adapte a fala.")
        if len(y) < len(x)/limite - 1 or not blocos(y):
            raise ValueError("Duração efetiva fora da tolerância. Tente outra tomada.")
    y = dinamica(y, guia)
    m = min(72, len(y)//2)
    if m:
        r = np.linspace(0, 1, m)
        y[:m] *= r
        y[-m:] *= r[::-1]
    return y, taxa


def posicionar(x, n, guia=None, limite=LIMITE, ate_o_fim=False):
    """`ate_o_fim` deixa a fala usar as pausas e o silêncio final da guia."""
    src = blocos(x, pausa=24)
    alvo = blocos(guia, pausa=24) if guia is not None else []
    avisos = []
    if guia is not None and not alvo:
        avisos.append("Guia sem voz detectável")
    a, b = (alvo[0][0], alvo[-1][1]) if alvo else (0, n)
    if len(src) == len(alvo) and len(src) > 1:
        pares = list(zip(src, alvo))
        if ate_o_fim:
            # Cada bloco pode avançar até 220 ms, deixando pelo menos 80 ms
            # antes do próximo. Nenhum início de referência é empurrado.
            flexiveis = []
            for k, ((u, v), (i, j)) in enumerate(pares):
                teto = alvo[k+1][0] - round(.08*SR) if k+1 < len(alvo) else n
                novo = max(j, min(teto, j + round(.22*SR), i + v - u))
                flexiveis.append(((u, v), (i, novo)))
            if all(v-u <= limite*(j-i) for (u, v), (i, j) in flexiveis):
                if flexiveis != pares:
                    avisos.append("Usa parte do silêncio entre blocos ou ao final da fala.")
                pares = flexiveis
            else:
                pares = [((0, len(x)), (a, n))]
                avisos.append("Encaixe da frase inteira. Confira as pausas internas.")
    elif ate_o_fim and alvo and n > b:
        avisos.append("Usa o silêncio depois da fala original.")
        pares = [((0, len(x)), (a, n))]
    else:
        if alvo and len(src) != len(alvo):
            avisos.append("Pausas diferentes. Confira ou divida a fala.")
        pares = [((0, len(x)), (a, b))]
    out = np.zeros(n, dtype="f")
    usadas, inicios, fins, folgas = [], [], [], []
    for (u, v), (i, j) in pares:
        ref = guia[i:j] if alvo else None
        y, taxa = encaixar(x[u:v], j-i, ref, limite)
        # Distribua uma pequena parte da sobra sem atrasar outras falas.
        # A folga original continua sendo usada para comparar tomadas.
        folga = j - i - len(y)
        folgas.append(folga)
        atraso = min(round(.06 * SR), round(.35 * folga)) if alvo else 0
        inicio = i + atraso
        out[inicio:inicio+len(y)] = y
        inicios.append(inicio)
        usadas.append(taxa)
        fins.append(inicio+len(y))
        if j-i-len(y) > max(.22*SR, .15*(j-i)):
            avisos.append("Termina cedo. Confira a intenção e as pausas.")
    info = dict(taxa=round(max(usadas), 4), blocos=len(pares), inicio_ms=round(inicios[0]*1000/SR),
                folga_ms=round(sum(folgas)*1000/SR), fim_ms=round(fins[-1]*1000/SR))
    return out, info, list(dict.fromkeys(avisos))

