"""DubExpress completo. Do projeto do Dub ao MP4 final, com voz interpretada.

Junta as peças que já existem, sem refazer nenhuma:

1. o **Dub** (CLI) já transcreveu, traduziu, separou a voz do fundo e disse quem
   fala. A pasta do projeto dele é a entrada daqui;
2. o projeto vira um **roteiro** que dá para revisar antes de gastar tempo com voz;
3. a referência vem da voz original isolada ou da síntese do Dub com --vozes-do-dub;
4. o Chatterbox ONNX interpreta cada fala com as referências do personagem;
5. a voz é **mixada com o fundo** que o Dub separou e sai um MP4 com a dublagem,
   o áudio original em outra faixa e a legenda em português.

Nada é escrito na pasta do projeto do Dub.
"""
import argparse
import gc
import conferir
import intencao
import hashlib
import json
import re
import sys
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from dub import ESTILOS, executar, json_gravar, json_ler
from encurtar import corrigir
from triagem import triagem
from motor import LIMITE, SR, blocos, envelope, ff, intensidade, ler, rms, salvar

REVISAO = "452d3f434aa592098f1eedac9099f33642ab2da5"
ORIGEM = f"https://huggingface.co/onnx-community/chatterbox-multilingual-ONNX/resolve/{REVISAO}/"
# SHA-256 de cada arquivo nessa revisão. Baixar errado é comum (o site devolve um
# texto de erro quando limita o acesso), por isso todo arquivo é conferido.
MODELO = {
    "tokenizer.json": "29d48c4a178f6af3ad5130097c34744639e9294847b38a7b912c8c68027cb819",
    "onnx/speech_encoder.onnx": "8f1c8a0f89b77bf9cd5dd8f2e034eb2c79dc00fe70d41196b28c257643b00ccb",
    "onnx/speech_encoder.onnx_data": "92f8f290fc9720e169bc2412c507209e20b03f6564bc3243739e25c56f7dfb8f",
    "onnx/embed_tokens.onnx": "f785819ca4f6271262d5bb8971d62796c3a909e3b031982c113dbe83a4c3b854",
    "onnx/embed_tokens.onnx_data": "2a15f7dd73b2ee47f6edf87740324011594b5a528ed6471ae55e327ed6cad68c",
    "onnx/language_model_q4.onnx": "7f8cdca83b2493536cbf3acf421199808a3d68736f55f4eabd20ef8a99da4313",
    "onnx/language_model_q4.onnx_data": "e79ab8784122a501718868b9631ff46e151c552d9b24e50f25d721f375e3526c",
    "onnx/conditional_decoder.onnx": "1656d0d31332bae1854839959a3139300ebb67c178651dfa3f8c5fbfa5351351",
    "onnx/conditional_decoder.onnx_data": "51d58345a272747665ec9d5bb61e01835258a940e321a288582ac4c18cf01b5a",
}
# Quanto a janela de uma fala pode avançar sobre o silêncio que vem depois dela.
FOLGA = .3
# Sílabas por segundo da voz sintetizada, enquanto não há tomadas do personagem para medir.
RITMO = 4.5
# Quanto dura, em segundos, uma pausa entre frases dentro da mesma fala.
PAUSA = .3
# Distância mínima até a fala seguinte.
RESPIRO = .08
# Uma referência de voz precisa de 1 a 15 s. Perto de 8 s o timbre fica estável.
REFERENCIA = (1.2, 8.)


def soma(caminho):
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def baixar_modelo(pasta, obter=urllib.request.urlretrieve, origem=ORIGEM, arquivos=None):
    """Baixa só o que falta ou está corrompido. Devolve os nomes baixados."""
    pasta = Path(pasta)
    baixados = []
    for nome, esperado in (arquivos or MODELO).items():
        destino = pasta / nome
        if destino.is_file() and soma(destino) == esperado:
            continue
        destino.parent.mkdir(parents=True, exist_ok=True)
        parcial = destino.with_name(destino.name + ".baixando")
        print(f"Baixando {nome}…", flush=True)
        obter(origem + nome, parcial)
        if soma(parcial) != esperado:
            parcial.unlink()
            raise ValueError(f"{nome} veio diferente do esperado. Tente de novo em alguns minutos: "
                             "o Hugging Face limita downloads seguidos.")
        parcial.replace(destino)
        baixados.append(nome)
    return baixados


def modelo_pronto(pasta):
    return all((Path(pasta) / nome).is_file() for nome in MODELO)


def identificador(nome, usados):
    """Nome de personagem que serve de chave e de nome de arquivo."""
    base = re.sub(r"[^\w-]+", "_", nome.strip(), flags=re.ASCII).strip("_") or "PERSONAGEM"
    final, n = base, 2
    while final in usados:
        final, n = f"{base}_{n}", n + 1
    usados.add(final)
    return final


def ler_projeto(projeto):
    projeto = Path(projeto).resolve()
    for nome in ("project.json", "segments.json"):
        if not (projeto / nome).is_file():
            raise ValueError(f"Não é um projeto do Dub: falta {nome} em {projeto}")
    meta = json_ler(projeto / "project.json")
    falas = sorted(json_ler(projeto / "segments.json"), key=lambda s: s["start"])
    nomes = {}
    arquivo = projeto / "characters.json"
    if arquivo.is_file():
        usados = set()
        for c in json_ler(arquivo):
            nomes[c["character_id"]] = identificador(c.get("name") or c["character_id"], usados)
    return projeto, meta, falas, nomes


def cache_da_fala(projeto, fala):
    h = fala.get("audio_hash") or ""
    p = projeto / "audio_cache" / f"{h}.wav"
    return p if re.fullmatch(r"[\w-]+", h) and not fala.get("pending_audio") and p.is_file() else None


def juntar_frases(linhas):
    """A frase partida em falas seguidas do mesmo personagem vira uma fala só.

    Uma tomada inteira aproveita a janela somada e mantém a pausa expressiva, em
    vez de duas tomadas espremidas que se atropelam. Devolve quantas falas sumiram.
    """
    import adaptar
    cena = [dict(nome=l.get("character_id"), source_text=l.get("source_text") or "", start=l["start"], end=l["end"])
            for l in linhas]
    sumiram = 0
    for g in reversed(adaptar.grupos(cena)):
        partes = [linhas[k] for k in g]
        # A fala dividida por uma interrupção não se junta de novo.
        if any(p.get("direcao") or p.get("overlapped") or p.get("voz_ambigua") or not p.get("target_text")
               or p.get("nao_juntar") for p in partes):
            continue

        def emendar(textos):
            saida = textos[0]
            for p, t in zip(partes[1:], textos[1:]):
                # O pedaço seguinte continua a frase: minúscula, como no original.
                fim = saida.rstrip()
                acabou = fim.endswith(("!", "?")) or (fim.endswith(".") and not fim.endswith("..."))
                if (p.get("source_text") or "")[:1].islower() and not acabou:
                    t = t[:1].lower() + t[1:]
                saida += " " + t
            return saida

        cabeca = partes[0]
        n = max(len(p.get("alternativas") or []) for p in partes)
        alternativas = [emendar([(p.get("alternativas") or [p["target_text"]])[min(i, len(p.get("alternativas") or [0]) - 1)]
                                 for p in partes]) for i in range(n)]
        if any(p.get("texto_do_dub") for p in partes):
            cabeca["texto_do_dub"] = " ".join(p.get("texto_do_dub") or p["target_text"] for p in partes)
        cabeca.update(target_text=emendar([p["target_text"] for p in partes]),
                      source_text=" ".join((p.get("source_text") or "").strip() for p in partes),
                      end=partes[-1]["end"], segmentos_origem=[p["segment_id"] for p in partes])
        if alternativas:
            cabeca["alternativas"] = [v for v in dict.fromkeys(alternativas) if v != cabeca["target_text"]]
        # A voz do Dub existe só para cada pedaço, não para a frase inteira.
        cabeca.pop("audio_reserva", None)
        if cabeca.pop("audio_hash", None) is not None:
            cabeca["pending_audio"] = True
        del linhas[g[1]:g[-1] + 1]
        sumiram += len(g) - 1
    return sumiram


def montar_roteiro(projeto, falas, nomes, de=None, ate=None):
    """As falas do Dub no formato do DubExpress, com a janela esticada sobre o silêncio."""
    linhas = []
    for f in falas:
        if f.get("kind") == "singing" or not (f.get("target_text") or "").strip():
            continue
        if (de is not None and f["end"] <= de) or (ate is not None and f["start"] >= ate):
            continue
        linha = dict(segment_id=f["segment_id"],
                     character_id=nomes.get(f.get("character_id"), f.get("character_id") or "NARRADOR"),
                     start=float(f["start"]), end=float(f["end"]),
                     source_text=f.get("source_text", ""), target_text=f["target_text"].strip(),
                     estilo="auto", semitons="auto")
        if f.get("direcao"):
            linha.update(direcao=True, estilo=f["estilo"])
        certo = linha["target_text"] if f.get("direcao") else corrigir(linha["target_text"])
        if certo != linha["target_text"]:
            f.setdefault("texto_do_dub", linha["target_text"])
            f["revisao"] = (f.get("revisao") + " + " if f.get("revisao") else "") + "português"
            linha["target_text"] = certo
        for chave in ("voz_ambigua", "entrada_automatica", "alternativas", "texto_do_dub", "personagem_anterior", "revisao", "segmentos_origem",
                      "alternativas_conferidas", "perdas_de_sentido", "modelo_do_texto", "avaliacao_por_texto",
                      "pai", "inicio_do_dub"):
            if f.get(chave) or (chave in ("alternativas_conferidas", "perdas_de_sentido") and chave in f):
                linha[chave] = f[chave]
        if f.get("overlapped"):
            linha["overlapped"] = True
        if f.get("speaker_status") in ("unknown", "uncertain") and not f.get("reviewed"):
            linha.update(speaker_status=f["speaker_status"], reviewed=False)
        reserva = None if f.get("personagem_anterior") else cache_da_fala(projeto, f)
        if reserva:
            linha["audio_reserva"] = str(reserva)
        linhas.append(linha)
    for l in linhas:
        # O horário do ator fica guardado: é a referência de toda mudança de janela.
        l.update(inicio_do_ator=l["start"], fim_do_ator=l["end"])
    # 1. Tempo que sobra na vizinha colada vai para quem não cabe.
    redistribuir(linhas)
    # 2. Depois, cada fala avança sobre o silêncio que vier depois dela.
    for atual, seguinte in zip(linhas, linhas[1:] + [None]):
        teto = atual["end"] + FOLGA
        if seguinte is not None:
            teto = min(teto, seguinte["start"] - RESPIRO)
        if not atual.get("direcao") and teto > atual["end"]:
            atual["end"] = round(teto, 3)
    return linhas


# Sincronia adaptativa. Sem análise de câmera, vale um limite só para todas as falas.
ANTES, DEPOIS, DESLOCA = .2, .5, .2


def duracoes_medidas(pasta, relatorio):
    """Quantos segundos cada fala precisa de verdade, medido nas tomadas da primeira passada.

    A fala que coube precisa do que ocupou. A que não coube precisa da sua tomada
    mais curta com boa pronúncia, já sem silêncio nas pontas e com as pausas
    internas encurtadas, na velocidade normal (1,08×).
    """
    from dub import COMPARA, limiar
    from motor import compactar, recorte
    medidas = {}
    for r in relatorio:
        if not r.get("audio"):
            continue
        apertada = "passa_da_janela_s" in r or r.get("taxa", 1) > LIMITE + .005
        if not apertada:
            b = blocos(ler(pasta / "trechos" / f"{r['id']}_depois.wav"), pausa=24)
            if b:
                medidas[r["id"]] = (b[-1][1] - b[0][0]) / SR
            continue
        boas = []
        for nome, d in (r.get("tomadas") or {}).items():
            arquivo = pasta / "trechos" / f"{nome}.wav"
            if d.get("texto") == r["texto"] and arquivo.is_file() \
                    and d.get("palavras", 1.) >= limiar(COMPARA, len(r["texto"].split())):
                try:
                    boas.append(len(compactar(recorte(ler(arquivo)))[0]) / SR / LIMITE)
                except ValueError:
                    pass
        if boas:
            medidas[r["id"]] = min(boas) + .03
    return medidas


def replanejar(linhas, precisa, antes=ANTES, depois=DEPOIS, desloca=DESLOCA):
    """Dá mais janela à fala que não coube, com a duração real medida. Devolve o que mudou, por fala.

    Quem coube na primeira passada fica como estava. A fala que precisa de mais tempo pega,
    nesta ordem: o silêncio depois dela (até `depois` s além do fim do ator); o silêncio
    antes (começa até `antes` s antes do ator); e, se a fala seguinte tem tempo sobrando,
    empurra o começo dela (até `desloca` s depois do ator). A seguinte termina onde já
    terminaria, então o atraso não passa adiante.
    """
    mudancas = {}
    voz_anterior, atraso = -1e9, 0.
    for k, l in enumerate(linhas):
        if l.get("direcao"):
            voz_anterior = l["end"]
            continue
        ini_ator, fim_ator = l.get("inicio_do_ator", l["start"]), l.get("fim_do_ator", l["end"])
        seguinte = linhas[k + 1] if k + 1 < len(linhas) else None
        ini, fim = l["start"] + atraso, l["end"]
        prox = seguinte["start"] if seguinte else fim + depois
        precisa_ = precisa.get(l["segment_id"], fim - ini)
        falta = precisa_ - (fim - ini)
        usado = dict(depois=0., antes=0., empurra=0., atraso=round(atraso, 3))
        if falta > 0:  # 1. o silêncio depois
            d = max(0., min(falta, prox - RESPIRO - fim, fim_ator + depois - fim))
            fim, falta, usado["depois"] = fim + d, falta - d, round(d, 3)
        if falta > 0 and atraso == 0:  # 2. o silêncio antes
            d = max(0., min(falta, ini - (voz_anterior + RESPIRO), ini - (ini_ator - antes)))
            ini, falta, usado["antes"] = ini - d, falta - d, round(d, 3)
            if d and k and not linhas[k - 1].get("direcao"):
                # A janela da fala anterior termina antes de esta começar: a voz dela já tinha terminado.
                linhas[k - 1]["end"] = round(min(linhas[k - 1]["end"], ini - RESPIRO / 2), 3)
        atraso = 0.
        if falta > 0 and seguinte is not None and not seguinte.get("direcao"):  # 3. a fala seguinte começa um pouco depois, se tem sobra
            ini_s = seguinte.get("inicio_do_ator", seguinte["start"])
            sobra = (seguinte["end"] - seguinte["start"]) - precisa.get(seguinte["segment_id"], seguinte["end"] - seguinte["start"])
            d = max(0., min(falta, sobra, ini_s + desloca - seguinte["start"]))
            if d > .01:
                fim, falta, atraso, usado["empurra"] = seguinte["start"] + d - RESPIRO / 2, falta - d, d, round(d, 3)
        l["start"], l["end"] = round(ini, 3), round(max(fim, ini + .2), 3)
        if abs(l["start"] - ini_ator) > .001 or abs(l["end"] - fim_ator) > .001:
            l.update(guia_inicio=ini_ator, guia_fim=fim_ator)
        usado["falta"] = round(max(0., falta), 3)
        if any(usado[c] > .001 for c in usado):
            mudancas[l["segment_id"]] = usado
        voz_anterior = l["start"] + min(precisa_, l["end"] - l["start"])
    return mudancas


