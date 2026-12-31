"""Alinha as falas do roteiro às palavras ouvidas no áudio original.

O horário de cada fala vem da segmentação do Dub, que erra de dois jeitos: a fala entra
tarde (a ordem do policial 1,5 s depois de dita) e duas intervenções do mesmo personagem
ficam numa legenda só, mesmo quando outro personagem fala no meio ("Why?" ... "I said
that's enough." ... "Crazy?"). Com o tempo de cada palavra do original, as duas coisas se
corrigem: a fala volta para onde foi dita, e a legenda interrompida vira duas falas, com a
interrupção entre elas.

Nada aqui depende de personagem, frase ou vídeo: só de texto e tempo.
"""
import difflib
import math
import re

import numpy as np

# Quanto antes e depois do horário do Dub a fala é procurada, em segundos.
MARGEM = 2.5
# Fração das palavras de uma frase que precisa ser achada para o horário valer.
ACERTO = .6
# Só mexe no horário quando a diferença passa disto (segundos).
MINIMO = .15


def fichas(texto):
    return re.findall(r"[a-z0-9']+", (texto or "").lower().replace("’", "'"))


def frases(texto):
    """Divide em frases, mantendo a pontuação de cada uma."""
    return [t.strip() for t in re.findall(r"[^.!?…]+[.!?…]*", texto or "") if fichas(t) or t.strip()]


def igual(a, b):
    return a == b or (min(len(a), len(b)) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= .8)


def _casar(unidade, janela):
    """Maior sequência comum, em ordem. Devolve os índices da janela que casaram."""
    n, m = len(unidade), len(janela)
    tabela = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            tabela[i][j] = tabela[i + 1][j + 1] + 1 if igual(unidade[i], janela[j]) else max(tabela[i + 1][j], tabela[i][j + 1])
    achados, i, j = [], 0, 0
    while i < n and j < m:
        if igual(unidade[i], janela[j]) and tabela[i][j] == tabela[i + 1][j + 1] + 1:
            achados.append(j)
            i, j = i + 1, j + 1
        elif tabela[i + 1][j] >= tabela[i][j + 1]:
            i += 1
        else:
            j += 1
    return achados


def localizar(falas, palavras):
    """Acha, para cada frase de cada fala, as palavras do original que a dizem.

    `palavras`: [(início, fim, palavra)] do áudio original, em ordem. Devolve
    ({segment_id: [(i, j) ou None por frase]}, dono de cada palavra), com i e j índices
    em `palavras`. As frases longas escolhem primeiro; a frase de uma palavra só ("Crazy?")
    fica com a ocorrência livre mais perto, e depois da frase anterior da mesma fala.
    """
    ditas = [fichas(p)[0] if fichas(p) else "" for _, _, p in palavras]
    dono = [None] * len(palavras)
    unidades = []
    for f in falas:
        partes = frases(f.get("source_text"))
        for n, parte in enumerate(partes):
            if fichas(parte):
                unidades.append((f, n, len(partes), fichas(parte)))
    achadas = {f["segment_id"]: [None] * len(frases(f.get("source_text"))) for f in falas}
    for f, n, total, unidade in sorted(unidades, key=lambda u: (-len(u[3]), u[0]["start"], u[1])):
        lugares = achadas[f["segment_id"]]
        depois = max((lugares[k][1] for k in range(n) if lugares[k]), default=-1)
        antes = min((lugares[k][0] for k in range(n + 1, total) if lugares[k]), default=len(palavras))
        esperado = f["start"] + (f["end"] - f["start"]) * n / total
        melhor = None
        for inicio in range(depois + 1, antes):
            if dono[inicio] is not None or not f["start"] - MARGEM <= palavras[inicio][0] <= f["end"] + MARGEM:
                continue
            indices = [k for k in range(inicio, min(antes, inicio + len(unidade) + 3)) if dono[k] is None]
            casados = _casar(unidade, [ditas[k] for k in indices])
            if not casados or casados[0] != 0:
                continue
            if len(casados) < max(1, math.ceil(ACERTO * len(unidade))):
                continue
            nota = (len(casados) / len(unidade), -abs(palavras[inicio][0] - esperado))
            if melhor is None or nota > melhor[0]:
                melhor = (nota, [indices[k] for k in casados])
        if melhor:
            for k in melhor[1]:
                dono[k] = f["segment_id"]
            lugares[n] = (melhor[1][0], melhor[1][-1])
    return achadas, dono


