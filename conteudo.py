"""Decisões de conteúdo do DubExpress. Filtra o projeto antes da revisão, síntese e legenda."""
import re

import numpy as np

from motor import SR, rms

CANTO = {"singing", "song", "music", "canto", "musica", "música"}
EFEITO = {"noise", "effect", "sfx", "silence", "breath", "laughter", "sound",
          "non_speech", "nonverbal", "vocalization", "scream", "growl", "efeito"}
FICTICIO = {"fictional", "constructed", "invented", "artificial", "conlang", "ficticio", "fictício", "art"}
INCERTO = {"unknown", "und", "mul", "zxx", "unidentified", "inaudible", "desconhecido", "mixed"}
RUBRICA = re.compile(r"\s*(?:\[[^\]]+\]|\([^)]+\)|<[^>]+>)\s*")


def marca(f):
    """O idioma da requisição é uma expectativa, nunca uma detecção por segmento."""
    tipo = str(f.get("kind", "speech")).lower()
    idioma = str(f.get("language") or f.get("source_lang") or "").lower()
    texto = (f.get("source_text") or "").strip()
    if tipo in CANTO or any(c in texto for c in "♪♫♬🎵🎶"):
        return "preservar", "canto ou música sinalizados"
    if tipo in EFEITO or RUBRICA.fullmatch(texto) or (texto and not any(c.isalpha() or c.isdigit() for c in texto)):
        return "preservar", "efeito ou vocalização"
    if tipo in FICTICIO or idioma in FICTICIO or f.get("fictional_language"):
        return "preservar", "idioma fictício sinalizado"
    if tipo in INCERTO or idioma in INCERTO or tipo not in {"speech", "dialogue", "narration", "fala"}:
        return "revisar", "conteúdo ou idioma incerto"
    if RUBRICA.search(texto) or re.search(r"\b(?:speaking in tongues|fictional language|unintelligible speech)\b", texto, re.I):
        return "revisar", "rubrica misturada à fala"
    if f.get("language_probability") is not None and not .6 <= float(f["language_probability"]) <= 1:
        return "revisar", "idioma sem confiança"


def medir(voz, fundo):
    """Notas sustentadas, estabilidade e relação voz/fundo. Não usa sexo nem altura absoluta."""
    try:
        import parselmouth as pm
    except ImportError:
        return {}
    if len(voz) < SR * .12 or not len(fundo):
        return {}
    hz = pm.Sound(voz, SR).to_pitch(.01, 65, 600).selected_array["frequency"]
    if len(hz) < 2:
        return {}
    passo = np.abs(np.diff(12 * np.log2(np.maximum(1, hz))))
    estavel = (passo < .65) & (hz[1:] > 0)
    bordas = np.flatnonzero(np.diff(np.r_[False, estavel, False]))
    notas = bordas[1::2] - bordas[::2]
    alturas = hz[hz > 0]
    dispersao = np.std(12*np.log2(alturas)) if len(alturas) else 0.
    return dict(nota_ms=int(notas.max(initial=0))*10,
                sustentacao=round(float(notas[notas >= 14].sum()/len(hz)), 3),
                variacao=round(float(dispersao), 2),
                passo=round(float(np.median(passo[estavel])), 3) if estavel.any() else None,
                voz_db=round(float(20*np.log10(rms(voz))), 1),
                fundo_relativo_db=round(float(20*np.log10(rms(fundo)/rms(voz))), 1))


def acustica(m, duracao):
    if not m:
        return None
    if m["voz_db"] < -53:
        return "revisar", "voz isolada fraca ou ausente"
    if duracao < .7 or m["fundo_relativo_db"] < -12 or (duracao < 1.4 and m["fundo_relativo_db"] < 0):
        return None
    longo = m["nota_ms"] >= 600 and m["sustentacao"] >= .48
    # Coros e gravações distantes podem quebrar o contorno em notas curtas.
    musical = (duracao >= 1.4 and m["fundo_relativo_db"] >= 3 and m["passo"] is not None
               and m["passo"] <= .15 and m["nota_ms"] >= 240 and m["sustentacao"] >= .22)
    if longo or musical:
        if m["variacao"] > 4 or m["sustentacao"] < .55 or (duracao < 2 and m["passo"] and m["passo"] > .05):
            return "revisar", "possível mistura de canto e diálogo"
        return "preservar", "provável canto sustentado"
    if duracao >= 2 and m["variacao"] > 8 and m["fundo_relativo_db"] >= 2:
        return "revisar", "fontes vocais possivelmente misturadas"