def sobreposicoes_de_voz(pasta, linhas, relatorio):
    """Onde a voz de uma fala ainda soa quando a da seguinte começa. {id: segundos}.

    Uma tomada pode passar da sua janela e cair no silêncio antes da fala
    seguinte: isso é sobreposição de janelas, não de palavras. Aqui conta só a de palavras.
    """
    por_id = {r["id"]: r for r in relatorio if r.get("audio")}
    vozes = {}
    for l in linhas:
        r = por_id.get(l["segment_id"])
        if not r:
            continue
        b = blocos(ler(pasta / "trechos" / f"{r['id']}_depois.wav"), pausa=24)
        if b:
            fim = l["start"] + b[-1][1] / SR
            if "passa_da_janela_s" in r:
                fim = l["end"] + max(0., r["passa_da_janela_s"])
            vozes[l["segment_id"]] = (l["start"] + b[0][0] / SR, fim)
    saida, ordem = {}, [l["segment_id"] for l in linhas if l["segment_id"] in vozes]
    for a, b in zip(ordem, ordem[1:]):
        cima = vozes[a][1] - vozes[b][0]
        if cima > .03:
            saida[a] = round(cima, 2)
    return saida


def necessidade(linha):
    """Segundos que a fala deve ocupar em ritmo natural: a voz do Dub mede, o texto estima."""
    p = linha.get("audio_reserva")
    if p:
        b = blocos(ler(p), margem=3)
        if b:
            return (b[-1][1] - b[0][0]) / SR
    return .07 * len(linha["target_text"]) + .2


def redistribuir(linhas, precisa=necessidade, desvio=.8, varreduras=4):
    """Num diálogo colado, a fala que não cabe pega o tempo que sobra na vizinha.

    Em português a fala costuma sair mais longa que a original, e num bate-boca
    as janelas vêm coladas. Só se mexe na fronteira entre duas falas vizinhas
    (até 0,25 s de distância), só com tempo que sobra de verdade na outra, e
    nenhuma fala começa a mais de `desvio` s de onde o ator começou. A fala
    cuja janela mudou guarda o horário original em guia_inicio/guia_fim: ele
    continua valendo para a entonação. Devolve quantas falas mudaram.
    """
    pede = [precisa(l) for l in linhas]
    origem = [(l["start"], l["end"]) for l in linhas]
    for _ in range(varreduras):
        mexeu = False
        for i in range(len(linhas) - 1):
            a, b = linhas[i], linhas[i + 1]
            if a.get("direcao") or b.get("direcao"):
                continue
            if b["start"] - a["end"] > .25 or a.get("overlapped") or b.get("overlapped"):
                continue
            falta_a = pede[i] - (a["end"] - a["start"])
            falta_b = pede[i + 1] - (b["end"] - b["start"])
            if falta_a > .02 and falta_b < -.02:
                # A fronteira vai para depois: a seguinte começa mais tarde.
                d = min(falta_a, -falta_b, origem[i + 1][0] + desvio - b["start"])
            elif falta_b > .02 and falta_a < -.02:
                # A fronteira vem para antes: a seguinte começa mais cedo.
                d = -min(falta_b, -falta_a, b["start"] - (origem[i + 1][0] - desvio))
            else:
                continue
            if abs(d) < .02:
                continue
            a["end"] = round(a["end"] + d, 3)
            b["start"] = round(b["start"] + d, 3)
            mexeu = True
        if not mexeu:
            break
    mudou = 0
    for l, (ini, fim) in zip(linhas, origem):
        if abs(l["start"] - ini) > .001 or abs(l["end"] - fim) > .001:
            l.update(guia_inicio=ini, guia_fim=fim)
            mudou += 1
    return mudou


def montar_referencias(linhas, pasta, elenco=None, emergencias=None):
    """Uma gravação por personagem, feita das falas que o Dub sintetizou para ele.

    Prefere áudio próprio, depois a mesma voz sintética cadastrada no Dub.
    A duração mínima das referências originais continua independente.
    """
    pasta.mkdir(parents=True, exist_ok=True)
    por_personagem = {}
    for l in linhas:
        if l.get("audio_reserva"):
            por_personagem.setdefault(l["character_id"], []).append(Path(l["audio_reserva"]))
    elenco = elenco or {}
    mapa, duracao, avisos = {}, {}, []
    for c, arquivos in por_personagem.items():
        audios = sorted((ler(p) for p in arquivos), key=len, reverse=True)
        partes, total = [], 0
        for x in audios:
            b = blocos(x, margem=3)
            if not b:
                continue
            partes += [x[b[0][0]:b[-1][1]], np.zeros(round(.18 * SR), "f")]
            total += b[-1][1] - b[0][0]
            if total >= REFERENCIA[1] * SR:
                break
        if total < .5 * SR:
            continue
        x = np.concatenate(partes)[:round(14 * SR)]
        # O encoder exige 1 s. Complete somente o WAV de condicionamento,
        # sem repetir sílabas nem mudar a duração do diálogo.
        if len(x) < SR:
            x = np.pad(x, (0, SR - len(x)))
        salvar(pasta / f"{c}.wav", x * (.8 / max(.001, float(np.max(np.abs(x))))))
        mapa[c] = f"vozes/{c}.wav"
        duracao[c] = total
    if not mapa:
        raise ValueError("O projeto não tem áudio do Dub para servir de referência de voz. "
                         "Rode o Dub até o fim antes.")
    fontes = sorted(duracao, key=lambda c: (-duracao[c], c))
    for c in sorted({l["character_id"] for l in linhas}):
        if duracao.get(c, 0) >= REFERENCIA[0] * SR:
            continue
        cadastro = elenco.get(c, {})
        voz, genero = cadastro.get("voice_id"), cadastro.get("gender")
        mesma = next((o for o in fontes if voz and elenco.get(o, {}).get("voice_id") == voz
                      and duracao[o] >= REFERENCIA[0] * SR), None)
        if mesma:
            mapa[c] = mapa[mesma]
            avisos.append(f"{c} usa a mesma voz sintética cadastrada para {mesma} ({voz}).")
        elif c in duracao:
            avisos.append(f"{c} usa uma referência sintética própria curta ({duracao[c]/SR:.2f} s).")
        else:
            # Procura o mesmo voice_id até nas referências curtas, sem encadear empréstimos.
            fonte = next((o for o in fontes if voz and elenco.get(o, {}).get("voice_id") == voz), None)
            if fonte:
                mapa[c] = f"vozes/{fonte}.wav"
                avisos.append(f"{c} usa uma referência curta da mesma voz sintética de {fonte} ({voz}).")
                continue
            if emergencias is not None:
                emergencias.add(c)
            fonte = next((o for o in fontes if genero in ("male", "female")
                          and elenco.get(o, {}).get("gender") == genero), fontes[0])
            mapa[c] = f"vozes/{fonte}.wav"
            avisos.append(f"{c} sem áudio suficiente. Referência de emergência de {fonte}. Revise a voz.")
    return mapa, avisos


def _nivel(x):
    r = envelope(x)
    forte = r[r > max(.001, r.max(initial=0) * .15)]
    return 20 * np.log10(max(float(np.median(forte)), 1e-5)) if len(forte) >= 10 else None


def expressoes(falas, original):
    """Quanto cada fala foge do normal do seu personagem, de 0,3 (contida) a 1 (aos gritos).

    Compara o volume e o tom da fala com a mediana do personagem no vídeo inteiro.
    Uma fala gritada num personagem calmo vale mais que a mesma fala em quem só grita.
    """
    try:
        from timbre import _tom
    except ImportError:
        _tom = lambda x: None  # noqa: E731
    medidas = {}
    for f in falas:
        x = original[round(f["start"] * SR):round(f["end"] * SR)]
        nivel = _nivel(x) if len(x) >= .3 * SR else None
        if nivel is not None and not f.get("overlapped"):
            tom = _tom(x)
            medidas.setdefault(f.get("character_id"), []).append(
                (f["segment_id"], nivel, 12 * np.log2(tom) if tom else None))
    saida = {}
    for itens in medidas.values():
        niveis = np.array([n for _, n, _ in itens])
        tons = np.array([t for _, _, t in itens if t is not None])
        if len(niveis) < 4:
            continue
        dn = max(float(np.std(niveis)), 2.)
        dt = max(float(np.std(tons)), 1.5) if len(tons) >= 4 else None
        for i, n, t in itens:
            z = (n - np.median(niveis)) / dn
            if dt and t is not None:
                z = .6 * z + .4 * (t - np.median(tons)) / dt
            saida[i] = round(float(np.clip(.55 + .2 * z, .3, 1.)), 2)
    return saida


# Quantos semitons acima do tom normal do personagem a fala precisa estar para contar como
# aguda (grito, susto, desespero). Abaixo disso, a fala intensa é a de raiva contida, firme.
AGUDA = 3.
# Abaixo desta intensidade a fala é contida: quase um murmúrio para o personagem.
CONTIDA = .42


def tons_relativos(falas, original):
    """Quantos semitons cada fala está acima (ou abaixo) do tom mediano do seu personagem."""
    try:
        from timbre import _tom
    except ImportError:
        return {}
    por_personagem = {}
    for f in falas:
        x = original[round(f["start"] * SR):round(f["end"] * SR)]
        tom = _tom(x) if len(x) >= .3 * SR and not f.get("overlapped") else None
        if tom:
            por_personagem.setdefault(f.get("character_id"), []).append((f["segment_id"], 12 * np.log2(tom)))
    saida = {}
    for itens in por_personagem.values():
        if len(itens) >= 4:
            meio = float(np.median([t for _, t in itens]))
            saida.update({i: round(t - meio, 1) for i, t in itens})
    return saida


def estilo_da_fala(expressao, tom_relativo):
    """O perfil de voz que a fala pede: contido, natural, tenso (forte e grave) ou urgente (forte e agudo)."""
    if expressao >= INTENSA:
        return "urgente" if tom_relativo is not None and tom_relativo >= AGUDA else "tenso"
    return "contido" if 0 < expressao <= CONTIDA else "natural"


def _instavel(x):
    try:
        from timbre import instavel
    except ImportError:
        return 0.
    return instavel(x)


# Semelhança mínima com a voz do personagem, folga sobre os outros e limite de tom instável.
PROPRIA, FOLGA_DE_VOZ, INSTAVEL, GUIA_INSTAVEL = .6, .05, .2, .3
PROPRIA_NO_GRITO = .45
# Diferença de semelhança que faz uma fala mudar de personagem.
TROCA_INCERTA, TROCA_CONFIRMADA = .05, .12
# A partir desta intensidade a fala é tratada como intensa: referência emocional e guia do ator.
INTENSA = .68


def sobreposicoes_originais(falas):
    """IDs com áudio simultâneo, inclusive intervalos aninhados sem marcação do Dub."""
    sujas = {f["segment_id"] for f in falas if f.get("overlapped")}
    longa = None
    for f in sorted(falas, key=lambda f: f["start"]):
        if longa and round(f["start"] * SR) < round(longa["end"] * SR):
            sujas.update((longa["segment_id"], f["segment_id"]))
        if not longa or longa["end"] < f["end"]:
            longa = f
    return sujas


def _vozes_tipicas(falas, nomes, original, identidade):
    """Vetor de locutor de cada fala e a voz típica de cada personagem."""
    vetores = {}
    misturadas = sobreposicoes_originais(falas)
    for f in falas:
        if f["segment_id"] in misturadas or f.get("kind") == "singing":
            continue
        x = original[round(f["start"] * SR):round(f["end"] * SR)]
        b = blocos(x, margem=3) if len(x) else []
        if b:
            vetores[f["segment_id"]] = identidade(x[b[0][0]:b[-1][1]])
    centros = {}
    for c in {f.get("character_id") for f in falas} - {None}:
        m = np.array([vetores[f["segment_id"]] for f in falas
                      if f.get("character_id") == c and vetores.get(f["segment_id"]) is not None
                      and f["end"] - f["start"] >= .7
                      and not (f.get("speaker_status") in ("unknown", "uncertain") and not f.get("reviewed"))])
        if len(m) < 2:
            continue
        meio = m.mean(0)
        for _ in range(2):
            perto = m @ meio / np.linalg.norm(meio)
            meio = m[perto >= np.median(perto) - .1].mean(0)
        centros[c] = meio / np.linalg.norm(meio)
    return vetores, centros


