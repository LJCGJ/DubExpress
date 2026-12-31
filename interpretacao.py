"""Seleção local de interpretações. O sinal de entrada é mono a 24 kHz."""
import re

import numpy as np

from motor import SR, blocos, rms

try:
    import parselmouth as pm
except ImportError:
    pm = None


def frequencias(x):
    if pm is None or x is None or len(x) < .09 * SR:
        return np.empty(0)
    f = pm.Sound(np.asarray(x, dtype=float), SR).to_pitch(.01, 70, 600).selected_array["frequency"]
    return f[f > 0]


def contorno(x):
    """Medianas em cinco partes da voz sonora, relativas ao registro de cada locutor."""
    f = frequencias(x)
    if len(f) < 30:
        return None
    st = 12 * np.log2(f / np.median(f))
    validos = st[np.abs(st) <= 7]
    if len(validos) < max(30, .75 * len(f)):
        return None
    # Limita os extremos sem deslocar as sílabas de uma pergunta ascendente.
    return np.array([np.median(p) for p in np.array_split(np.clip(st, -7, 7), 5)])


def _confirma_final(ouvir, ingles, antes, final):
    """Se há vocalização forte no início, exija o enunciado inteiro no fim e nada antes."""
    def termos(s):
        return re.findall(r"[a-z0-9]+", s.lower())
    alvo = termos(ingles)
    if not ouvir or len(alvo) < 3:
        return False
    # A transcrição às vezes repete o começo depois de uma pausa ou de um efeito.
    for n in (2, 3):
        if len(alvo) >= n+3 and alvo[:n] == alvo[n:2*n]:
            alvo = alvo[n:]
            break
    return termos(ouvir(final)) == alvo and not termos(ouvir(antes))


def refinar_entradas(linhas, original, ouvir=None):
    """Restringe janelas com ruídos breves, uma pausa longa e uma fala dominante no fim."""
    if original is None or pm is None:
        return
    fim = 0
    for k, linha in enumerate(linhas):
        inicio, antes = linha["start"], fim
        fim = max(fim, linha["end"])
        if (linha.get("direcao") or linha.get("reviewed") or linha.get("overlapped")
                or not linha.get("guia_de_voz", True) or linha.get("kind") == "singing"
                or "inicio_do_ator" in linha or "guia_inicio" in linha or "entrada_automatica" in linha
                or linha.get("segmentos_origem") or inicio < antes
                or (k+1 < len(linhas) and fim > linhas[k+1]["start"])):
            continue
        frase = (linha.get("source_text") or linha.get("target_text") or "").strip()
        palavras = len(frase.split())
        if (not 2 <= palavras <= 6 or not 2.2 <= fim-inicio <= 6
                or any(c in frase[:-1] for c in ",.!?…") or round(fim*SR) > len(original)):
            continue
        x = original[round(inicio*SR):round(fim*SR)]
        grupos = blocos(x, pausa=32)
        if len(grupos) < 2:
            continue
        a, b = grupos[-1]
        if (a-grupos[-2][1] < .7*SR or a < 1.1*SR or b-a < max(.55, .12*palavras)*SR
                or len(x)-b > .45*SR):
            continue
        voz = x[a:b]
        if len(frequencias(voz)) < 35:
            continue
        ambiguo = (sum(j-i for i, j in grupos[:-1]) > .48*SR
                   or any(j-i > .24*SR or rms(x[i:j]) > .7*rms(voz) for i, j in grupos[:-1])
                   or sum(len(frequencias(x[i:j])) for i, j in grupos[:-1]) > 18)
        corte = a - round(.14 * SR)
        if ambiguo and not _confirma_final(ouvir, linha.get("source_text") or "", x[:corte], x[corte:]):
            continue
        # Reserva para a consoante inicial. O motor ainda alinha a tomada dentro desta janela.
        linha["start"] = round(inicio + a/SR - .14, 4)
        linha["entrada_automatica"] = dict(anterior=inicio, nova=linha["start"],
                                           sinal_principal=round(inicio+a/SR, 4),
                                           confirmada_por_texto=ambiguo)


class Audicao:
    """Compara a curva da fala e a voz habitual do personagem independentemente."""
    def __init__(self, guia, identidade=None, ancora=None):
        self.curva = contorno(guia)
        self.identidade = identidade
        self.ancora = ancora
        self.medidas = {}

    def medir(self, nome, x):
        if nome not in self.medidas:
            d = self.medidas[nome] = {}
            if self.curva is not None:
                curva = contorno(x)
                if curva is not None:
                    d["erro_contorno_st"] = round(float(np.mean(np.abs(curva-self.curva))), 3)
            if self.ancora is not None and self.identidade is not None:
                v = self.identidade(x)
                if v is not None:
                    d["similaridade_voz"] = round(float(np.clip(v @ self.ancora, -1, 1)), 4)
        return self.medidas[nome]

    def custos(self, nomes):
        """Bônus relativos em ms equivalentes. Nunca furam os limites de encaixe e pronúncia."""
        custos = dict.fromkeys(nomes, 0.)
        if len(custos) < 2:
            return custos
        for campo, peso, teto in (("erro_contorno_st", 60, 180), ("similaridade_voz", -800, 240)):
            # Só compare o que foi medido em todas as candidatas do grupo.
            if all(campo in self.medidas[n] for n in custos):
                valores = {n: self.medidas[n][campo]*peso for n in custos}
                melhor = min(valores.values())
                for n in custos:
                    custos[n] += min(teto, valores[n]-melhor)
        return custos
