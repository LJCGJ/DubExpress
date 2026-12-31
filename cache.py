"""Guarda cada tomada sintetizada para não gerar de novo o que não mudou.

Uma rodada só refaz as falas cujo texto, referência, intensidade, semente ou
guia mudaram. O resto volta do disco, idêntico: dá para experimentar uma
correção em poucas falas sem dublar a cena inteira outra vez.
"""
import hashlib
import json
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


def contexto_voz(ref, guia):
    """Uma tomada escolhida só vale para a gravação e a interpretação de origem."""
    if not ref and guia is None:
        return None
    chave = hashlib.sha256((_resumo_do_arquivo(ref) if ref else "incluida").encode())
    if guia is not None:
        chave.update(np.asarray(guia, dtype="<f4").tobytes())
    return chave.hexdigest()


class Melhores:
    """A melhor tomada já escolhida para cada fala, de uma rodada para a outra.

    A síntese varia: a rodada nova pode sair pior numa fala que antes estava boa.
    A tomada guardada volta como candidata e concorre com as novas pelas mesmas
    regras. Vale para o mesmo personagem dizendo o mesmo texto.
    """

    def __init__(self, pasta):
        self.pasta = Path(pasta)
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.indice = self.pasta / "indice.json"
        self.dados = json.loads(self.indice.read_text(encoding="utf-8")) if self.indice.is_file() else {}

    @staticmethod
    def chave(personagem, texto, contexto=None):
        base = f"{personagem}\x1f{texto.strip()}"
        if contexto:
            base += "\x1f" + contexto
        return hashlib.sha256(base.encode("utf-8")).hexdigest()[:32]

    def obter(self, personagem, texto, contexto=None):
        c = self.chave(personagem, texto, contexto)
        arquivo = self.pasta / f"{c}.wav"
        if c in self.dados and arquivo.is_file():
            return ler(arquivo), self.dados[c]
        return None

    def guardar(self, personagem, texto, arquivo, **meta):
        """Guarda se for a primeira ou se não for pior que a guardada. Devolve se guardou."""
        c = self.chave(personagem, texto, meta.get("contexto"))
        antiga = self.dados.get(c)
        # Empate fica com a guardada: só entra o que for melhor, para a fala não ficar mudando.
        if antiga and (antiga.get("palavras") or 0) >= (meta.get("palavras") or 0) and (self.pasta / f"{c}.wav").is_file():
            return False
        shutil.copyfile(arquivo, self.pasta / f"{c}.wav")
        self.dados[c] = dict(meta, personagem=personagem, texto=texto.strip())
        self.indice.write_text(json.dumps(self.dados, ensure_ascii=False, indent=1), encoding="utf-8")
        return True

    def ritmos(self, contar, minimo=3):
        """Sílabas por segundo de cada personagem nas tomadas guardadas: a velocidade real da voz sintetizada."""
        from motor import SR, recorte
        medidas = {}
        for c, meta in self.dados.items():
            arquivo = self.pasta / f"{c}.wav"
            if arquivo.is_file() and len(meta["texto"].split()) >= 3:
                duracao = len(recorte(ler(arquivo))) / SR
                if duracao > .4:
                    medidas.setdefault(meta["personagem"], []).append(contar(meta["texto"]) / duracao)
        return {p: float(np.median(v)) for p, v in medidas.items() if len(v) >= minimo}

    def importar_rodada(self, pasta):
        """Aproveita as tomadas escolhidas numa rodada já feita. Devolve quantas entraram."""
        pasta, entrou = Path(pasta), 0
        for r in json.loads((pasta / "relatorio.json").read_text(encoding="utf-8")):
            arquivo = pasta / "trechos" / f"{r.get('tomada')}.wav"
            if r.get("audio") and arquivo.is_file() and "passa_da_janela_s" not in r:
                entrou += self.guardar(r["personagem"], r["texto"], arquivo, palavras=r.get("palavras"),
                                       referencia=r.get("referencia"), guiada=bool(r.get("entonacao_guiada")),
                                       contexto=r.get("contexto_voz"), origem=pasta.name)
        return entrou