def alinhar(falas, palavras):
    """Corrige o horário das falas e divide a legenda interrompida por outro personagem.

    Altera `falas` no lugar e a devolve em ordem de tempo, com o que foi feito:
    (falas, [dict(id, antes, depois)], [dict(pai, partes, no_meio)]).
    Não mexe em fala revisada à mão, cantada ou com direção manual.
    """
    achadas, dono = localizar(falas, palavras)
    por_id = {f["segment_id"]: f for f in falas}
    movidas, divididas, saida = [], [], []

    def fixa(f):
        return f.get("reviewed") or f.get("direcao") or f.get("kind") == "singing"

    def horario(f, lugares):
        """Novo início e fim pelas palavras, se a primeira e a última frase foram achadas."""
        if not lugares or not lugares[0] or not lugares[-1]:
            return
        inicio = max(0., palavras[lugares[0][0]][0] - .05)
        fim = max(inicio + .25, palavras[lugares[-1][1]][1] + .08)
        if abs(inicio - f["start"]) > MINIMO or abs(fim - f["end"]) > 2 * MINIMO:
            movidas.append(dict(id=f["segment_id"], antes=(f["start"], f["end"]), depois=(round(inicio, 3), round(fim, 3))))
            f.update(inicio_do_dub=f["start"], fim_do_dub=f["end"], start=round(inicio, 3), end=round(fim, 3),
                     entrada_automatica=dict(anterior=f["start"], nova=round(inicio, 3),
                                             sinal_principal=round(inicio + .05, 3), confirmada_por_texto=True,
                                             por="palavras do original"))

    for f in falas:
        lugares = achadas[f["segment_id"]]
        if fixa(f):
            saida.append(f)
            continue
        corte = None
        for n in range(len(lugares) - 1):
            if not lugares[n] or not lugares[n + 1]:
                continue
            # Quem falou entre uma frase e a outra? Só conta outro personagem, com duas palavras ou mais.
            no_meio = [dono[k] for k in range(lugares[n][1] + 1, lugares[n + 1][0])
                       if dono[k] and dono[k] != f["segment_id"]
                       and por_id[dono[k]].get("character_id") != f.get("character_id")]
            if len(no_meio) >= 2:
                corte = (n + 1, sorted(set(no_meio)))
                break
        if not corte:
            horario(f, lugares)
            saida.append(f)
            continue
        n, no_meio = corte
        ingles, portugues = frases(f.get("source_text")), frases(f.get("target_text"))
        alvo = [" ".join(portugues[:n]), " ".join(portugues[n:])] if len(portugues) == len(ingles) else [f.get("target_text") or "", ""]
        filhos = []
        for letra, parte, texto, onde in (("a", ingles[:n], alvo[0], lugares[:n]), ("b", ingles[n:], alvo[1], lugares[n:])):
            filho = dict(f, segment_id=f["segment_id"] + letra, pai=f["segment_id"], source_text=" ".join(parte),
                         target_text=texto, nao_juntar=True)
            filho.pop("alternativas", None)
            inicio, fim = palavras[onde[0][0]][0] - .05, palavras[next(o for o in reversed(onde) if o)[1]][1] + .08
            filho.update(inicio_do_dub=f["start"], fim_do_dub=f["end"], start=round(max(0., inicio), 3),
                         end=round(max(inicio + .25, fim), 3),
                         entrada_automatica=dict(anterior=f["start"], nova=round(max(0., inicio), 3),
                                                 sinal_principal=round(inicio + .05, 3), confirmada_por_texto=True,
                                                 por="palavras do original"))
            filhos.append(filho)
        divididas.append(dict(pai=f["segment_id"], partes=[(x["segment_id"], x["source_text"], x["start"], x["end"]) for x in filhos],
                              no_meio=no_meio))
        saida += filhos
    saida.sort(key=lambda f: (f["start"], f["end"]))
    # Fala que não foi movida e ficou por cima de uma que foi: o fim dela recua.
    mexidas = {m["id"] for m in movidas} | {p[0] for d in divididas for p in d["partes"]}
    for antes, depois in zip(saida, saida[1:]):
        if antes["end"] > depois["start"] and not antes.get("overlapped") and not depois.get("overlapped") \
                and (antes["segment_id"] in mexidas or depois["segment_id"] in mexidas) and not fixa(antes):
            antes.setdefault("fim_do_dub", antes["end"])
            antes["end"] = round(max(antes["start"] + .25, depois["start"]), 3)
    falas[:] = saida
    return falas, movidas, divididas


def ajustar_ao_som(falas, ids, audio, sr, folga=.35):
    """Encosta o começo e o fim das falas `ids` no som de verdade.

    O tempo de palavra do reconhecedor costuma engolir o silêncio antes da primeira palavra
    e depois da última. Aqui o começo anda para a frente até o primeiro som e o fim recua
    até o último, no máximo `folga` segundos cada um, medindo a energia do áudio original
    em passos de 10 ms. Sem som claro no trecho, nada muda.
    """
    passo = max(1, round(.01 * sr))
    for f in falas:
        if f["segment_id"] not in ids:
            continue
        a, b = round(f["start"] * sr), min(len(audio), round(f["end"] * sr))
        if b - a < 6 * passo:
            continue
        x = np.asarray(audio[a:b], "float64")
        quadros = x[:len(x) // passo * passo].reshape(-1, passo)
        energia = np.sqrt((quadros ** 2).mean(axis=1))
        if energia.max() < 1e-4:
            continue
        sonoros = np.flatnonzero(energia >= .12 * energia.max())
        inicio = f["start"] + min(folga, max(0., sonoros[0] * passo / sr - .03))
        fim = f["end"] - min(folga, max(0., (len(energia) - 1 - sonoros[-1]) * passo / sr - .06))
        if fim - inicio >= .2:
            f["start"], f["end"] = round(float(inicio), 3), round(float(fim), 3)
            if isinstance(f.get("entrada_automatica"), dict):
                f["entrada_automatica"].update(nova=f["start"], sinal_principal=round(f["start"] + .03, 3))