def revisar_personagens(falas, nomes, original, identidade):
    """Troca o personagem da fala cuja voz é claramente de outro. Devolve {segment_id: nome antigo}.

    A fala que o Dub marcou como incerta muda com pouca diferença; a confirmada
    só com muita. Quem recebe a fala precisa ser bem parecido com ela.
    """
    vetores, centros = _vozes_tipicas(falas, nomes, original, identidade)
    trocas = {}
    for f in falas:
        v, atual = vetores.get(f["segment_id"]), f.get("character_id")
        if (f.get("reviewed") or f.get("direcao") or v is None
                or f["end"] - f["start"] < .5 or len(centros) < 2):
            continue
        notas = {c: float(v @ m) for c, m in centros.items()}
        melhor, segunda = sorted(notas, key=notas.get, reverse=True)[:2]
        margem = notas[melhor] - notas[segunda]
        if melhor != atual and notas[melhor] >= PROPRIA and margem < FOLGA_DE_VOZ:
            f["voz_ambigua"] = {nomes.get(c, c): round(notas[c], 4) for c in (melhor, segunda)}
            continue
        incerta = f.get("speaker_status") in ("unknown", "uncertain") and not f.get("reviewed")
        # Uma classificação inicial incerta ainda pode orientar a entonação
        # se a voz isolada confirmar o personagem com folga. Nunca vira referência.
        if incerta and margem >= TROCA_CONFIRMADA and notas[melhor] >= PROPRIA and f["end"] - f["start"] >= .7:
            f["guia_confirmada_para"] = melhor
        folga = TROCA_INCERTA if incerta else TROCA_CONFIRMADA
        if melhor != atual and notas[melhor] >= PROPRIA and notas[melhor] - notas.get(atual, 0.) >= folga:
            trocas[f["segment_id"]] = nomes.get(atual, atual)
            f["personagem_anterior"] = nomes.get(atual, atual)
            f["character_id"] = melhor
    return trocas


def eco_de_ordem(falas, nomes):
    """"Chega." ... "Eu disse que chega.": quem repete a própria ordem é quem a deu.

    Numa fala de meio segundo a voz não basta para saber quem falou. Mas quando alguém
    diz "I said <frase>" e a mesma frase está nas falas logo antes, com outro personagem,
    a primeira era dele. Só mexe em fala curta ou que o Dub marcou como incerta.
    Devolve {segment_id: nome antigo}.
    """
    def limpo(t):
        return re.sub(r"[^a-z' ]", "", (t or "").lower()).strip()

    trocas = {}
    for k, b in enumerate(falas):
        m = re.match(r"i (?:said|told you),?\s+(?:that\s+)?(.+)", limpo(b.get("source_text")))
        if not m or not b.get("character_id"):
            continue
        frase = m.group(1).strip()
        for a in reversed(falas[max(0, k - 6):k]):
            if a.get("reviewed") or a.get("direcao") or b["start"] - a["end"] > 10 or a.get("character_id") == b["character_id"]:
                continue
            dita = limpo(a.get("source_text"))
            curta = a["end"] - a["start"] < 1. or (a.get("speaker_status") in ("unknown", "uncertain") and not a.get("reviewed"))
            if dita and curta and (dita == frase or frase.endswith(dita) or dita.endswith(frase)):
                trocas[a["segment_id"]] = nomes.get(a.get("character_id"), a.get("character_id"))
                a["personagem_anterior"] = trocas[a["segment_id"]]
                a["character_id"] = b["character_id"]
                break
    return trocas


def reacao_do_citado(falas, nomes, generos):
    """"Ele dirige mal." ... "O quê?": quem reage é de quem se falou.

    Vale para a reação curta (uma ou duas palavras, com ? ou !) que vem colada numa fala em
    que alguém fala de um "he" ou de uma "she". O citado é o personagem daquele gênero que
    não é quem falou nem com quem se falava (quem tinha a palavra logo antes). Só decide
    quando sobra exatamente um, e só mexe em fala curta ou que o Dub marcou como incerta.
    Devolve {segment_id: nome antigo}.
    """
    trocas = {}
    for k in range(1, len(falas)):
        r, a = falas[k], falas[k - 1]
        if r.get("reviewed") or r.get("direcao"):
            continue
        texto = (r.get("source_text") or "").strip()
        incerta = r.get("speaker_status") in ("unknown", "uncertain") and not r.get("reviewed")
        if (not texto or not (incerta or r["end"] - r["start"] < 1.)
                or len(texto.split()) > 2 or texto[-1] not in "?!"):
            continue
        if r["start"] - a["end"] > 1. or not a.get("character_id"):
            continue
        dito = re.sub(r"[^a-z' ]", " ", (a.get("source_text") or "").lower()).split()
        citado = "male" if {"he", "him", "his", "he's"} & set(dito) else \
            "female" if {"she", "her", "hers", "she's"} & set(dito) else None
        if not citado:
            continue
        com_quem = next((f.get("character_id") for f in reversed(falas[:k - 1])
                         if f.get("character_id") and f["character_id"] != a["character_id"]), None)
        perto = {f.get("character_id") for f in falas[max(0, k - 8):k + 8]}
        candidatos = [c for c in perto if c and generos.get(c) == citado and c not in (a["character_id"], com_quem)]
        if len(candidatos) == 1 and candidatos[0] != r.get("character_id"):
            trocas[r["segment_id"]] = nomes.get(r.get("character_id"), r.get("character_id"))
            r["personagem_anterior"] = trocas[r["segment_id"]]
            r["character_id"] = candidatos[0]
    return trocas


def revisar_traducao(falas, nomes, generos, medida, adaptador, de=None, ate=None, ritmo_da_voz=None,
                     maior=None, maior_em="problematicas", regras=True):
    """Passa as falas do trecho pelo modelo de texto. Devolve o que mudou e o que foi recusado.

    `adaptador` revisa todas as falas e, se souber (`fidelidade`), confere o que cada texto
    perdeu do inglês: o do roteiro e cada versão mais curta. Versão que perde mais do que o
    texto do roteiro não vira alternativa.

    `maior`: um segundo modelo, melhor e mais lento. Com `maior_em="problematicas"` ele só
    refaz as falas em que o primeiro perdeu sentido e as falas intensas (provocação, ameaça,
    ordem); com `"todas"`, refaz todas. Os dois não ficam na memória ao mesmo tempo.
    """
    cena = [dict(nome=nomes.get(f.get("character_id"), "Alguém"), genero=generos.get(f.get("character_id")), pai=f.get("pai"),
                 source_text=f.get("source_text") or "", target_text=(f.get("target_text") or "").strip(),
                 start=f["start"], end=f["end"], expressao=medida.get(f["segment_id"], 0)) for f in falas]
    mudancas, recusas = {}, {}
    import adaptar
    from encurtar import versoes
    # Quantas sílabas por segundo a voz sintetizada de cada personagem fala de verdade, medido
    # nas tomadas de rodadas anteriores. Sem medida, um valor cauteloso: prometer menos
    # sílabas do que cabem custa pouco; prometer mais faz a fala não caber.
    ritmo = {c: (ritmo_da_voz or {}).get(nomes.get(c, c), RITMO) for c in {f.get("character_id") for f in falas}}
    juiz = adaptador if hasattr(adaptador, "fidelidade") else None
    perdas = {}

    def perdeu(k, texto):
        """O que `texto` deixa de dizer do inglês da fala k. Sem juiz, nada se sabe: lista vazia."""
        if juiz is None or not texto:
            return []
        chave = (k, texto)
        if chave not in perdas:
            ingles = cena[k]["source_text"]
            perdas[chave] = list(dict.fromkeys(
                intencao.alertas(ingles, texto) + juiz.fidelidade(ingles, texto)))
        return perdas[chave]

    def fora(f):
        return (de is not None and f["end"] <= de) or (ate is not None and f["start"] >= ate)

    def recusar(k, texto):
        recusas.setdefault(falas[k]["segment_id"], []).append(texto)

    def aplicar(k, novo, origem):
        f = falas[k]
        if novo and novo != cena[k]["target_text"]:
            f.setdefault("texto_do_dub", cena[k]["target_text"])
            f["target_text"] = cena[k]["target_text"] = novo
            mudancas[f["segment_id"]] = (f["texto_do_dub"], novo)
            f["revisao"] = origem

    def generos_de(k):
        return (adaptar._ouvinte(cena, k) or {}).get("genero"), cena[k].get("genero")

    def proposta(k, modelo, origem, recusada=None):
        """Pede a fala ao modelo e fica com o que não perde mais do que o texto atual."""
        f = falas[k]
        normal, curta, recusadas = modelo.adaptar(cena, k, recusada) if recusada else modelo.adaptar(cena, k)
        for r_ in recusadas:
            recusar(k, r_)
        normal, curta = (adaptar.corrigir_genero(t, *generos_de(k))[0] if t else t for t in (normal, curta))
        if not cena[k]["target_text"]:
            # Sem rascunho: fica a proposta, qualquer que seja.
            if normal or curta:
                f["target_text"] = cena[k]["target_text"] = normal or curta
                mudancas[f["segment_id"]] = ("", normal or curta)
                f["revisao"] = origem
            return
        if len(cena[k]["source_text"].split()) < 3 and normal is None and curta:
            # Fala de uma ou duas palavras: o rascunho fica, salvo se ele perde sentido e a proposta não.
            if juiz is None and hasattr(modelo, "fidelidade"):
                normal, curta = curta, None  # entra provisória; o juiz decide depois
            elif len(perdeu(k, curta)) < len(perdeu(k, cena[k]["target_text"])):
                normal, curta = curta, None
            elif len(curta) >= len(cena[k]["target_text"]) - 1:
                curta = None
        if normal:
            falta_nova, falta_atual = perdeu(k, normal), perdeu(k, cena[k]["target_text"])
            if len(falta_nova) > len(falta_atual) or (
                    juiz is not None and set(intencao.alertas(cena[k]["source_text"], normal)) - set(falta_atual)):
                recusar(k, f"normal: «{normal}» (perdeu: {', '.join(falta_nova)})")
                f["proposta_recusada"] = f"«{normal}»: perdeu {', '.join(falta_nova)}"
                normal = None
            else:
                f.pop("proposta_recusada", None)
                aplicar(k, normal, origem)
        if curta:
            f["alternativas"] = [curta] + [v for v in f.get("alternativas", []) if len(v) < len(curta) - 1]

    def fechar_fala(k):
        """Gênero, versão mínima, versões por regra; e o corte das que perdem sentido."""
        f = falas[k]
        certo, trocas = adaptar.corrigir_genero(cena[k]["target_text"], *generos_de(k))
        if trocas:
            aplicar(k, certo, (f.get("revisao") + " + " if f.get("revisao") else "") + "gênero: " + ", ".join(trocas))
        if f.get("alternativas"):
            f["alternativas"] = [adaptar.corrigir_genero(v, *generos_de(k))[0] for v in f["alternativas"]]
        # Versão mínima, só para quem precisa: o texto mais curto até aqui ainda tem mais
        # sílabas do que cabem na janela, na velocidade natural do personagem.
        if hasattr(adaptador, "minima"):
            proxima = falas[k + 1]["start"] if k + 1 < len(falas) else f["end"] + FOLGA
            janela = max(.3, min(proxima - RESPIRO, f["end"] + FOLGA) - f["start"])
            menor = (f.get("alternativas") or [cena[k]["target_text"]])[-1]
            # Cada pausa no meio da fala (fim de frase, reticências) gasta tempo sem dizer sílaba.
            pausas = len(re.findall(r"[.!?…]+\s+\S", menor))
            cabem = max(2, round(max(.3, janela - PAUSA * pausas) * ritmo.get(f.get("character_id"), RITMO)))
            if adaptar.silabas(menor) > cabem:
                minima, recusadas = adaptador.minima(cena[k]["source_text"], menor, cabem)
                for r_ in recusadas:
                    recusar(k, r_)
                if minima:
                    minima = adaptar.corrigir_genero(minima, *generos_de(k))[0]
                    f["alternativas"] = [*f.get("alternativas", []), minima]
                    f["silabas_que_cabem"] = cabem
        if juiz is None:
            return
        # Com juiz, as versões por regra entram aqui, para serem conferidas como as outras.
        candidatas = list(f.get("alternativas", []))
        if regras:
            for v in versoes((candidatas or [cena[k]["target_text"]])[-1])[-2:]:
                if v not in candidatas and v != cena[k]["target_text"]:
                    candidatas.append(v)
        aceitas, base = [], set(perdeu(k, cena[k]["target_text"]))
        por_texto = {cena[k]["target_text"]: sorted(base)}
        for v in dict.fromkeys(candidatas):
            a_mais = [p for p in perdeu(k, v) if p not in base]
            if a_mais:
                recusar(k, f"curta: «{v}» (perdeu: {', '.join(a_mais)})")
            else:
                aceitas.append(v)
                por_texto[v] = perdeu(k, v)
        f["avaliacao_por_texto"] = por_texto
        f["alternativas"] = aceitas
        f["alternativas_conferidas"] = True
        f["perdas_de_sentido"] = sorted(base)

    # A parte de uma fala dividida pode chegar sem tradução ("Crazy?"): o modelo traduz do zero.
    dentro = [k for k, f in enumerate(falas) if not f.get("direcao") and not fora(f) and cena[k]["source_text"].strip()
              and (cena[k]["target_text"] or f.get("pai")) and f.get("kind") != "singing"]
    for n, k in enumerate(dentro):
        proposta(k, adaptador, "contexto")
        fechar_fala(k)
        print(f"  texto {n+1}/{len(dentro)}", end="\r", flush=True)
    refeitas = []
    if maior is not None:
        refeitas = [k for k in dentro if maior_em == "todas" or falas[k].get("perdas_de_sentido")
                    or cena[k]["expressao"] >= INTENSA or intencao.atos(cena[k]["source_text"])]
        pendentes = list(refeitas)
        for volta in range(2):
            if not pendentes:
                break
            if hasattr(adaptador, "fechar"):
                adaptador.fechar()
            # O modelo maior só propõe. Quem confere é o juiz, depois, com ele fora da memória.
            guardado, juiz = juiz, None
            for n, k in enumerate(pendentes):
                f = falas[k]
                f["alternativas_antes"] = f.pop("alternativas", [])
                f.setdefault("texto_do_pequeno", cena[k]["target_text"])
                f.setdefault("revisao_do_pequeno", f.get("revisao"))
                proposta(k, maior, "modelo maior", f.get("proposta_recusada") if volta else None)
                print(f"  modelo maior {n+1}/{len(pendentes)}", end="\r", flush=True)
            juiz = guardado
            if hasattr(maior, "fechar"):
                maior.fechar()
            de_novo = []
            for k in pendentes:
                f = falas[k]
                # A proposta entrou sem conferência; se perde mais do que o texto anterior, volta atrás.
                antes = f["texto_do_pequeno"]
                if cena[k]["target_text"] != antes:
                    curta_ = len(cena[k]["source_text"].split()) < 3
                    nova, velha = len(perdeu(k, cena[k]["target_text"])), len(perdeu(k, antes))
                    texto_novo = cena[k]["target_text"]
                    risco_novo = set(intencao.alertas(cena[k]["source_text"], texto_novo)) - set(perdeu(k, antes))
                    # Sem texto anterior (parte de fala dividida, sem rascunho) não há para onde voltar.
                    if antes and (nova > velha or risco_novo or (curta_ and nova >= velha)):
                        falta = perdeu(k, texto_novo)
                        motivo = "perdeu: " + ", ".join(falta) if falta else "empate com o texto anterior"
                        recusar(k, f"normal: «{texto_novo}» ({motivo})")
                        if not falta and len(texto_novo) < len(antes):
                            f.setdefault("alternativas", []).insert(0, texto_novo)
                        if falta:
                            f["proposta_recusada"] = f"«{texto_novo}»: perdeu {', '.join(falta)}"
                        f["target_text"] = cena[k]["target_text"] = antes
                        f["revisao"] = f.get("revisao_do_pequeno")
                        if antes == f.get("texto_do_dub", antes):
                            mudancas.pop(f["segment_id"], None)
                            f.pop("texto_do_dub", None)
                        else:
                            mudancas[f["segment_id"]] = (f["texto_do_dub"], antes)
                        if not curta_:
                            de_novo.append(k)
                    else:
                        f["modelo_do_texto"] = "maior"
                f["alternativas"] = f.get("alternativas", []) + [
                    v for v in f.pop("alternativas_antes", []) if v not in f.get("alternativas", [])]
                fechar_fala(k)
            pendentes = de_novo
    # Parte de fala dividida que ficou sem tradução: a divisão é desfeita, para a fala não sumir.
    for k in sorted((k for k in dentro if falas[k].get("pai") and not cena[k]["target_text"]), reverse=True):
        irma = next((j for j in range(len(falas)) if j != k and falas[j].get("pai") == falas[k]["pai"]), None)
        if irma is not None:
            falas[irma]["source_text"] = " ".join(sorted((falas[irma]["source_text"], falas[k]["source_text"]),
                                                         key=lambda t: t != falas[min(irma, k)]["source_text"]))
            falas[irma]["divisao_desfeita"] = True
            recusar(irma, f"divisão desfeita: «{falas[k]['source_text']}» ficou sem tradução")
    for k in dentro:
        for chave in ("proposta_recusada", "texto_do_pequeno", "revisao_do_pequeno", "alternativas_antes"):
            falas[k].pop(chave, None)
    return mudancas, {k: list(dict.fromkeys(v)) for k, v in recusas.items()}, [falas[k]["segment_id"] for k in refeitas]


