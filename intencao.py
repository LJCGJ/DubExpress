"""Sinais de risco EN → PT-BR. Uma regra só se aplica à construção que reconhece."""
import re


def normalizar(texto):
    return " ".join(texto.casefold().replace("’", "'").split())


def atos(ingles):
    """Atos de fala que merecem contexto mesmo quando o volume é baixo."""
    en = normalizar(ingles)
    riscos = []
    if re.search(r"\b(?:wanna|want to|shall we|let's) (?:get out of here|leave|go home|head out)\b", en):
        riscos.append("convite")
    if re.fullmatch(r"(?:oh,? )?you(?:'re| are) (?:fuckin[g']? )?dead[.!]*", en) or re.search(
            r"\bi(?:'m gonna| am going to|'ll| will) (?:fucking )?kill you\b", en):
        riscos.append("ameaça")
    if re.fullmatch(r"(?:i said[, ]+)?that's enough[.!]*", en):
        riscos.append("ordem de parar")
    if re.fullmatch(r"(?:i'll drive|i will drive|i'm driving|i am driving)[.!]*", en):
        riscos.append("decisão de dirigir ou ação em curso")
    if en.count("?") >= 2:
        riscos.append("perguntas em sequência")
    if re.search(r"\b(?:check|run) (?:these |the |those )?(?:license )?plates?\b", en):
        riscos.append("verificação de placa")
    return riscos


def alertas(ingles, texto):
    pt = normalizar(texto)
    falhas = []
    for ato in atos(ingles):
        if ato == "convite" and re.search(r"^(?:sai|saia|vá|vai|vaza|suma|some)\b", pt):
            falhas.append("convite virou ordem")
        elif ato == "ameaça" and re.search(r"\b(?:se ferrar|se foder|se danar|se lascar|à merda)\b", pt) \
                and not re.search(r"\b(?:mat\w+|mort\w+|morr\w+)\b", pt):
            falhas.append("ameaça virou insulto")
        elif ato == "ordem de parar" and re.search(r"\b(?:é o suficiente|é suficiente|isso é o bastante)\b", pt):
            falhas.append("conferir se a ordem de parar foi preservada")
        elif ato == "verificação de placa" and re.search(r"(?:^|[?!.] )(?:checar|verificar|ver) placas?\b", pt):
            falhas.append("verificação de placa sem verbo conjugado")
    return falhas