def _manual(f, regra):
    """Uma liberação parcial exige texto novo e invalida o áudio antigo da frase inteira."""
    chave = f["segment_id"]
    if (not isinstance(regra, dict) or "origem" not in regra or regra["origem"] != f.get("source_text")
            or set(regra) - {"origem", "acao", "inicio", "fim", "fonte", "texto"}):
        raise ValueError(f"{chave}: regra inválida ou transcrição diferente.")
    acao = regra.get("acao")
    if acao not in ("dublar", "preservar", "revisar"):
        raise ValueError(f"{chave}: ação inválida.")
    sobras = []
    if set(regra) - {"origem", "acao"}:
        a, b = regra.get("inicio"), regra.get("fim")
        if (acao != "dublar" or type(a) not in (float, int) or type(b) not in (float, int)
                or not f["start"] <= a < b <= f["end"] or b-a < .2
                or not all(isinstance(regra.get(k), str) and regra[k].strip() for k in ("texto", "fonte"))):
            raise ValueError(f"{chave}: recorte requer início, fim, fonte e texto da fala.")
        sobras = [(i, j) for i, j in ((f["start"], a), (b, f["end"])) if j > i]
        f.update(start=a, end=b, source_text=regra["fonte"], target_text=regra["texto"],
                 pending_audio=True, audio_hash="", alternativas=[], direcao=True, estilo="auto")
    if acao == "dublar":
        f["kind"] = "speech"
    return (acao, "decisão manual"), sobras


def _grupos(falas):
    from adaptar import grupos
    return grupos([dict(nome=f.get("character_id"), source_text=f.get("source_text") or "",
                        start=f["start"], end=f["end"]) for f in falas])