def referencias_originais(falas, nomes, original, pasta, reserva, identidade=None, medida=None, tons=None):
    """Biblioteca de vozes por personagem e por emoção, tirada da fala original do vídeo.

    Como na V4: a voz clonada é a do próprio personagem, com uma gravação para a
    conversa normal, uma para as falas intensas e uma para as contidas. Só entram
    falas limpas: sem sobreposição, com o personagem confirmado e sem outra fala
    na mesma janela. Quem não tem 1,2 s assim fica com a voz do Dub (`reserva`).

    Com `identidade` (o vetor de locutor do modelo), cada fala é comparada com a
    voz típica do personagem e dos outros. Sai da biblioteca a fala que parece de
    outra pessoa, a que mistura duas vozes e a de tom instável: uma referência
    com duas vozes faz o clone falar grosso e fino na mesma frase. Devolve também
    os `segment_id` das falas que não servem de guia de interpretação.
    """
    pasta.mkdir(parents=True, exist_ok=True)
    limpas = {}
    exp_por_audio = {}
    misturadas = sobreposicoes_originais(falas)
    for f in sorted(falas, key=lambda f: f["start"]):
        c = nomes.get(f.get("character_id"), f.get("character_id"))
        if not c or f["segment_id"] in misturadas or f.get("voz_ambigua") or f.get("kind") == "singing":
            continue
        if f.get("speaker_status") in ("unknown", "uncertain") and not f.get("reviewed"):
            continue
        x = original[round(f["start"] * SR):round(f["end"] * SR)]
        b = blocos(x, margem=3) if len(x) else []
        if not b:
            continue
        x = x[b[0][0]:b[-1][1]]
        nivel = _nivel(x)
        if len(x) >= .7 * SR and nivel is not None:
            exp_por_audio[id(x)] = (medida or {}).get(f["segment_id"])
            limpas.setdefault(c, []).append((x, nivel, intensidade(x), f["segment_id"]))

    recusadas, gritos, divididos = set(), None, {}
    niveis = {c: float(np.median([n for _, n, _, _ in itens])) for c, itens in limpas.items()}
    if identidade is not None:
        gritos = {}
        vetores = {c: [identidade(x) for x, *_ in itens] for c, itens in limpas.items()}
        centro = {}
        for c, vs in vetores.items():
            m = np.array([v for v in vs if v is not None])
            if not len(m):
                continue
            meio = m.mean(0)
            for _ in range(2):  # tira do centro as falas mais distantes dele
                perto = m @ meio / np.linalg.norm(meio)
                meio = m[perto >= np.median(perto) - .1].mean(0)
            centro[c] = meio / np.linalg.norm(meio)
        for c, itens in list(limpas.items()):
            boas = []
            for item, v in zip(itens, vetores[c]):
                if v is None or c not in centro:
                    continue
                propria = float(v @ centro[c])
                alheia = max((float(v @ m) for o, m in centro.items() if o != c), default=0.)
                oscila = _instavel(item[0])
                if propria >= PROPRIA and propria - alheia >= FOLGA_DE_VOZ and oscila <= INSTAVEL:
                    boas.append(item)
                # Quem grita parece menos consigo mesmo. Para a referência intensa a
                # régua é outra: menos semelhança, mas ainda mais ele do que os outros.
                # Intensa pela mesma medida que decide o tratamento da fala; sem ela, pelo volume.
                forte = medida[item[3]] >= INTENSA if medida and item[3] in medida \
                    else item[1] >= niveis[c] + 4 or item[2] >= ESTILOS["tenso"]
                if forte and propria >= PROPRIA_NO_GRITO and propria - alheia >= FOLGA_DE_VOZ \
                        and oscila <= GUIA_INSTAVEL:
                    gritos.setdefault(c, []).append(item[0])
                    # Com o tom de cada fala, a voz intensa se divide em duas: a aguda e a firme.
                    if tons is not None and item[3] in tons:
                        divididos.setdefault(c, {}).setdefault(
                            "urgente" if tons[item[3]] >= AGUDA else "tenso", []).append(item[0])
                # Para guiar a interpretação basta não ser de outra pessoa nem ter duas vozes:
                # um grito do próprio personagem parece menos com ele e ainda é o melhor guia.
                if propria < alheia or oscila > GUIA_INSTAVEL:
                    recusadas.add(item[3])
            limpas[c] = boas
    limpas = {c: [i[:3] for i in itens] for c, itens in limpas.items()}

    def gravar(trechos, destino, minimo):
        partes, total = [], 0
        for x in sorted(trechos, key=len, reverse=True):
            partes += [x * (.5 / max(.001, float(np.max(np.abs(x))))), np.zeros(round(.18 * SR), "f")]
            total += len(x)
            if total >= REFERENCIA[1] * SR:
                break
        if total < minimo * SR:
            return False
        salvar(destino, np.concatenate(partes)[:round(14 * SR)])
        return True

    mapa, avisos = {}, []
    for c in sorted({nomes.get(f.get("character_id"), f.get("character_id")) for f in falas} - {None}):
        itens = limpas.get(c, [])
        centro = niveis.get(c, 0.)
        intensa = [x for x, n, e in itens if n >= centro + 4 or e >= ESTILOS["tenso"]] \
            if gritos is None else gritos.get(c, [])
        contida = [x for x, n, e in itens if n <= centro - 4 and e < ESTILOS["tenso"]]
        normal = [x for x, n, e in itens if abs(n - centro) < 4 and e < ESTILOS["tenso"]
                  and not any(x is g for g in intensa)]
        perfil = {}
        if gravar(normal, pasta / f"{c}.natural.wav", 3) or gravar([x for x, _, _ in itens], pasta / f"{c}.natural.wav", REFERENCIA[0]):
            perfil["natural"] = f"vozes/{c}.natural.wav"
        else:
            if c in reserva:
                mapa[c] = reserva[c]
                avisos.append(f"{c} tem pouca fala limpa no original: usa a voz do Dub.")
            continue
        if gravar(intensa, pasta / f"{c}.intensa.wav", 2.):
            perfil["tenso"] = perfil["urgente"] = f"vozes/{c}.intensa.wav"
            # Perfil próprio para a fala aguda (grito, susto) e para a firme (raiva), quando
            # há fala limpa bastante de cada uma. Senão, as duas dividem a gravação intensa.
            for estilo_, arquivo in (("urgente", "urgente"), ("tenso", "tenso")):
                if gravar(divididos.get(c, {}).get(estilo_, []), pasta / f"{c}.{arquivo}.wav", 2.):
                    perfil[estilo_] = f"vozes/{c}.{arquivo}.wav"
            # Sem a medida de tom, a divisão é pela intensidade: grito de um lado, tensão do outro.
            # Só quando há material suficiente nos dois registros.
            if perfil["tenso"] == perfil["urgente"]:
                urgentes = [x for x in intensa if (exp_por_audio.get(id(x)) or 0) >= .84]
                tensas = [x for x in intensa if INTENSA <= (exp_por_audio.get(id(x)) or 0) < .84]
                if min(sum(map(len, urgentes)), sum(map(len, tensas))) >= 2 * SR:
                    for estilo_, grupo in (("urgente", urgentes), ("tenso", tensas)):
                        gravar(grupo, pasta / f"{c}.{estilo_}.wav", 2.)
                        perfil[estilo_] = f"vozes/{c}.{estilo_}.wav"
        if gravar(contida, pasta / f"{c}.contida.wav", 2.5):
            perfil["contido"] = f"vozes/{c}.contida.wav"
        mapa[c] = perfil
    return mapa, avisos, recusadas


def legenda(linhas, relatorio, destino):
    def marca(t):
        ms = round(max(0., t) * 1000)
        return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"
    com_audio = {r["id"]: r["texto"] for r in relatorio if r["audio"]}
    # A legenda mostra o que foi dito, inclusive quando o texto foi encurtado.
    blocos_srt = [f"{n}\n{marca(l['start'])} --> {marca(l['end'])}\n{com_audio[l['segment_id']]}\n"
                  for n, l in enumerate((l for l in linhas if l["segment_id"] in com_audio), 1)]
    destino.write_text("\n".join(blocos_srt), encoding="utf-8")


def nivel_da_voz(voz, guia):
    """Ganho que deixa a dublagem no volume médio da voz original, entre -6 e +12 dB."""
    def falado(x):
        b = blocos(x)
        return rms(np.concatenate([x[i:j] for i, j in b])) if b else 0.
    a, b = falado(guia), falado(voz)
    return float(np.clip(a / b, .5, 4.)) if a > 1e-4 and b > 1e-4 else 1.


def mixar(pasta, fundo, guia, video, linhas, relatorio):
    """Voz + fundo do jogo. Com vídeo, sai o MP4 final; sem, só o áudio."""
    voz = ler(pasta / "previa.wav")
    ganho = nivel_da_voz(voz, guia) if guia is not None else 1.
    mixagem = pasta / "dublagem.wav"
    filtro = (f"[0:a]aresample=44100,volume={ganho:.4f},pan=stereo|c0=c0|c1=c0[v];"
              "[1:a]aresample=44100,aformat=channel_layouts=stereo[f];"
              "[f][v]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[m]")
    ff("-i", pasta / "previa.wav", "-i", fundo, "-filter_complex", filtro,
       "-map", "[m]", "-c:a", "pcm_s16le", mixagem)
    legenda(linhas, relatorio, pasta / "dublado.pt-BR.srt")
    if video is None:
        return mixagem
    final = pasta / "dublado.pt-BR.mp4"
    ff("-i", video, "-i", mixagem, "-i", pasta / "dublado.pt-BR.srt",
       "-map", "0:v:0", "-map", "1:a:0", "-map", "0:a:0?", "-map", "2:s:0",
       "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-c:s", "mov_text",
       "-disposition:a:0", "default", "-disposition:a:1", "0", "-disposition:s:0", "0",
       "-metadata:s:a:0", "language=por", "-metadata:s:a:0", "title=Português • voz sintética (IA)",
       "-metadata:s:a:1", "language=eng", "-metadata:s:a:1", "title=Áudio original",
       "-metadata:s:s:0", "language=por", "-shortest", final)
    return final


def resumo(relatorio, avisos_voz):
    falas = [r for r in relatorio if r["audio"]]
    notas = [r["palavras"] for r in falas if r.get("palavras") is not None]

    def tem(r, trecho):
        return any(trecho in a for a in r["avisos"])
    return dict(
        falas=len(relatorio), dubladas=len(falas),
        pendentes=[r["id"] for r in relatorio if not r["audio"]],
        interpretadas=sum(1 for r in falas if not tem(r, "Voz de reserva")),
        entonacao_guiada=sum(1 for r in falas if r.get("entonacao_guiada")),
        voz_de_reserva=sum(1 for r in falas if tem(r, "Voz de reserva")),
        usam_silencio=sum(1 for r in falas if tem(r, "Usa o silêncio") or tem(r, "Usa parte do silêncio")),
        entradas_ajustadas=[r["id"] for r in falas if r.get("entrada_automatica")],
        melodia_ajustada=[r["id"] for r in falas if "inclinacao_st" in r.get("timbre", {})],
        tom_instavel_final=[r["id"] for r in falas if r.get("tom_instavel_final")],
        aceleradas_alem_de_1_08=sum(1 for r in falas if r.get("taxa", 1) > LIMITE + .001),
        maior_aceleracao=max((r.get("taxa", 1) for r in falas), default=1),
        palavras_conferidas=len(notas),
        palavras_em_duvida=[r["id"] for r in falas if tem(r, "O reconhecedor ouviu outra coisa")],
        palavras_em_duvida_apos_ajustes=[r["id"] for r in falas if r.get("faixa_final") in ("mediana", "rejeitada")],
        encurtadas=[r["id"] for r in falas if "texto_original" in r],
        nao_couberam=[r["id"] for r in falas if "passa_da_janela_s" in r],
        conflitos=[r["id"] for r in falas if r.get("conflito")],
        faixas={f: sum(1 for r in falas if r.get("faixa") == f) for f in ("aprovada", "comparada", "mediana", "rejeitada")},
        tomadas_geradas=sum(len(r.get("tomadas", {})) for r in relatorio),
        de_rodada_anterior=[r["id"] for r in falas if r.get("tomada_de_rodada_anterior")],
        entendimento_medio=round(float(np.mean(notas)), 3) if notas else None,
        entendidas_por_inteiro=sum(1 for r in falas if (r.get("palavras") or 0) >= .99),
        avisos_de_voz=avisos_voz)


