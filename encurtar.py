"""Versões mais curtas de uma fala em português falado, sem mudar o sentido.

São regras, não um tradutor: trocam formas por suas contrações faladas, tiram
muletas do começo, o sujeito que o verbo já indica e o vocativo do fim. Servem
para a fala que não cabe no tempo do ator. O texto original fica no relatório.
"""
import re

CONTRACOES = [(r"\bestou\b", "tô"), (r"\bestá\b", "tá"), (r"\bestão\b", "tão"), (r"\bestamos\b", "tamos"),
              (r"\bestava\b", "tava"), (r"\bestavam\b", "tavam"), (r"\bpara o\b", "pro"),
              (r"\bpara a\b", "pra"), (r"\bpara\b", "pra"), (r"\buma vez mais\b", "de novo"),
              (r"\bmais uma vez\b", "de novo"), (r"\bneste momento\b", "agora"), (r"\bcom certeza\b", "claro")]
MULETAS = r"^(?:sim|bem|bom|olha|então|ah|oh|ei|é|ok|okay|certo|tá|pois é|sabe)\s*(?:,|\.\.\.)\s+"
# Só verbos em que a pessoa fica clara sem o pronome.
VERBOS = ("tô tá tamos tava disse falei vou vai vamos quero quer sei sabe acho acha tenho tem preciso "
          "precisa posso pode fui foi era sou só já não nunca").split()
SUJEITO = r"^(?:eu|você|nós|a gente)\s+(?=(?:%s)\b)" % "|".join(VERBOS)
VOCATIVOS = r",\s*(?:cara|mano|senhorita|senhor|senhora|moça|moço|amigo|amiga|irmão|querida|querido|meu|rapaz|gente)(?=\s*[.!?…]*$)"
REFORCOS = [(r"\be também\b", "e"), (r"\b(?:muito|realmente|simplesmente|totalmente) (?=\w)", ""),
            (r"\bmesmo(?=\s*[.!?…]*$)", "")]


# Erros comuns de tradução automática que nenhum brasileiro diz.
# "Tá tudo bem" está certo (o sujeito é "tudo"); "tô tudo bem" não existe.
ERROS = [(r"\b(tô|tou|estou|tamos|estamos) tudo bem\b", r"\1 bem")]


def corrigir(texto):
    """Conserta construções erradas que a tradução automática repete. "Tô tudo bem." vira "Tô bem."."""
    for de, para in ERROS:
        texto = re.sub(de, para, texto, flags=re.I)
    return texto


def _trocar(texto, regras):
    for de, para in regras:
        def por(m, para=para):
            # Mantém a maiúscula de quem abria a frase.
            return para.capitalize() if m.group(0)[:1].isupper() and para else para
        texto = re.sub(de, por, texto, flags=re.I)
    return texto


def _arrumar(texto):
    texto = re.sub(r"\s+([,.!?…])", r"\1", re.sub(r"\s{2,}", " ", texto)).strip()
    return texto[:1].upper() + texto[1:]


def versoes(texto):
    """Do menos ao mais encurtado, sem repetir e sem a própria fala. Pode vir vazio."""
    etapas, atual = [], texto.strip()
    atual = _arrumar(_trocar(atual, CONTRACOES))
    etapas.append(atual)
    for _ in range(2):  # "Sim, eu tô bem" → "Eu tô bem" → "Tô bem"
        sem = re.sub(MULETAS, "", atual, flags=re.I)
        # "Sim, cara." não vira "Cara.": a muleta só sai quando sobra uma frase.
        if len(re.findall(r"\w+", sem)) >= 2:
            atual = sem
        atual = _arrumar(re.sub(SUJEITO, "", atual, flags=re.I))
    etapas.append(atual)
    atual = _arrumar(_trocar(re.sub(VOCATIVOS, "", atual, flags=re.I), REFORCOS))
    etapas.append(atual)
    saida = []
    for e in etapas:
        # Precisa sobrar fala e encurtar de verdade.
        if len(re.findall(r"\w+", e)) >= 1 and len(e) <= len(texto.strip()) - 2 and e not in saida:
            saida.append(e)
    return saida