def analisar(falas, voz, fundo, regras=None, idioma="en", detectar=None):
    regras = {} if regras is None else regras
    if not isinstance(regras, dict) or regras.keys() - {f["segment_id"] for f in falas}:
        raise ValueError("Proteção com IDs ausentes no projeto ou formato inválido.")
    decisoes, protegidas, candidatas = [], [], []
    musica_ate = -100.
    # O modelo de idioma deve enxergar várias palavras. Agrupe réplicas curtas
    # próximas, sem usar canto marcado ou trechos decididos pelo revisor.
    idiomas = {}
    if detectar:
        lote = []
        def identificar():
            if sum(b-a for a, b, _ in lote) >= 1.5*SR:
                resultado = detectar(np.concatenate([voz[i:j] for i, j, _ in lote]))
                idiomas.update({k: resultado for _, _, k in lote})
            lote.clear()
        for item in falas:
            i, j = round(item["start"]*SR), round(item["end"]*SR)
            if (marca(item) or item["segment_id"] in regras or item.get("language")
                    or item.get("source_lang") or j > len(voz)+SR//10):
                identificar()
                continue
            if lote and (i-lote[-1][1] > SR or j-lote[0][0] > 6*SR or j-i >= 1.5*SR):
                identificar()
            lote.append((i, j, item["segment_id"]))
            if j-i >= 1.5*SR:
                identificar()
        identificar()
    for fonte in falas:
        f = fonte.copy()
        chave, a, b = f["segment_id"], f["start"], f["end"]
        if not 0 <= a < b or b-a > 90:
            raise ValueError(f"{chave}: intervalo de conteúdo inválido.")
        i, j = round(a*SR), round(b*SR)
        trecho = voz[i:j]
        m = medir(trecho, fundo[i:j])
        regra = marca(f)
        if chave in regras:
            regra, sobras = _manual(f, regras[chave])
            protegidas.extend(sobras)
        elif not regra:
            regra = acustica(m, b-a)
            if (not regra and a-musica_ate <= 2.5 and m and m["fundo_relativo_db"] >= 2
                    and m["passo"] is not None and m["passo"] <= .13 and m["variacao"] >= 4):
                regra = "revisar", "possível continuação musical"
            if (not regra and m and b-a < .65 and m["fundo_relativo_db"] >= 3
                    and f.get("speaker_status") in {"unknown", "uncertain"} and not f.get("reviewed")
                    and (m["variacao"] >= 1.5 and m["passo"] is not None and m["passo"] >= .3
                         or re.fullmatch(r"(?i)(?:a+h+|o+h+|u+h+|h+m+|yeah|wow|hey|huh)[.!? ]*", f.get("source_text") or ""))):
                regra = "revisar", "vocalização curta encoberta pelo fundo"
            lang = f.get("language") or f.get("source_lang")
            if not regra and chave in idiomas:
                lang, prob = idiomas[chave]
                m.update(idioma=lang, confianca=round(prob, 3))
                if prob < .6:
                    regra = "revisar", "idioma sem confiança"
            if not regra and lang and idioma and lang.lower().split("-")[0] != idioma.lower().split("-")[0]:
                regra = "revisar", "idioma diferente do configurado"
        if (not regra or regra[0] == "dublar") and not (f.get("target_text") or "").strip():
            regra = "revisar", "sem tradução"
        acao, motivo = regra or ("dublar", "fala")
        if acao == "dublar":
            candidatas.append(f)
        else:
            protegidas.append((a, b))
            if "canto" in motivo or "musical" in motivo:
                musica_ate = b
        decisoes.append(dict(id=chave, inicio=f["start"], fim=f["end"], acao=acao, motivo=motivo, medidas=m))

    # Uma oração partida pelo transcritor deve ficar inteira no mesmo idioma.
    # Não libere só a metade que precede ou segue uma transição musical.
    for grupo in _grupos(falas):
        if any(decisoes[k]["acao"] != "dublar" for k in grupo):
            for k in grupo:
                item = decisoes[k]
                if item["acao"] == "dublar" and item["id"] not in regras:
                    item.update(acao="revisar", motivo="frase ligada a trecho protegido")
                    protegidas.append((item["inicio"], item["fim"]))

    # Uma voz e um canto simultâneos não podem ser isolados por uma máscara de tempo.
    por_id = {d["id"]: d for d in decisoes}
    while True:
        conflitos = [f for f in candidatas if cruza(f["start"], f["end"], protegidas)]
        if not conflitos:
            break
        for f in conflitos:
            candidatas.remove(f)
            protegidas.append((f["start"], f["end"]))
            item = por_id[f["segment_id"]]
            if item["acao"] == "dublar":
                item.update(acao="revisar", motivo="sobreposição com áudio protegido")
    return candidatas, dict(segmentos=decisoes, proteger=sorted(set(protegidas)),
                            detector_idioma=bool(detectar), acustica=any("nota_ms" in d["medidas"] for d in decisoes))


def cruza(a, b, intervalos):
    return any(a < fim and b > inicio for inicio, fim in intervalos)


def delimitar(linhas, intervalos):
    """A folga e a segunda passada não podem tomar tempo da música."""
    for l in linhas:
        a = l.get("inicio_do_ator", l["start"])
        b = l.get("fim_do_ator", l["end"])
        for i, j in intervalos:
            if a < j and b > i:
                raise ValueError(f"{l['segment_id']}: roteiro invade áudio protegido. Revise a proteção.")
            if i >= b:
                l["end"] = min(l["end"], i)
            if j <= a:
                l["start"] = max(l["start"], j)
        if l["end"] <= l["start"]:
            raise ValueError(f"{l['segment_id']}: janela sem espaço após proteção.")