def relatorio_da_rodada(relatorio, dados, vozes, destino, linhas=(), recusas_de_texto=None):
    """O que a rodada fez, para ler sem abrir o painel: textos, velocidades, vozes e falhas."""
    def hora(t):
        return f"{int(t // 60)}:{t % 60:05.2f}"

    def tabela(titulo, cabecalho, linhas, vazio):
        saida = [f"## {titulo}", ""]
        if not linhas:
            return saida + [vazio, ""]
        saida += ["| " + " | ".join(cabecalho) + " |", "|" + "---|" * len(cabecalho)]
        return saida + ["| " + " | ".join(str(c).replace("|", "/") for c in l) + " |" for l in linhas] + [""]

    falas = [r for r in relatorio if r["audio"]]
    texto = ["# Relatório da rodada", "",
             f"{dados['dubladas']} de {dados['falas']} falas dubladas. "
             f"{len(dados['encurtadas'])} com texto encurtado, "
             f"{sum(1 for r in falas if r.get('taxa', 1) > 1.005)} aceleradas, "
             f"{len(dados['nao_couberam'])} passando do tempo, {len(dados['conflitos'])} em conflito com a fala seguinte, "
             f"{len(dados['pendentes'])} sem dublagem.", ""]
    por_id = {l["segment_id"]: l for l in linhas}
    if "triagem" in dados:
        revisao = dados["triagem"]
        texto += ["## Revisão técnica por personagem", "",
                  "P0 pede escuta antes da publicação. P1 indica risco de qualidade e P2 pede conferência de elenco. "
                  "As medidas orientam a revisão humana. Um alerta pode ser falso. "
                  "A última conferência ouve a fala isolada após ajustes, antes da mixagem com o fundo.", ""]
        texto += tabela("Cobertura", ["Personagem", "Falas", "Guias descartadas", "Ref. alternativa",
                                     "Tom instável final", "Reconferidas", "Revisar pronúncia"],
                        [(c, *(d.get(k, 0) for k in ("falas", "guias_recusadas", "referencias_alternativas",
                                                      "tom_instavel", "reconferidas", "revisar_pronuncia")))
                         for c, d in revisao["personagens"].items()], "Sem dados.")
        por_prioridade = sorted(((f, a) for f in revisao["fila"] for a in f["alertas"]),
                                key=lambda par: (par[1]["prioridade"], par[0]["inicio"]))
        texto += tabela("Ordem de escuta", ["Prioridade", "Tempo", "Fala", "Personagem", "Texto", "Evidência", "Teste sugerido"],
                        [(a["prioridade"], hora(f["inicio"]), f["id"], f["personagem"], f["texto"], a["motivo"], a["teste"])
                         for f, a in por_prioridade], "Sem alertas automáticos.")
        texto += tabela("Reconhecimento após ajustes", ["Tempo", "Fala", "Tomada", "Após ajustes", "Transcrição final"],
                        [(hora(r["inicio"]), r["id"], f"{r['palavras']:.0%}" if r.get("palavras") is not None else "—",
                          f"{r['palavras_finais']:.0%}", r["ouvido_final"])
                         for r in falas if "palavras_finais" in r], "Nenhuma fala reconferida.")
    texto += tabela("Entradas ajustadas pela voz", ["Fala", "Antes (s)", "Nova janela (s)", "Sinal principal (s)"],
                    [(r["id"], e["anterior"], e["nova"], e["sinal_principal"]) for r in falas
                     if (e := r.get("entrada_automatica"))], "Nenhuma.")
    texto += tabela("Interpretação escolhida", ["Fala", "Tomada", "Erro de entonação (semitons)", "Similaridade de voz"],
                    [(r["id"], r["tomada"], m.get("erro_contorno_st", "—"), m.get("similaridade_voz", "—"))
                     for r in falas if (m := r.get("interpretacoes", {}).get(r.get("tomada")))],
                    "Sem medidas disponíveis.")
    texto += tabela("Melodia ajustada", ["Fala", "Inclinação (st)", "Erro antes (st)", "Erro depois (st)"],
                    [(r["id"], t["inclinacao_st"], t["erro_antes_st"], t["erro_depois_st"])
                     for r in falas if "inclinacao_st" in (t := r.get("timbre") or {})],
                    "Nenhum ajuste de melodia.")
    texto += tabela("Conferir a ordem das falas", ["Tempo", "Fala", "Motivo"],
                    [(hora(l["start"]), l["segment_id"], "Perguntas muito próximas. Confira se há uma interrupção.")
                     for l in linhas if (l.get("source_text") or "").count("?") > 1
                     and l["end"] - l["start"] < 1.5], "Nenhuma.")
    texto += tabela("Revisar atribuição de voz", ["Tempo", "Fala", "Personagem", "Texto"],
                    [(hora(l["start"]), l["segment_id"], l["character_id"], l["target_text"])
                     for l in linhas if not l.get("direcao") and
                     (l.get("speaker_status") in ("unknown", "uncertain") or
                      l.get("fim_do_ator", l["end"]) - l.get("inicio_do_ator", l["start"]) <= .7)],
                    "Nenhuma.")
    texto += tabela("Personagens corrigidos", ["Tempo", "Fala", "Era de", "Passou para", "Texto"],
                    [(hora(r["inicio"]), r["id"], por_id[r["id"]]["personagem_anterior"], r["personagem"], r["texto"])
                     for r in relatorio if por_id.get(r["id"], {}).get("personagem_anterior")], "Nenhum.")
    texto += tabela("Frases que estavam partidas e foram dubladas inteiras", ["Tempo", "Falas", "Texto"],
                    [(hora(r["inicio"]), " + ".join(por_id[r["id"]]["segmentos_origem"]), r["texto"])
                     for r in relatorio if por_id.get(r["id"], {}).get("segmentos_origem")], "Nenhuma.")
    texto += tabela("Tomadas aproveitadas de uma rodada anterior", ["Tempo", "Fala", "Texto", "Entendido"],
                    [(hora(r["inicio"]), r["id"], r["texto"], f"{round(100 * r.get('palavras', 1))}%")
                     for r in falas if r.get("tomada_de_rodada_anterior")], "Nenhuma.")
    texto += tabela("Tradução revisada pelo modelo de texto", ["Tempo", "Fala", "Inglês", "Tradução do Dub", "Revisada", "Como"],
                    [(hora(r["inicio"]), r["id"], por_id[r["id"]].get("source_text", ""), por_id[r["id"]]["texto_do_dub"],
                      por_id[r["id"]]["target_text"], por_id[r["id"]].get("revisao", ""))
                     for r in relatorio if por_id.get(r["id"], {}).get("texto_do_dub")],
                    "Nenhuma fala mudou, ou a rodada não usou o modelo de texto.")
    if recusas_de_texto:
        texto += tabela("Propostas do modelo de texto que foram recusadas", ["Fala", "Proposta e motivo"],
                        [(i, "; ".join(r)) for i, r in sorted(recusas_de_texto.items())], "Nenhuma.")
    nomes_das_faixas = dict(aprovada="aprovada (90% ou mais)", comparada="aceita depois de comparar (75% a 89%)",
                            mediana="mediana, para revisar (50% a 74%)", rejeitada="rejeitada (abaixo de 50%), para revisar")
    conferidas = [r for r in falas if "faixa" in r]
    if conferidas:
        contagem = {f: sum(1 for r in conferidas if r["faixa"] == f) for f in nomes_das_faixas}
        texto += ["## Controle de qualidade das tomadas", "",
                  "Um reconhecedor de fala ouve cada tomada e mede quanto do texto ele entendeu. "
                  "Em fala de uma ou duas palavras a medida é mais frouxa, porque o reconhecedor erra mais nelas.", "",
                  ", ".join(f"{n} {f}" + ("s" if n != 1 else "") for f, n in contagem.items() if n) + ".", ""]
        texto += tabela("Falas que precisaram de mais de uma configuração, ou ficaram abaixo de aprovada",
                        ["Tempo", "Fala", "Texto", "Resultado", "Entendido", "Ouviu", "Configurações", "Tomadas"],
                        [(hora(r["inicio"]), r["id"], r["texto"], nomes_das_faixas[r["faixa"]], f"{round(100 * r['palavras'])}%",
                          r.get("ouvido", ""), r.get("configuracoes_tentadas", 1), len(r.get("tomadas", {})))
                         for r in conferidas if r["faixa"] != "aprovada" or r.get("configuracoes_tentadas", 1) > 1],
                        "Todas aprovadas na primeira configuração.")
    conferidas_ = [r for r in falas if "perdas_de_sentido" in por_id.get(r["id"], {})]
    if conferidas_:
        pendentes = []
        for r in conferidas_:
            linha = por_id[r["id"]]
            avaliacoes = linha.get("avaliacao_por_texto", {linha["target_text"]: linha["perdas_de_sentido"]})
            alertas = avaliacoes.get(r["texto"], ["texto final sem avaliação"])
            if alertas:
                pendentes.append((hora(r["inicio"]), r["id"], linha.get("source_text", ""), r["texto"],
                                  ", ".join(alertas)))
        texto += ["## Fidelidade da tradução", "",
                  f"{len(conferidas_) - len(pendentes)} de {len(conferidas_)} falas sem alerta na verificação automática. "
                  "Confira também o sentido no contexto e a interpretação.", ""]
        texto += tabela("Falas para conferir", ["Tempo", "Fala", "Inglês", "Texto dublado", "Alerta"],
                        pendentes, "Nenhuma.")
    if dados.get("texto"):
        t = dados["texto"]
        texto += ["## Desempenho da etapa de texto", "",
                  f"Modo {t['modo']}: {t['modelo']}" + (f" + {t['modelo_maior']} em {t['falas_no_maior']} fala(s)" if t.get("modelo_maior") else "") + ". "
                  f"{t['segundos']} s no total; {t['perguntas']} pergunta(s) novas ao modelo ({t['segundos_do_modelo']} s)"
                  + (f", {t['perguntas_ao_maior']} ao maior ({t['segundos_do_maior']} s)" if t.get("modelo_maior") else "")
                  + ". O que já estava no cache não conta."
                  + (f" Pico de memória do processo: {t['pico_de_memoria_mb']} MB." if "pico_de_memoria_mb" in t else ""), ""]
    medidas = [r for r in falas if "referencia_compativel" in r]
    if medidas:
        fora = [r for r in medidas if not r["referencia_compativel"]]
        intensas = [r for r in medidas if r.get("expressao_solicitada", 0) >= INTENSA]
        texto += ["## Compatibilidade emocional", "",
                  "Fala calma deve sair com a voz natural do personagem; fala intensa, com a voz intensa. "
                  "A variação de tom (em semitons) mostra o quanto a fala sobe e desce: perto de 1 é fala lida, acima de 3 é discussão.", "",
                  f"{len(medidas) - len(fora)} de {len(medidas)} falas com a referência que a emoção pede. "
                  f"{len(intensas)} falas intensas.", ""]
        texto += tabela("Falas intensas, e falas com a referência trocada",
                        ["Tempo", "Fala", "Texto", "Intensidade", "Referência", "Combina", "Variação de tom", "Do ator"],
                        [(hora(r["inicio"]), r["id"], r["texto"], f"{r.get('expressao_solicitada', 0):.2f}".replace(".", ","),
                          r.get("referencia_da_tomada") or "", "sim" if r["referencia_compativel"] else "não",
                          f"{r.get('entonacao_st', 0):.1f}".replace(".", ","),
                          f"{r['entonacao_do_ator_st']:.1f}".replace(".", ",") if "entonacao_do_ator_st" in r else "")
                         for r in medidas if r in intensas or r in fora], "Nenhuma fala intensa no trecho.")
    if dados.get("alinhamento"):
        al = dados["alinhamento"]

        def seg(v):
            return f"{v:.2f}".replace(".", ",")
        texto += ["## Alinhamento pelas palavras do original", "",
                  "O reconhecedor ouve o áudio original e marca o tempo de cada palavra. A fala cujo horário não bate com o que foi dito "
                  "volta para o lugar; a legenda com duas intervenções do mesmo personagem e outro falando no meio vira duas falas.", "",
                  f"{len(al['divididas'])} fala(s) dividida(s) por interrupção; {len(al['movidas'])} com o horário corrigido.", ""]
        texto += tabela("Falas divididas", ["Fala original", "Partes", "Quem fala no meio"],
                        [(d["pai"], " · ".join(f"{p[0]} «{p[1]}» em {hora(p[2])}" for p in d["partes"]), ", ".join(d["no_meio"]))
                         for d in al["divididas"]], "Nenhuma.")
        texto += tabela("Horários corrigidos", ["Fala", "Início do Dub", "Início ouvido", "Diferença"],
                        [(m["id"], hora(m["antes"][0]), hora(m["depois"][0]), seg(m["depois"][0] - m["antes"][0]) + " s")
                         for m in al["movidas"]], "Nenhum.")
    if dados.get("prova_das_vozes"):
        pv = dados["prova_das_vozes"]
        texto += ["## Prova das vozes de referência", "",
                  "Antes da dublagem, cada voz de referência fala três frases de prova e o reconhecedor confere. "
                  f"A que fica abaixo de {round(100 * APTA)}% faz o modelo falar embolado e é trocada pela melhor do mesmo personagem.", ""]
        texto += tabela("Nota de cada referência", ["Referência", "Entendido nas frases de prova", "Situação"],
                        [(Path(arq).name, f"{round(100 * n)}%",
                          "reprovada" if n < APTA else "aprovada") for arq, n in sorted(pv["notas"].items())], "Nenhuma.")
        texto += tabela("Trocas", ["Personagem", "Estilo", "Reprovada", "Usada no lugar"],
                        [(p_, e_, Path(d_).name, Path(u_).name) for p_, e_, d_, u_ in pv["trocas"]], "Nenhuma troca.")
    com_identidade = [r for r in falas if "identidade_vocal" in r]
    if com_identidade:
        por_personagem = {}
        for r in com_identidade:
            por_personagem.setdefault(r["personagem"], []).append(r["identidade_vocal"])
        texto += ["## Identidade vocal", "",
                  "Semelhança entre a voz de cada fala dublada e a voz central do personagem (a referência natural dele), "
                  "pelo vetor de locutor do modelo. Acima de 0,60 costuma ser a mesma pessoa; abaixo de 0,45 parece outra.", ""]
        texto += tabela("Por personagem", ["Personagem", "Falas", "Média", "Menor"],
                        [(p_, len(v), f"{np.mean(v):.2f}".replace(".", ","), f"{min(v):.2f}".replace(".", ","))
                         for p_, v in sorted(por_personagem.items())], "Nenhuma.")
        pares_ = [(r["identidade_vocal"], r["identidade_vocal_final"]) for r in com_identidade if "identidade_vocal_final" in r]
        if pares_:
            texto += [f"Nas {len(pares_)} falas com ajuste de timbre, a semelhança média foi de "
                      f"{np.mean([a_ for a_, _ in pares_]):.2f} na tomada para {np.mean([b_ for _, b_ in pares_]):.2f} depois do ajuste "
                      f"({sum(1 for a_, b_ in pares_ if b_ > a_ + .005)} subiram, {sum(1 for a_, b_ in pares_ if b_ < a_ - .005)} caíram).".replace(".", ",", 2).replace(",,", "."), ""]
        estritas_ = [r for r in falas if r.get("audio") and r.get("ouvido") is not None]
        if estritas_:
            import alinhamento as al_
            iguais_ = sum(1 for r in estritas_ if al_.fichas(r.get("texto_para_a_voz") or r["texto"]) == al_.fichas(r["ouvido"]))
            texto += [f"Reconhecimento estrito: em {iguais_} de {len(estritas_)} falas o reconhecedor ouviu exatamente as palavras "
                      "entregues à voz. A nota tolerante aceita uma letra de diferença (\"malvado\" por \"malvada\").", ""]
        texto += tabela("Falas em que a voz se afasta do personagem (abaixo de 0,45)",
                        ["Tempo", "Fala", "Personagem", "Texto", "Semelhança", "Referência"],
                        [(hora(r["inicio"]), r["id"], r["personagem"], r["texto"], f"{r['identidade_vocal']:.2f}".replace(".", ","),
                          r.get("referencia_da_tomada") or "") for r in com_identidade if r["identidade_vocal"] < .45], "Nenhuma.")
    if dados.get("rodada_anterior"):
        ra = dados["rodada_anterior"]["falas"]
        def pct(v):
            return "" if v is None else f"{round(100 * v)}%"
        melhores_ = sum(1 for c in ra if (c["palavras"] or 0) > (c["palavras_antes"] or 0) + .005)
        piores_ = sum(1 for c in ra if (c["palavras"] or 0) < (c["palavras_antes"] or 0) - .005)
        texto += [f"## Comparação com a rodada anterior ({dados['rodada_anterior']['pasta']})", "",
                  f"{len(ra)} falas em comum. Reconhecimento: {melhores_} melhoraram, {piores_} pioraram. "
                  f"{sum(1 for c in ra if c['texto'] != c['texto_antes'])} mudaram de texto e "
                  f"{sum(1 for c in ra if c['referencia'] != c['referencia_antes'])} de voz de referência. "
                  "Os números não dizem qual soa melhor: ouça as duas no mesmo ponto.", ""]
        texto += tabela("Falas que mudaram", ["Tempo", "Fala", "Texto antes", "Texto agora", "Entendido", "Referência"],
                        [(hora(c["inicio"]), c["id"], c["texto_antes"] or "", c["texto"] or "",
                          f"{pct(c['palavras_antes'])} → {pct(c['palavras'])}",
                          f"{c['referencia_antes'] or ''} → {c['referencia'] or ''}" if c["referencia"] != c["referencia_antes"] else "igual")
                         for c in ra if c["texto"] != c["texto_antes"] or c["referencia"] != c["referencia_antes"]
                         or abs((c["palavras"] or 0) - (c["palavras_antes"] or 0)) > .005], "Nenhuma.")
    if dados.get("comparacao"):
        cobertas = dados["comparacao"]["falas"]
        notas_ = [c["semelhanca"] for c in cobertas if c["semelhanca"] is not None]
        texto += [f"## Comparação com a referência ({dados['comparacao']['arquivo']})", "",
                  "O texto da referência foi tirado do áudio dela por reconhecimento de fala, então pode ter erro de transcrição. "
                  "A semelhança compara só as palavras; não mede voz nem emoção. Serve para ver onde o texto da rodada se afastou.", "",
                  f"{len(cobertas)} falas cobertas pela referência; semelhança média do texto: "
                  f"{round(100 * float(np.mean(notas_))) if notas_ else 0}%. "
                  f"{sum(1 for n in notas_ if n >= .99)} iguais.", ""]
        texto += tabela("Texto da referência e texto da rodada", ["Tempo", "Fala", "Referência", "Rodada", "Semelhança"],
                        [(hora(c["inicio"]), c["id"], c["referencia"] or "(sem fala)", c["rodada"],
                          f"{round(100 * c['semelhanca'])}%" if c["semelhanca"] is not None else "") for c in cobertas], "Nenhuma.")
    janelas = dados.get("janelas_refeitas") or {}
    if janelas:
        ms = lambda v: f"{round(1000 * v)} ms" if v else "—"  # noqa: E731
        texto += ["## Sincronia adaptativa", "",
                  "Depois da primeira passada, as janelas foram refeitas com a duração medida de cada fala. "
                  f"Atraso acumulado no fim do trecho: {dados.get('atraso_acumulado_ms', 0)} ms.", ""]
        texto += tabela("Falas que ganharam tempo", ["Fala", "Começa antes do ator", "Usa o silêncio depois",
                                                       "Empurra a seguinte", "Começa atrasada pela anterior", "Ainda falta"],
                        [(i, ms(j["antes"]), ms(j["depois"]), ms(j["empurra"]), ms(j["atraso"]), ms(j["falta"]))
                         for i, j in janelas.items()], "Nenhuma.")
    por_cima = dados.get("conflitos_de_voz")
    if por_cima is not None:
        texto += tabela("Vozes que se sobrepõem de verdade", ["Fala", "Ainda soa quando a seguinte começa"],
                        [(i, f"{v:.2f} s".replace(".", ",")) for i, v in por_cima.items()],
                        "Nenhuma: onde uma fala passa da janela, ela termina antes de a seguinte começar a soar.")
    texto += tabela("Por que cada versão do texto ficou ou não", ["Fala", "Texto", "O que houve"],
                    [(r["id"], t["texto"], t["motivo"]) for r in falas for t in r.get("textos_tentados", [])],
                    "Todas as falas ficaram com o primeiro texto.")
    texto += tabela("Falas encurtadas", ["Tempo", "Fala", "Texto do roteiro", "Texto dublado"],
                    [(hora(r["inicio"]), r["id"], r["texto_original"], r["texto"]) for r in falas if "texto_original" in r],
                    "Nenhuma.")
    texto += tabela("Acelerações", ["Tempo", "Fala", "Velocidade", "Texto"],
                    [(hora(r["inicio"]), r["id"], f"{r['taxa']:.2f}×".replace(".", ","), r["texto"])
                     for r in falas if r.get("taxa", 1) > 1.005], "Nenhuma fala acelerada.")
    texto += tabela("Referências de voz por personagem", ["Personagem", "Estilo", "Gravação"],
                    [(c, e, v) for c, perfil in sorted(vozes.items())
                     for e, v in sorted((perfil if isinstance(perfil, dict) else {"natural": perfil}).items())], "Nenhuma.")
    texto += tabela("Referência e guia de cada fala", ["Tempo", "Fala", "Personagem", "Intensidade", "Referência", "Guiada pelo ator", "Tomada"],
                    [(hora(r["inicio"]), r["id"], r["personagem"], r.get("expressao_solicitada", ""),
                      r.get("referencia") or r.get("referencia_estilo", ""), "sim" if r.get("entonacao_guiada") else "não",
                      r.get("tomada", "")) for r in falas], "Nenhuma.")
    falhas = []
    for r in relatorio:
        for a in r["avisos"]:
            if any(t in a for t in ("Não coube", "Conflito", "para não entrar", "O reconhecedor ouviu", "Tom instável", "recusada",
                                    "Excede", "Nenhuma tomada", "Janela sobreposta", "Timbre mantido")):
                falhas.append((hora(r["inicio"]), r["id"], "sem dublagem" if not r["audio"] else "dublada", a))
    texto += tabela("Falhas e pontos para revisar", ["Tempo", "Fala", "Situação", "O que houve"], falhas, "Nenhuma.")
    curtas = [(hora(r["inicio"]), r["id"], r["texto"], r.get("ouvido", ""), r.get("palavras", ""))
              for r in falas if len(r["texto"].split()) <= 2 and r.get("palavras", 1) < 1]
    texto += tabela("Falas curtas que o reconhecedor não entendeu por inteiro", ["Tempo", "Fala", "Texto", "Ouviu", "Nota"],
                    curtas, "Nenhuma.")
    Path(destino).write_text("\n".join(texto), encoding="utf-8")


