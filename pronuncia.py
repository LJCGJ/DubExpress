"""Reproduz a revisão de pronúncia da amostra PT-BR a partir do pacote local."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

import montagem
from motor import ff

REVISAO = Path(__file__).with_name("exemplos") / "pronuncia_ptbr.json"


def resumo(arquivo):
    with arquivo.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def extrair(pacote, raiz, recalcular):
    # Só lê os nomes do manifesto local e da cena verificada.
    def copiar(nome, esperado):
        destino = raiz / nome
        destino.parent.mkdir(parents=True, exist_ok=True)
        with z.open(nome) as entrada, destino.open("xb") as saida:
            shutil.copyfileobj(entrada, saida)
        if resumo(destino) != esperado:
            raise ValueError(f"Arquivo diferente do esperado: {nome}")

    manifesto = json.loads(REVISAO.read_text(encoding="utf-8"))
    with zipfile.ZipFile(pacote) as z:
        ignorar = "aprovadas/" if recalcular else "fontes/"
        for nome, esperado in manifesto.items():
            if not nome.startswith(ignorar):
                copiar(nome, esperado)
        cena = json.loads((raiz/"sessao/cena.json").read_text(encoding="utf-8"))
        for fala in cena["falas"]:
            copiar("sessao/" + fala["wav"], fala["sha256"])
    return cena


def revisar(base, cena, tomadas, destino):
    """Substitui somente os WAVs selecionados, preservando a linha do tempo."""
    pendentes = set(tomadas)
    falas = []
    for original in cena["falas"]:
        fala = original.copy()
        antigo = montagem.arquivo(base, fala["wav"])
        if fala["id"] in pendentes:
            novo = tomadas[fala["id"]]
            with montagem.abrir(antigo) as a, montagem.abrir(novo) as b:
                if a.getparams()[:4] != b.getparams()[:4]:
                    raise ValueError(f"{fala['id']}: formato ou duração diferente da tomada original.")
            fala["sha256"] = resumo(novo)
            pendentes.remove(fala["id"])
        falas.append(fala)
    if pendentes:
        raise ValueError(f"Falas ausentes na cena: {sorted(pendentes)}")

    destino.mkdir()
    shutil.copyfile(base/cena["fundo"], destino/cena["fundo"])
    for fala in falas:
        alvo = destino/fala["wav"]
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tomadas.get(fala["id"], base/fala["wav"]), alvo)
    roteiro = destino/"cena.json"
    roteiro.write_text(json.dumps(dict(cena, falas=falas), ensure_ascii=False, indent=2),
                       encoding="utf-8")
    return roteiro


def executar(pacote, saida, recalcular=False):
    saida = saida.resolve()
    if saida.exists():
        raise FileExistsError(f"Escolha uma pasta nova: {saida}")
    saida.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=saida.parent) as tmp:
        raiz = Path(tmp)
        cena = extrair(pacote, raiz, recalcular)
        base = raiz/"sessao"
        if recalcular:
            from edicao_ptbr import editar
            tomadas = editar(raiz/"fontes", cena, base)
        else:
            tomadas = {f["id"]: raiz/"aprovadas"/Path(f["wav"]).name
                       for f in cena["falas"] if (raiz/"aprovadas"/Path(f["wav"]).name).is_file()}
        if set(tomadas) != {"F08", "F10", "F15", "F16", "F17"}:
            raise ValueError("A revisão precisa das cinco tomadas da amostra.")
        montagem.montar(base/"cena.json", raiz/"anterior")
        roteiro = revisar(base, cena, tomadas, raiz/"revisada")
        resultado = raiz/"resultado"
        montagem.montar(roteiro, resultado)
        ff("-i", base/"original.mp4", "-i", resultado/"mix.wav", "-i", raiz/"anterior/mix.wav",
           "-map", "0:v:0", "-map", "1:a:0", "-map", "0:a:0", "-map", "2:a:0",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "224k", "-c:a:1", "copy",
           "-metadata:s:a:0", "language=por", "-metadata:s:a:1", "language=eng",
           "-metadata:s:a:2", "language=por",
           "-metadata:s:a:0", "handler_name=Português BR • Pronúncia revisada",
           "-metadata:s:a:1", "handler_name=Inglês • Original",
           "-metadata:s:a:2", "handler_name=Português BR • V4 anterior",
           "-disposition:a:0", "default", "-disposition:a:1", "0", "-disposition:a:2", "0",
           "-metadata", "comment=Dublagem com auxílio de IA e edição manual de pronúncia",
           "-movflags", "+faststart", resultado/"previa.mp4")
        (raiz/"revisada").rename(resultado/"sessao")
        (base/"original.mp4").rename(resultado/"sessao/original.mp4")
        resultado.rename(saida)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pacote", type=Path, help="DubExpress-Pronuncia-PTBR.zip")
    parser.add_argument("saida", type=Path, help="Pasta nova")
    parser.add_argument("--recalcular", action="store_true", help="Refazer os cortes nas fontes brutas")
    args = parser.parse_args()
    try:
        executar(args.pacote, args.saida, args.recalcular)
    except (OSError, ValueError, RuntimeError, KeyError, EOFError, ImportError, zipfile.BadZipFile) as erro:
        parser.error(str(erro))
    print(f"5 falas revisadas. Veja {args.saida/'previa.mp4'}")
