"""Entrega da prévia com áudio isolado, legendas e fundo estéreo opcional."""
from pathlib import Path
from tempfile import TemporaryDirectory
import re

from motor import ff


def tempo_srt(segundos):
    h, resto = divmod(round(segundos * 1000), 3600000)
    m, resto = divmod(resto, 60000)
    s, ms = divmod(resto, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def legendar(pasta, relatorio):
    blocos = []
    for r in relatorio:
        if not r["audio"] or not r["texto"]:
            continue
        texto = re.sub(r"\s+", " ", r["texto"]).replace("<", "‹").replace(">", "›")
        intervalo = f'{tempo_srt(r["inicio"])} --> {tempo_srt(r.get("fim_montagem", r["fim"]))}'
        blocos.append(f"{len(blocos)+1}\n{intervalo}\n{texto}\n\n")
    if blocos:
        arquivo = pasta/"previa.srt"
        arquivo.write_text("".join(blocos), encoding="utf-8")
        return arquivo


def fundo_selecionado(a, meta, fonte):
    if not (a.fundo or a.fundo_projeto):
        return None
    if not a.video or a.roteiro:
        raise ValueError("A mixagem de fundo exige --video e uma montagem de áudio.")
    if a.fundo_projeto:
        if not fonte.is_dir() or not meta.get("separated") or not meta.get("background_path"):
            raise ValueError("Projeto sem fundo separado. Forneça --fundo com um WAV sem diálogos.")
        fundo = (fonte / meta["background_path"]).resolve()
        if not fundo.is_relative_to(fonte):
            raise ValueError("O fundo automático precisa estar dentro do projeto.")
    else:
        fundo = a.fundo.resolve()
    if fundo.suffix.lower() != ".wav" or not fundo.is_file():
        raise ValueError("Confira o arquivo WAV de fundo.")
    return fundo


def video(pasta, entrada, fundo, ganho, legenda, limite):
    aviso = "Dublagem gerada por inteligência artificial"
    fontes = ["-i", entrada.resolve(), "-i", pasta/"previa.wav"]
    voz = ["-map", "1:a:0", "-filter:a:0", "apad"]
    if fundo:
        # O limitador compensa sua latência. O fundo preserva os canais esquerdo e direito.
        fontes += ["-i", fundo, "-filter_complex",
                   f"[2:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={ganho}[bg];"
                   "[1:a]aresample=48000,pan=stereo|c0=c0|c1=c0[pt];"
                   "[bg][pt]amix=inputs=2:normalize=0:duration=longest,"
                   "alimiter=limit=0.94:level=0:latency=1,apad[mix]"]
        voz = ["-map", "[mix]"]
    # Remux separado para impedir que uma legenda curta encerre o vídeo no -shortest.
    with TemporaryDirectory(dir=pasta) as tmp:
        base = Path(tmp)/"base.mp4" if legenda else pasta/"comparar.mp4"
        ff(*fontes, "-map", "0:v:0", *voz, "-map", "0:a:0?",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-filter:a:1", "apad",
           "-shortest", "-disposition:a:0", "default", "-disposition:a:1", "0",
           "-metadata", f"comment={aviso}", "-metadata", f"description={aviso}",
           "-metadata:s:a:0", "language=por", "-metadata:s:a:0", "handler_name=DubExpress PT-BR (IA)",
           "-metadata:s:a:1", "handler_name=Áudio de comparação",
           *(["-t", f"{limite:.6f}"] if limite else []), base)
        if legenda:
            ff("-i", base, "-i", legenda, "-map", "0", "-map", "1:s:0", "-c", "copy",
               "-c:s", "mov_text", "-metadata:s:s:0", "language=por", "-disposition:s:0", "0",
               "-movflags", "+faststart", pasta/"comparar.mp4")