def comparar_com_referencia(palavras, relatorio, deslocamento=0., duracao=None):
    """Põe o texto de uma dublagem de referência ao lado do texto da rodada, fala por fala.

    `palavras`: [(início, fim, palavra)] reconhecidas na referência, no tempo dela.
    `deslocamento`: quantos segundos somar ao tempo da referência para chegar ao tempo do
    vídeo. `duracao`: até que segundo da referência ela mostra a mesma cena.
    Devolve [dict(id, inicio, referencia, rodada, semelhanca)] só das falas que a referência cobre.
    """
    marcas = [((i + f) / 2 + deslocamento, p) for i, f, p in palavras if duracao is None or f <= duracao]
    falas = sorted((r for r in relatorio if r["audio"]), key=lambda r: r["inicio"])
    if not marcas or not falas:
        return []
    fim_da_referencia = max(t for t, _ in marcas)
    saida = []
    for k, r in enumerate(falas):
        de = r["inicio"] - .25 if k else float("-inf")
        ate = falas[k + 1]["inicio"] - .25 if k + 1 < len(falas) else float("inf")
        if r["inicio"] > fim_da_referencia + .5:
            break
        dito = " ".join(p for t, p in marcas if de <= t < ate)
        saida.append(dict(id=r["id"], inicio=r["inicio"], referencia=dito, rodada=r["texto"],
                          semelhanca=round(conferir.nota(dito, r["texto"]), 2) if dito else None))
    return saida


# Frases de prova: curtas, neutras e com sons variados do português.
FRASES_DE_PROVA = ("Tá tudo bem por aqui?", "Eu não sei o que dizer.", "Vamos embora agora mesmo.")
# Abaixo desta nota média nas frases de prova, a referência não serve para clonar a voz.
APTA = .6


def provar_referencias(mapa, provar):
    """Testa cada voz de referência antes de usar e troca a que não serve pela melhor do personagem.

    Uma referência pode ser a voz certa e ainda assim fazer o modelo falar embolado: a do Jason
    em conversa normal aprovava 16% das tomadas, a de grito 50% ou mais. Sem a prova, o
    programa passava a cena inteira tentando a ruim e caindo na outra, e o personagem mudava
    de voz de uma fala para a outra.

    `provar(arquivo)` devolve a nota média (0 a 1) das frases de prova faladas com aquela
    referência. A referência abaixo de APTA é trocada pela mais bem avaliada do mesmo
    personagem, se essa passar; o personagem fica então com uma voz só, e a emoção vem da
    intensidade da fala. Devolve (notas por arquivo, trocas [(personagem, estilo, de, para)]).
    """
    notas, trocas = {}, []
    for personagem, perfil in mapa.items():
        if not isinstance(perfil, dict):
            continue
        for arquivo in dict.fromkeys(perfil.values()):
            notas[arquivo] = round(float(provar(arquivo)), 2)
        # No empate, fica a natural: é a voz central do personagem.
        melhor = max(perfil.values(), key=lambda arq: (notas[arq], arq == perfil.get("natural")))
        if notas[melhor] < APTA:
            continue
        for estilo, arquivo in list(perfil.items()):
            if notas[arquivo] < APTA and arquivo != melhor:
                perfil[estilo] = melhor
                trocas.append((personagem, estilo, arquivo, melhor))
    return notas, trocas


def prova_das_vozes(a, mapa, raiz, pasta):
    """Roda a prova com o motor de voz e o reconhecedor de verdade. `raiz`: a pasta do vozes.json."""
    if not conferencia(a) or a.sem_prova or not a.modelo_onnx:
        return {}, []
    import neural_onnx
    from cache import ComCache
    voz = neural_onnx.NeuralOnnx(a.modelo_onnx)
    voz = voz if a.sem_cache else ComCache(voz, a.cache or pasta.with_name("cache-de-tomadas"))
    ouvinte = conferir.Conferente(conferencia(a))
    (raiz / "prova").mkdir(parents=True, exist_ok=True)

    def provar(arquivo):
        notas = []
        for n, frase in enumerate(FRASES_DE_PROVA):
            x = voz.gerar(frase, str(raiz / arquivo), .5, raiz / "prova" / f"{Path(arquivo).stem}_{n}.wav", 100 + n)
            notas.append(conferir.analisar(frase, ouvinte.ouvir(x))[0])
        return float(np.mean(notas))
    provas, trocas = provar_referencias(mapa, provar)
    for personagem, estilo, de, para in trocas:
        print(f"Voz de referência reprovada: {personagem} ({estilo}) usa {Path(para).name} no lugar de {Path(de).name}.")
    del voz, ouvinte
    gc.collect()
    return provas, trocas


