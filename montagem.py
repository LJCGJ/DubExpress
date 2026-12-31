"""Mistura tomadas finais no tempo escolhido. Não chama um sintetizador."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import wave

import numpy as np

from motor import ff


def arquivo(pasta, nome):
    if not isinstance(nome, str) or not nome:
        raise ValueError("Indique o caminho de cada WAV.")
    p = (pasta / nome).resolve()
    if not p.is_relative_to(pasta) or not p.is_file() or p.suffix.lower() != ".wav":
        raise ValueError(f"WAV ausente ou fora da pasta da montagem: {nome}")
    return p


def abrir(p):
    w = wave.open(str(p), "rb")
    if w.getsampwidth() != 2 or w.getnchannels() not in (1, 2) or not w.getnframes():
        w.close()
        raise ValueError(f"Use WAV PCM 16 bits, mono ou estéreo, com áudio em {p.name}.")
    return w


def preparar(pasta, falas, sr, total):
    if not isinstance(falas, list) or not falas:
        raise ValueError("Indique as falas da montagem.")
    ids = set()
    planos = []
    for fala in falas:
        if not isinstance(fala, dict):
            raise ValueError("Cada fala precisa ser um objeto.")
        chave = fala["id"]
        if not isinstance(chave, str) or not chave.strip() or chave in ids:
            raise ValueError(f"ID vazio ou duplicado: {chave}")
        ids.add(chave)
        if not isinstance(fala["personagem"], str) or not fala["personagem"].strip():
            raise ValueError(f"{chave}: informe o personagem.")
        inicio = fala["inicio"]
        if type(inicio) not in (int, float) or not 0 <= inicio < total/sr:
            raise ValueError(f"{chave}: início fora da trilha.")
        a = round(inicio * sr)
        p = arquivo(pasta, fala["wav"])
        with abrir(p) as w:
            if w.getframerate() != sr:
                raise ValueError(f"{chave}: use a frequência do fundo ({sr} Hz).")
            b = a + w.getnframes()
            if b > total:
                raise ValueError(f"{chave}: a tomada ultrapassa o fundo. Confira o início.")
        if "sha256" in fala:
            with p.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != fala["sha256"]:
                    raise ValueError(f"{chave}: a gravação aprovada foi alterada.")
        planos.append((a, b, chave, p))
    return sorted(planos)


def bloco(w, n):
    x = np.frombuffer(w.readframes(n), dtype="<i2").reshape(-1, w.getnchannels())
    if len(x) != n:
        raise ValueError("WAV incompleto.")
    return x


def misturar(fundo, planos, saida):
    """Soma PCM por blocos. Só mantém abertas as vozes ativas."""
    sr, total = fundo.getframerate(), fundo.getnframes()
    fila = iter(planos)
    proxima = next(fila, None)
    ativas = {}
    with wave.open(str(saida), "wb") as out, ExitStack() as pilha:
        out.setparams((2, 2, sr, 0, "NONE", ""))
        for i in range(0, total, sr):
            j = min(total, i+sr)
            soma = np.zeros((j-i, 2), dtype=np.int32)
            soma += bloco(fundo, j-i)
            while proxima and proxima[0] < j:
                a, b, chave, p = proxima
                ativas[chave] = (a, b, pilha.enter_context(abrir(p)), False)
                proxima = next(fila, None)
            for chave, (a, b, w, audivel) in list(ativas.items()):
                u, v = max(a, i), min(b, j)
                x = bloco(w, v-u)
                soma[u-i:v-i] += x
                audivel = audivel or bool(x.any())
                if b <= j:
                    if not audivel:
                        raise ValueError(f"{chave}: tomada em silêncio.")
                    w.close()
                    del ativas[chave]
                else:
                    ativas[chave] = (a, b, w, audivel)
            if soma.min() < -32768 or soma.max() > 32767:
                raise ValueError(f"Pico excessivo perto de {i/sr:.0f} s. Reduza o volume das pistas.")
            out.writeframesraw(soma.astype("<i2").tobytes())


def auditar(planos, sr):
    """Atividade por janelas de 10 ms em cada WAV. Descarta caudas de baixo nível."""
    intervalos = []
    passo = max(1, round(sr / 100))
    for inicio, _, chave, caminho in planos:
        with abrir(caminho) as w:
            valores = []
            while w.tell() < w.getnframes():
                x = bloco(w, min(passo * 500, w.getnframes() - w.tell())).astype(float)
                if len(x) % passo:
                    x = np.pad(x, ((0, passo - len(x) % passo), (0, 0)))
                valores.extend(np.mean(x.reshape(-1, passo*x.shape[1]) ** 2, axis=1))
            potencia = np.array(valores)
            ativos = np.flatnonzero(potencia > potencia.max() * 10 ** (-28 / 10))
            for grupo in np.split(ativos, np.flatnonzero(np.diff(ativos) > 1) + 1):
                if len(grupo):
                    intervalos.append((inicio + int(grupo[0])*passo,
                                       inicio + min(w.getnframes(), (int(grupo[-1])+1)*passo), chave))
    conflitos = {}
    abertos = []
    for a, b, chave in sorted(intervalos):
        abertos = [(fim, outro) for fim, outro in abertos if fim > a]
        for fim, outro in abertos:
            par = tuple(sorted((outro, chave)))
            conflitos[par] = conflitos.get(par, 0) + min(b, fim) - a
        abertos.append((b, chave))
    return dict(tomadas=len(planos), janela_ms=1000*passo/sr, limiar_relativo_db=-28,
                sobreposicoes=[dict(falas=par, ms=round(n*1000/sr, 1)) for par, n in conflitos.items()])


def montar(roteiro, pasta, video=None, comparar=False, legenda=None, auditoria=False):
    if (comparar or legenda) and not video:
        raise ValueError("Informe --video para comparar faixas ou incluir legendas.")
    roteiro = roteiro.resolve()
    dados = json.loads(roteiro.read_text(encoding="utf-8-sig"))
    if not isinstance(dados, dict):
        raise ValueError("Use um objeto com fundo e falas.")
    with abrir(arquivo(roteiro.parent, dados["fundo"])) as fundo:
        planos = preparar(roteiro.parent, dados["falas"], fundo.getframerate(), fundo.getnframes())
        pasta.mkdir(parents=True, exist_ok=False)
        wav = pasta/"mix.wav"
        try:
            misturar(fundo, planos, wav)
            if auditoria:
                dados = auditar(planos, fundo.getframerate())
                (pasta/"auditoria.json").write_text(json.dumps(dados, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            wav.unlink(missing_ok=True)
            raise
    if video:
        mp4 = pasta/"previa.mp4"
        try:
            entradas = ["-i", video.resolve(), "-i", wav]
            mapa = ["-map", "0:v:0", "-map", "1:a:0"]
            opcoes = ["-c:v", "copy", "-c:a", "aac", "-b:a", "224k",
                      "-metadata:s:a:0", "language=por", "-metadata:s:a:0", "handler_name=Português • DubExpress",
                      "-disposition:a:0", "default", "-disposition:a:1", "0"]
            if comparar:
                # O vídeo de comparação tem a versão anterior na primeira faixa e o original na segunda.
                mapa += ["-map", "0:a:1", "-map", "0:a:0"]
                opcoes += ["-c:a:1", "copy", "-c:a:2", "copy", "-disposition:a:2", "0",
                           "-metadata:s:a:2", "handler_name=Português • Versão anterior"]
            else:
                mapa += ["-map", "0:a:0?"]
            if legenda:
                entradas += ["-i", legenda.resolve()]
                mapa += ["-map", "2:s:0"]
                opcoes += ["-c:s", "mov_text", "-metadata:s:s:0", "language=por", "-disposition:s:0", "0"]
            ff(*entradas, *mapa, *opcoes, "-metadata:s:a:1", "handler_name=Áudio original",
               "-metadata", "comment=Dublagem com auxílio de IA", "-movflags", "+faststart", mp4)
        except Exception:
            mp4.unlink(missing_ok=True)
            raise
    return len(planos)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roteiro", type=Path)
    parser.add_argument("saida", type=Path)
    parser.add_argument("--video", type=Path, help="Vídeo sincronizado, com a mesma duração do fundo")
    parser.add_argument("--comparar", action="store_true", help="Vídeo com dublagem anterior e áudio original, nessa ordem")
    parser.add_argument("--legenda", type=Path, help="SRT UTF-8 da nova montagem")
    parser.add_argument("--auditar", action="store_true", help="Medir sobreposições em auditoria.json")
    args = parser.parse_args()
    try:
        n = montar(args.roteiro, args.saida, args.video, args.comparar, args.legenda, args.auditar)
    except (OSError, ValueError, KeyError, RuntimeError, EOFError, wave.Error) as erro:
        parser.error(str(erro))
    print(f"{n} tomadas montadas em {args.saida}.")