def identidade_das_falas(relatorio, pasta, mapa_de_vozes, raiz, identidade):
    """Quanto a voz de cada fala dublada se parece com a voz central do personagem (0 a 1).

    A voz central é a referência natural dele. Semelhança de vetores de locutor: acima de
    0,6 costuma ser a mesma pessoa; abaixo de 0,45, parece outra.
    """
    centro = {}
    for r in relatorio:
        perfil = mapa_de_vozes.get(r.get("personagem"))
        arquivo = perfil.get("natural") if isinstance(perfil, dict) else perfil
        tomada = pasta / "trechos" / f"{r.get('tomada')}.wav"
        if not r.get("audio") or not arquivo or not tomada.is_file():
            continue
        if arquivo not in centro:
            centro[arquivo] = identidade(ler(raiz / arquivo))
        x = ler(tomada)
        if len(x) < .25 * SR:
            continue
        def parecida(som):
            v, c = identidade(som), centro[arquivo]
            return round(float(np.dot(v, c) / (np.linalg.norm(v) * np.linalg.norm(c) + 1e-9)), 2)
        r["identidade_vocal"] = parecida(x)
        # A mesma medida na fala já encaixada e com o timbre ajustado, como vai para a mixagem.
        final = pasta / "trechos" / f"{r['id']}_depois.wav"
        if final.is_file() and len(ler(final)) >= .25 * SR:
            r["identidade_vocal_final"] = parecida(ler(final))


def comparar_com_anterior(relatorio, anterior):
    """Fala por fala, o que mudou desde a rodada anterior: texto, reconhecimento, voz."""
    antes = {r["id"]: r for r in anterior}
    saida = []
    for r in relatorio:
        v = antes.get(r["id"])
        if not v:
            continue
        saida.append(dict(
            id=r["id"], inicio=r["inicio"], texto_antes=v.get("texto"), texto=r.get("texto"),
            palavras_antes=v.get("palavras"), palavras=r.get("palavras"),
            referencia_antes=v.get("referencia_da_tomada"), referencia=r.get("referencia_da_tomada"),
            taxa_antes=v.get("taxa"), taxa=r.get("taxa"),
            identidade_antes=v.get("identidade_vocal"), identidade=r.get("identidade_vocal")))
    return saida


def timbre_disponivel(a):
    """Aproximar a voz da original é o padrão. Sem as dependências, segue sem."""
    if a.sem_timbre:
        return False
    try:
        import parselmouth, scipy  # noqa: F401
    except ImportError:
        print("Aviso: sem requirements-timbre.txt, a voz não é aproximada da original.")
        return False
    return True


def conferencia(a):
    """Pasta do reconhecedor, se ele estiver instalado e não tiver sido dispensado."""
    if a.sem_conferencia:
        return None
    pasta = a.reconhecedor or Path(a.modelo_onnx).parent / "whisper-small"
    pronto = all((pasta / n).is_file() for n in conferir.ARQUIVOS)
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        pronto = False
    if not pronto:
        if a.reconhecedor:
            raise ValueError(f"Reconhecedor ausente em {pasta}, ou falta requirements-conferencia.txt.")
        print("Aviso: sem o reconhecedor, as palavras das tomadas não são conferidas. "
              "Instale requirements-conferencia.txt e rode: python completo.py --baixar-modelo")
        return None
    return pasta


def rodar(a):
    if not a.vozes_do_dub or a.modelo_onnx:
        import neural_onnx  # só aqui: o modo com as vozes do Dub não precisa do motor de voz
    projeto, meta, falas, nomes = ler_projeto(a.projeto)
    pasta = a.saida.resolve()
    if pasta.is_relative_to(projeto):
        raise ValueError("Escolha uma pasta de saída fora do projeto do Dub.")
    fundo = projeto / (meta.get("background_path") or "")
    guia = projeto / (meta.get("voice_path") or "")
    if not (meta.get("separated") and fundo.is_file() and guia.is_file()):
        raise ValueError("O projeto não tem a voz separada do fundo. Rode o Dub no nível médio ou alto.")

    trocas, mudancas, recusas_de_texto, desempenho = {}, {}, {}, {}
    provas, trocas_de_voz, alinhadas = {}, [], {}
    if getattr(a, "seguir_melodia", False) and a.sem_timbre:
        raise ValueError("--seguir-melodia exige o ajuste de timbre.")
    if a.roteiro and a.direcao:
        raise ValueError("Escolha --roteiro ou --direcao.")
    if a.roteiro:
        # Roteiro já revisado. As vozes ficam ao lado dele, de uma execução anterior.
        linhas = json_ler(a.roteiro.resolve())
        vozes = a.roteiro.resolve().parent / "vozes.json"
        if not vozes.is_file():
            raise ValueError(f"Falta vozes.json ao lado de {a.roteiro}. Gere os dois com --revisar.")
        # O roteiro pronto também passa pela prova das vozes: o mapa provado fica ao lado do original.
        mapa_ = json_ler(vozes)
        provas, trocas_de_voz = prova_das_vozes(a, mapa_, vozes.parent, pasta)
        if trocas_de_voz:
            vozes = vozes.with_name("vozes.provadas.json")
            json_gravar(vozes, mapa_)
        avisos_voz = []
    else:
        preparo = pasta.with_name(pasta.name + ".roteiro") if not a.revisar else pasta
        if preparo.exists():
            raise ValueError(f"A pasta {preparo} já existe. Use um nome novo.")
        original = np.frombuffer(ff("-i", guia, "-ar", SR, "-ac", 1, "-f", "f32le", "-"), "<f4")
        # Os WAVs do cache já foram sintetizados com o elenco anterior às correções.
        # Não atribua a gravação de um personagem ao novo dono da fala.
        referencias_dub = montar_roteiro(projeto, [dict(f) for f in falas], nomes)
        cadastro = json_ler(projeto / "characters.json") if (projeto / "characters.json").is_file() else []
        elenco = {nomes[c["character_id"]]: c for c in cadastro}
        if conferencia(a) and not a.sem_alinhamento:
            # O horário de cada fala é conferido com as palavras ouvidas no original.
            import alinhamento
            guardado = None if a.sem_cache else (a.cache or pasta.with_name("cache-de-tomadas")) / \
                f"palavras-{hashlib.sha256(original[::97].tobytes()).hexdigest()[:16]}.json"
            if guardado and guardado.is_file():
                ouvidas = [tuple(p) for p in json_ler(guardado)]
            else:
                ouvinte_ = conferir.Conferente(conferencia(a))
                ouvidas = ouvinte_.transcrever(original, idioma=a.idioma_original, feixe=5)
                del ouvinte_
                gc.collect()
                if guardado:
                    guardado.parent.mkdir(parents=True, exist_ok=True)
                    json_gravar(guardado, ouvidas)
            falas, movidas_, divididas_ = alinhamento.alinhar(falas, ouvidas)
            mexidas_ = {m["id"] for m in movidas_} | {p[0] for d in divididas_ for p in d["partes"]}
            alinhamento.ajustar_ao_som(falas, mexidas_, original, SR)
            por_id_ = {f["segment_id"]: f for f in falas}
            for m in movidas_:
                m["depois"] = (por_id_[m["id"]]["start"], por_id_[m["id"]]["end"])
            for d in divididas_:
                d["partes"] = [(i, t, por_id_[i]["start"], por_id_[i]["end"]) for i, t, _, _ in d["partes"]]
            alinhadas = dict(movidas=movidas_, divididas=divididas_)
            for d in divididas_:
                print(f"Fala interrompida dividida: {d['pai']} → " + " + ".join(p[0] for p in d["partes"]) +
                      f", com {', '.join(d['no_meio'])} no meio.")
            if movidas_:
                print(f"Horário corrigido pelas palavras do original: {len(movidas_)} fala(s).")
        identidade = None
        if not a.vozes_do_dub:
            if not modelo_pronto(a.modelo_onnx):
                raise ValueError(f"Modelo de voz ausente em {a.modelo_onnx}. Rode: python completo.py --baixar-modelo")
            identidade = neural_onnx.NeuralOnnx(a.modelo_onnx).identidade
            # Antes de tudo: a fala com a voz de outro personagem muda de dono.
            trocas = revisar_personagens(falas, nomes, original, identidade)
            for i, antigo in trocas.items():
                print(f"Personagem corrigido pela voz: {i} era de {antigo}.")
        ecos = eco_de_ordem(falas, nomes)
        for i, antigo in ecos.items():
            print(f"Personagem corrigido pelo diálogo: {i} era de {antigo}.")
        trocas.update(ecos)
        generos = {c["character_id"]: c.get("gender") for c in cadastro}
        citados = reacao_do_citado(falas, nomes, generos)
        for i, antigo in citados.items():
            print(f"Personagem corrigido pelo diálogo: {i} era de {antigo}.")
        trocas.update(citados)
        import copy
        if a.direcao:
            from direcao import aplicar
            falas = aplicar(falas, nomes, json_ler(a.direcao), len(original) / SR)
        from interpretacao import refinar_entradas
        # Carrega o reconhecedor apenas se houver uma entrada ambígua.
        reconhecedor = None

        def ouvir_ingles(x):
            nonlocal reconhecedor
            if reconhecedor is None:
                local = conferencia(a)
                reconhecedor = conferir.Conferente(local) if local else False
            return reconhecedor.ouvir(x, idioma="en") if reconhecedor else ""

        refinar_entradas(falas, original, ouvir_ingles)
        reconhecedor = None
        # As referências de voz saem das falas como o Dub as cortou; o roteiro, das frases inteiras.
        misturadas = sobreposicoes_originais(falas)
        for f in falas:
            if f["segment_id"] in misturadas:
                f["overlapped"] = True
        falas_do_dub = copy.deepcopy(falas)
        juntadas = juntar_frases(falas)
        if juntadas:
            print(f"Frases partidas juntadas: {juntadas} fala(s) a menos.")
        medida = expressoes(falas, original)
        if a.modelo_texto:
            import adaptar
            # O modelo de texto grande ocupa quase toda a memória de um computador de 8 GB:
            # o de voz sai antes e volta depois.
            if identidade is not None:
                identidade = None
                gc.collect()
            adaptador = adaptar.Adaptador(a.modelo_texto, None if a.sem_cache else
                                          (a.cache or pasta.with_name("cache-de-tomadas")) / "texto.json",
                                          modo=a.traducao, camadas_gpu=a.gpu_texto)
            print(f"Modelo de texto: {a.modelo_texto.name}, tradução por {'intenção' if adaptador.modo == 'intencao' else 'revisão do rascunho'}.")
            (a.cache or pasta.with_name("cache-de-tomadas")).mkdir(parents=True, exist_ok=True)
            ritmo_da_voz = {}
            if not a.sem_cache:
                from cache import Melhores
                guardadas_ = Melhores((a.cache or pasta.with_name("cache-de-tomadas")) / "melhores")
                for rodada in a.anteriores or []:
                    guardadas_.importar_rodada(rodada)
                ritmo_da_voz = guardadas_.ritmos(adaptar.silabas)
                if ritmo_da_voz:
                    print("Ritmo medido da voz (sílabas/s): " +
                          ", ".join(f"{p} {v:.1f}" for p, v in sorted(ritmo_da_voz.items())))
            maior = None
            if a.modelo_texto_maior:
                maior = adaptar.Adaptador(a.modelo_texto_maior, adaptador.guardar, modo="intencao", camadas_gpu=a.gpu_texto)
                print(f"Modelo maior: {a.modelo_texto_maior.name}, " +
                      ("em todas as falas." if a.maior_em == "todas" else "só nas falas problemáticas e nas intensas."))
            import time
            inicio_do_texto = time.time()
            mudancas, recusas_de_texto, refeitas = revisar_traducao(
                falas, nomes, generos, medida, adaptador, a.de, a.ate, ritmo_da_voz,
                maior=maior, maior_em=a.maior_em, regras=not a.sem_encurtar)
            desempenho = dict(
                modo="máxima" if maior and a.maior_em == "todas" else "equilibrado" if maior else
                     ("máxima" if adaptador.modo == "intencao" else "econômico"),
                modelo=a.modelo_texto.name, modelo_maior=a.modelo_texto_maior.name if maior else None,
                segundos=round(time.time() - inicio_do_texto), falas_no_maior=len(refeitas),
                perguntas=adaptador.perguntas, segundos_do_modelo=round(adaptador.segundos),
                perguntas_ao_maior=maior.perguntas if maior else 0, segundos_do_maior=round(maior.segundos) if maior else 0)
            try:
                import resource
                desempenho["pico_de_memoria_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
            except ImportError:  # Windows
                pass
            adaptador.fechar()
            del adaptador, maior  # libera a memória antes de carregar o modelo de voz
            gc.collect()
            if not a.vozes_do_dub:
                identidade = neural_onnx.NeuralOnnx(a.modelo_onnx).identidade
            print(f"Tradução revisada: {len(mudancas)} fala(s) mudaram.")
        linhas = montar_roteiro(projeto, falas, nomes, a.de, a.ate)
        if not linhas:
            raise ValueError("Nenhuma fala para dublar nesse trecho.")
        preparo.mkdir(parents=True)
        # A voz de cada personagem sai de todas as falas dele, não só do trecho pedido.
        emergencias = set()
        mapa, avisos_voz = montar_referencias(referencias_dub, preparo / "vozes", elenco, emergencias)
        if not a.vozes_do_dub:
            # Padrão, como na V4: a voz clonada é a do próprio personagem no vídeo.
            mapa, extras, recusadas = referencias_originais(
                falas_do_dub, nomes, original, preparo / "vozes", mapa, identidade, expressoes(falas_do_dub, original),
                tons_relativos(falas_do_dub, original))
            tons = tons_relativos(falas, original)
            avisos_voz = extras + [aviso for aviso in avisos_voz
                                   if isinstance(mapa.get(aviso.split(" ", 1)[0]), str)]
            bloqueios = {f["segment_id"] for f in falas_do_dub
                         if f.get("overlapped") or f.get("voz_ambigua") or
                         (not f.get("reviewed") and f.get("speaker_status") in ("unknown", "uncertain")
                          and not (f.get("character_id") and f.get("guia_confirmada_para") == f["character_id"]))}
            bloqueios.update(recusadas)
            provas, trocas_de_voz = prova_das_vozes(a, mapa, preparo, pasta)
            for l in linhas:
                # Com a voz clonada, a voz do Dub não entra de reserva: trocaria de voz no meio da cena.
                l.pop("audio_reserva", None)
                # Não guia a interpretação a fala que parece de outra pessoa ou mistura duas vozes.
                vetadas = [i for i in l.get("segmentos_origem", [l["segment_id"]]) if i in bloqueios]
                if vetadas:
                    l["guia_de_voz"] = False
                    l["guias_recusadas"] = vetadas
                if l["segment_id"] in medida:
                    l["expressao"] = medida[l["segment_id"]]
                # Fala calma: referência normal e nenhum exemplo em inglês, para não trazer
                # sotaque. Fala intensa: referência emocional e a fala do ator como guia.
                if l.get("direcao") and l["estilo"] != "auto":
                    l["expressao"] = ESTILOS[l["estilo"]]
                    l["guia_so_se_preciso"] = l["estilo"] not in ("tenso", "urgente")
                    continue
                l["estilo"] = estilo_da_fala(l.get("expressao", 0), tons.get(l["segment_id"]))
                if l["segment_id"] in tons:
                    l["tom_relativo_st"] = tons[l["segment_id"]]
                if l["estilo"] in ("natural", "contido"):
                    l["guia_so_se_preciso"] = True
        for l in linhas:
            if l["character_id"] in emergencias and isinstance(mapa.get(l["character_id"]), str):
                l["referencia_emergencial"] = True
        presentes = {l["character_id"] for l in linhas}
        mapa = {c: v for c, v in mapa.items() if c in presentes}
        avisos_voz = [a for a in avisos_voz if a.split(" ", 1)[0] in presentes]
        vozes = preparo / "vozes.json"
        json_gravar(vozes, mapa)
        json_gravar(preparo / "roteiro.json", linhas)
        for aviso in avisos_voz:
            print("Aviso:", aviso)
        if a.revisar:
            print(f"{len(linhas)} falas em {preparo/'roteiro.json'}\n"
                  "Revise o texto (target_text), o personagem (character_id) e, se quiser, o estilo.\n"
                  f"Depois: python completo.py \"{projeto}\" NOVA_PASTA --roteiro \"{preparo/'roteiro.json'}\"")
            return 0
        a.roteiro = preparo / "roteiro.json"

    if a.vozes:
        # Gravações do usuário no lugar das vozes do Dub. Ele responde pela autorização.
        if not a.vozes.is_file():
            raise ValueError(f"Não achei {a.vozes}.")
        vozes, avisos_voz = a.vozes.resolve(), []
    if not modelo_pronto(a.modelo_onnx):
        raise ValueError(f"Modelo de voz ausente em {a.modelo_onnx}. Rode: python completo.py --baixar-modelo")
    guardadas = None if a.sem_cache else (a.cache or pasta.with_name("cache-de-tomadas")) / "melhores"
    if guardadas and a.anteriores:
        from cache import Melhores
        for rodada in a.anteriores:
            print(f"Aproveitadas de {rodada.name}: {Melhores(guardadas).importar_rodada(rodada)} tomada(s).")
    argumentos = dict(
        fonte=a.roteiro, saida=pasta, neural=True, roteiro_revisado=True, roteiro=False, wavs=None, limite=None,
        video=None, guia=guia, vozes=vozes, autorizo_vozes=True, tomadas=a.tomadas,
        seguir_melodia=getattr(a, "seguir_melodia", False),
        ajustar_timbre=timbre_disponivel(a), modelo_onnx=a.modelo_onnx, device="cpu",
        entonacao=a.entonacao or not (a.sem_entonacao or a.vozes_do_dub), aceleracao_maxima=a.aceleracao_maxima,
        cache=None if a.sem_cache else (a.cache or pasta.with_name("cache-de-tomadas")),
        aceleracao_necessaria=max(a.aceleracao_maxima, a.aceleracao_necessaria), melhores=guardadas,
        conferir=conferencia(a), encurtar=not a.sem_encurtar, nunca_descartar=not a.descartar)
    # O modelo que mediu as vozes sai da memória antes de entrar o que sintetiza.
    identidade = None
    gc.collect()
    codigo = executar(SimpleNamespace(**argumentos))
    gc.collect()
    relatorio = json_ler(pasta / "relatorio.json")
    linhas = json_ler(pasta / "roteiro.json")
    if not any(r["audio"] for r in relatorio):
        raise ValueError("Nenhuma fala coube. Veja o painel e revise o roteiro.")
    janelas = {}
    apertadas = [r["id"] for r in relatorio if "passa_da_janela_s" in r or r.get("taxa", 1) > LIMITE + .005]
    if apertadas and not a.sem_replanejar and argumentos.get("cache"):
        # Segunda passada: agora se sabe quanto cada fala dura de verdade. As janelas são
        # refeitas com essa medida e a escolha é repetida; as tomadas voltam do cache.
        janelas = replanejar(linhas, duracoes_medidas(pasta, relatorio), antes=a.antecipar)
        primeira = pasta.with_name(pasta.name + ".passada1")
        if primeira.exists():
            raise ValueError(f"A pasta {primeira} já existe. Use um nome novo.")
        pasta.rename(primeira)
        segundo = pasta.with_name(pasta.name + ".roteiro2")
        segundo.mkdir(parents=True, exist_ok=True)
        json_gravar(segundo / "roteiro.json", linhas)
        print(f"Sincronia: {len(apertadas)} fala(s) não couberam. Janelas refeitas com a duração medida; segunda passada.")
        codigo = executar(SimpleNamespace(**dict(argumentos, fonte=segundo / "roteiro.json")))
        relatorio = json_ler(pasta / "relatorio.json")
        linhas = json_ler(pasta / "roteiro.json")
    video = a.video or (Path(meta["video"]) if meta.get("video") and Path(meta["video"]).is_file() else None)
    final = mixar(pasta, fundo, ler(guia), video, linhas, relatorio)
    dados = resumo(relatorio, avisos_voz)
    por_cima = sobreposicoes_de_voz(pasta, linhas, relatorio)
    dados.update(personagens_corrigidos=sorted(trocas), traducao_revisada=sorted(mudancas),
                 conflitos_de_voz=por_cima, janelas_refeitas=janelas,
                 atraso_acumulado_ms=round(1000 * max(0., linhas[-1]["start"] - linhas[-1].get("inicio_do_ator", linhas[-1]["start"]))))
    if desempenho:
        dados["texto"] = desempenho
    if provas:
        dados["prova_das_vozes"] = dict(notas=provas, trocas=trocas_de_voz)
    if alinhadas:
        dados["alinhamento"] = alinhadas
    if a.modelo_onnx and not a.vozes_do_dub and not a.sem_prova:
        try:
            medidor = neural_onnx.NeuralOnnx(a.modelo_onnx).identidade
            identidade_das_falas(relatorio, pasta, json_ler(vozes), vozes.parent, medidor)
            del medidor
            gc.collect()
            json_gravar(pasta / "relatorio.json", relatorio)
        except (OSError, ValueError, RuntimeError) as err:
            print(f"Identidade vocal não medida: {err}")
    for rodada in (a.anteriores or [])[-1:]:
        if (rodada / "relatorio.json").is_file():
            dados["rodada_anterior"] = dict(pasta=rodada.name, falas=comparar_com_anterior(
                relatorio, json_ler(rodada / "relatorio.json")))
    if a.comparar and conferencia(a):
        ouvinte = conferir.Conferente(conferencia(a))
        trilha = np.frombuffer(ff("-i", a.comparar, "-map", "0:a:0", "-ar", SR, "-ac", 1, "-f", "f32le", "-"), "<f4")
        dados["comparacao"] = dict(arquivo=a.comparar.name, falas=comparar_com_referencia(
            ouvinte.transcrever(trilha), relatorio, a.comparar_deslocamento, a.comparar_duracao))
        del ouvinte
    dados["triagem"] = triagem(relatorio, linhas, por_cima, vozes_externas=bool(a.vozes))
    dados["direcao_manual"] = [l["segment_id"] for l in linhas if l.get("direcao")]
    json_gravar(pasta / "resumo.json", dados)
    relatorio_da_rodada(relatorio, dados, json_ler(vozes), pasta / "relatorio.md", linhas, recusas_de_texto)
    print(f"{dados['dubladas']}/{dados['falas']} falas dubladas, {dados['interpretadas']} interpretadas "
          f"({dados['entonacao_guiada']} seguindo a fala original), {dados['voz_de_reserva']} com a voz de reserva.")
    if dados["pendentes"]:
        print("Sem dublagem:", ", ".join(dados["pendentes"]))
    print("Resultado:", final)
    return codigo


def parser():
    p = argparse.ArgumentParser(description="Do projeto do Dub ao MP4 final, com voz interpretada.")
    p.add_argument("projeto", type=Path, help="Pasta do projeto do Dub (project.json, segments.json)")
    p.add_argument("saida", type=Path, help="Pasta nova para o resultado")
    p.add_argument("--video", type=Path, help="Vídeo de origem, se o do projeto mudou de lugar")
    p.add_argument("--modelo-onnx", type=Path, default=Path(__file__).resolve().parent / "modelos" / "chatterbox")
    p.add_argument("--revisar", action="store_true", help="Só gera roteiro.json e as vozes, para conferir antes")
    p.add_argument("--direcao", type=Path, help="JSON com falas revisadas, antes da tradução")
    p.add_argument("--roteiro", type=Path, help="Roteiro revisado, gerado antes com --revisar")
    p.add_argument("--tomadas", type=int, choices=[1, 2, 3], default=2)
    p.add_argument("--aceleracao-maxima", type=float, default=LIMITE, metavar="X",
                   help="Experimental: até quanto acelerar a fala (padrão 1.08, máximo 1.3)")
    p.add_argument("--modelo-texto", type=Path, metavar="GGUF",
                   help="Opcional: modelo de linguagem local que revisa a tradução com o contexto da cena")
    p.add_argument("--gpu-texto", type=int, default=0, metavar="N",
                   help="Camadas do modelo de texto na placa de vídeo (-1: todas; padrão 0, só processador). "
                        "Exige llama-cpp-python instalado com suporte à placa")
    p.add_argument("--sem-alinhamento", action="store_true",
                   help="Não confere o horário das falas com as palavras ouvidas no áudio original")
    p.add_argument("--idioma-original", default="en", metavar="XX",
                   help="Idioma falado no vídeo, para o alinhamento por palavras (padrão: en)")
    p.add_argument("--sem-prova", action="store_true",
                   help="Não testa as vozes de referência antes de usar")
    p.add_argument("--comparar", type=Path, metavar="VIDEO",
                   help="Dublagem de referência (a primeira trilha de áudio): o relatório põe o texto dela ao lado do da rodada")
    p.add_argument("--comparar-deslocamento", type=float, default=0., metavar="S",
                   help="Segundos a somar ao tempo da referência para chegar ao tempo do vídeo")
    p.add_argument("--comparar-duracao", type=float, metavar="S",
                   help="Até que segundo da referência ela mostra a mesma cena")
    p.add_argument("--modelo-texto-maior", type=Path, metavar="GGUF",
                   help="Opcional: segundo modelo, melhor e mais lento, para refazer as falas em que o "
                        "primeiro perdeu sentido e as falas intensas (modo equilibrado)")
    p.add_argument("--maior-em", choices=["problematicas", "todas"], default="problematicas",
                   help="Em quais falas o modelo maior trabalha (padrão: só nas problemáticas e nas intensas)")
    p.add_argument("--traducao", choices=["intencao", "revisao"],
                   help="Como o modelo de texto trabalha: traduz pela intenção da fala ou só corrige o rascunho. "
                        "Sem escolha: intenção em modelo grande (arquivo de 4,5 GB ou mais), revisão em modelo pequeno")
    p.add_argument("--cache", type=Path, help="Pasta das tomadas guardadas (padrão: cache-de-tomadas ao lado da saída)")
    p.add_argument("--anteriores", type=Path, action="append", metavar="PASTA",
                   help="Pasta de uma rodada já feita: as tomadas escolhidas nela concorrem com as novas")
    p.add_argument("--sem-cache", action="store_true", help="Gerar todas as tomadas de novo")
    p.add_argument("--aceleracao-necessaria", type=float, default=1.15, metavar="X",
                   help="Até quanto acelerar quando nada coube no limite normal (padrão 1.15)")
    p.add_argument("--antecipar", type=float, default=ANTES, metavar="S",
                   help="Na segunda passada, até quantos segundos a fala pode começar antes do ator (padrão 0.2)")
    p.add_argument("--sem-replanejar", action="store_true",
                   help="Não refazer as janelas com a duração medida das falas (segunda passada)")
    p.add_argument("--sem-encurtar", action="store_true",
                   help="Não tentar versões mais curtas do texto quando a fala não cabe")
    p.add_argument("--descartar", action="store_true",
                   help="Deixar sem dublagem a fala que não cabe, em vez de pô-la com o conflito avisado")
    p.add_argument("--entonacao", action="store_true",
                   help="Com --vozes-do-dub: a fala original guia a melodia. Pode trazer sotaque estrangeiro")
    p.add_argument("--sem-entonacao", action="store_true",
                   help="Não usar a fala original de cada linha como guia da interpretação")
    p.add_argument("--vozes", type=Path, help="vozes.json com gravações suas ou autorizadas, no lugar das vozes do Dub")
    p.add_argument("--reconhecedor", type=Path, help="Pasta do reconhecedor (padrão: whisper-small ao lado do modelo de voz)")
    p.add_argument("--sem-conferencia", action="store_true", help="Não conferir as palavras de cada tomada")
    p.add_argument("--vozes-do-dub", action="store_true",
                   help="Usar as vozes sintéticas do Dub em vez de clonar as vozes do vídeo")
    p.add_argument("--seguir-melodia", action="store_true",
                   help="Aproxima suavemente a subida ou descida do tom da voz original")
    p.add_argument("--sem-timbre", action="store_true",
                   help="Não aproximar o tom e a cor da voz dos da fala original")
    p.add_argument("--de", type=float, metavar="S", help="Só as falas a partir deste segundo")
    p.add_argument("--ate", type=float, metavar="S", help="Só as falas até este segundo")
    return p


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["--baixar-modelo"]:
            destino = Path(sys.argv[2]) if len(sys.argv) > 2 else parser().get_default("modelo_onnx")
            novos = baixar_modelo(destino)
            print(f"Modelo pronto em {destino} ({len(novos)} arquivo(s) baixado(s)).")
            ouvinte = destino.parent / "whisper-small"
            novos = baixar_modelo(ouvinte, origem=conferir.ORIGEM, arquivos=conferir.ARQUIVOS)
            print(f"Reconhecedor pronto em {ouvinte} ({len(novos)} arquivo(s) baixado(s)).")
        else:
            sys.exit(rodar(parser().parse_args()))
    except (ValueError, KeyError, RuntimeError, OSError, ImportError) as e:
        sys.exit(f"DubExpress: {e}")
