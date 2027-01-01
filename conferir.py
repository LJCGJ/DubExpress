"""Confere se a tomada diz o texto pedido. Opcional: pede requirements-conferencia.txt.

O sintetizador às vezes troca, engole ou inventa palavras, sobretudo em falas
curtas. A escolha por tempo e pausas não percebe isso. Aqui um reconhecedor de
fala ouve a tomada e compara com o roteiro. É um filtro, não um juiz: ele
também erra, por isso a nota de corte é baixa e nada é aprovado só por ele.
"""
import re
import unicodedata
from pathlib import Path

import numpy as np

from motor import SR, ff

# Mesma revisão sempre: Systran/faster-whisper-small, convertido para CTranslate2.
REVISAO = "536b0662742c02347bc0e980a01041f333bce120"
ORIGEM = f"https://huggingface.co/Systran/faster-whisper-small/resolve/{REVISAO}/"
ARQUIVOS = {
    "config.json": "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828",
    "tokenizer.json": "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    "vocabulary.txt": "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    "model.bin": "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
}
# Abaixo disto a tomada é recusada. Medido em falas de jogo: tomadas boas ficam
# em 0,8 ou mais; as que trocam palavras, abaixo de 0,5.
CORTE = .6
# A partir disto o reconhecedor ouviu o texto praticamente inteiro.
LIMPA = .85


def palavras(texto):
    """Minúsculas, sem acento nem pontuação. 'Tá' e 'está' contam como a mesma."""
    t = unicodedata.normalize("NFD", texto.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    troca = {"ta": "esta", "to": "estou", "tava": "estava", "pra": "para", "pro": "para",
             "ce": "voce", "vc": "voce", "num": "nao", "tou": "estou", "tamo": "estamos", "vamo": "vamos"}
    # O reconhecedor às vezes escreve a palavra com hífen no meio ("precisa-mos").
    t = re.sub(r"(?<=[a-z])-(?=[a-z])", "", t)
    return [troca.get(p, p) for p in re.findall(r"[a-z0-9]+", t)]


def parecidas(a, b):
    """Mesma palavra, ou quase: o reconhecedor troca uma letra com frequência."""
    if a == b:
        return True
    # A tolerância ortográfica escondia trocas audíveis de nasalização.
    if {a, b} in ({"maes", "mais"}, {"mae", "mai"}, {"pao", "pau"}, {"mao", "mau"}):
        return False
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    # Distância de edição até 1.
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    curta, longa = sorted((a, b), key=len)
    return any(longa[:i] + longa[i+1:] == curta for i in range(len(longa)))


# Palavras que carregam pouco sentido: a falta de uma delas pesa só na média.
LEVES = set("a o as os um uma uns umas de do da dos das em no na nos nas por pelo pela para com e ou que se "
            "me te lhe nos eu tu ele ela voce voces a gente isso isto esse essa este esta ai la aqui "
            "e ja so muito bem ne ah oh eh hein mano cara sim ta esta estou estava".split())
# Trocar ou perder uma destas inverte o sentido.
NEGACOES = set("nao nunca nem sem nada ninguem jamais".split())


def analisar(esperado, ouvido):
    """Compara o roteiro com o que foi ouvido. Devolve (nota, problemas).

    A nota parte da fração das palavras do roteiro achadas, em ordem. Depois:
    - cada palavra a mais, que não está no roteiro, pesa contra (a tomada inventou fala);
    - faltou uma palavra de sentido ("avó" virou "árvore"): a nota não passa de 0,74;
    - sumiu ou apareceu uma negação: a nota não passa de 0,49.
    """
    e, o = palavras(esperado), palavras(ouvido)
    if not e:
        return 1., []
    achadas, usadas, j = [], set(), 0
    for p in e:
        for k in range(j, len(o)):
            if parecidas(p, o[k]):
                achadas.append(p)
                usadas.add(k)
                j = k + 1
                break
    perdidas = list(e)
    for p in achadas:
        perdidas.remove(p)
    a_mais = [o[k] for k in range(len(o)) if k not in usadas]
    # Uma palavra a mais é tolerada só no lugar de uma que faltou: é troca, não invenção.
    inventadas = max(0, len(a_mais) - len(perdidas))
    valor = len(achadas) / len(e) - .5 * inventadas / len(e)
    problemas = []
    essenciais = [p for p in perdidas if p not in LEVES and len(e) >= 3]
    if essenciais:
        valor = min(valor, .74)
        problemas.append("faltou: " + ", ".join(essenciais))
    if inventadas:
        problemas.append("a mais: " + ", ".join(a_mais))
    nega = lambda lista: sum(1 for p in lista if p in NEGACOES)  # noqa: E731
    if nega(e) != nega(o):
        valor = min(valor, .49)
        problemas.append("negação mudou")
    return round(max(0., valor), 2), problemas


def nota(esperado, ouvido):
    return analisar(esperado, ouvido)[0]


class Conferente:
    def __init__(self, pasta, threads=2):
        from faster_whisper import WhisperModel
        pasta = Path(pasta)
        if not all((pasta / n).is_file() for n in ARQUIVOS):
            raise ValueError(f"Reconhecedor ausente em {pasta}. Rode: python completo.py --baixar-modelo")
        self.modelo = WhisperModel(str(pasta), device="cpu", compute_type="int8", cpu_threads=threads)

    def idioma(self, x):
        """Detecção independente do idioma forçado pelo transcritor do Dub."""
        from scipy.signal import resample_poly
        audio = resample_poly(np.asarray(x[:30*SR], "f"), 2, 3)
        # O texto é um gerador preguiçoso. Só usamos a identificação de idioma.
        _, info = self.modelo.transcribe(audio, language=None, beam_size=1, vad_filter=False,
                                         condition_on_previous_text=False)
        return info.language, float(info.language_probability)

    def ouvir(self, x, idioma="pt"):
        """Texto reconhecido num áudio mono a 24 kHz."""
        dados = ff("-f", "f32le", "-ar", SR, "-ac", 1, "-i", "-", "-ar", 16000, "-f", "f32le", "-",
                   dados=np.asarray(x, "<f4").tobytes())
        audio = np.frombuffer(dados, "<f4")
        if len(audio) < 1600:
            return ""
        # Meio segundo de silêncio em volta: o reconhecedor erra menos no começo e no fim.
        audio = np.concatenate([np.zeros(8000, "f"), audio, np.zeros(8000, "f")])
        trechos, _ = self.modelo.transcribe(audio, language=idioma, beam_size=1,
                                            condition_on_previous_text=False, without_timestamps=True)
        return " ".join(t.text.strip() for t in trechos)

    def transcrever(self, x):
        """Palavras reconhecidas num áudio mono a 24 kHz, com o tempo de cada uma: [(início, fim, palavra)]."""
        dados = ff("-f", "f32le", "-ar", SR, "-ac", 1, "-i", "-", "-ar", 16000, "-f", "f32le", "-",
                   dados=np.asarray(x, "<f4").tobytes())
        trechos, _ = self.modelo.transcribe(np.frombuffer(dados, "<f4"), language="pt", beam_size=1,
                                            condition_on_previous_text=False, word_timestamps=True, vad_filter=True)
        return [(float(p.start), float(p.end), p.word.strip()) for t in trechos for p in (t.words or [])]

    def aparar(self, x, texto):
        """Corta o que a tomada diz antes da primeira e depois da última palavra do roteiro.

        O sintetizador às vezes começa com um som que não está no texto ("Tá doce.
        Tudo certo aí?"). Com o horário de cada palavra reconhecida dá para cortar
        só isso. Devolve o áudio (o mesmo, se não havia o que cortar) e os segundos tirados.
        """
        dados = ff("-f", "f32le", "-ar", SR, "-ac", 1, "-i", "-", "-ar", 16000, "-f", "f32le", "-",
                   dados=np.asarray(x, "<f4").tobytes())
        audio = np.frombuffer(dados, "<f4")
        if len(audio) < 1600:
            return x, 0.
        trechos, _ = self.modelo.transcribe(np.concatenate([np.zeros(8000, "f"), audio, np.zeros(8000, "f")]),
                                            language="pt", beam_size=1, condition_on_previous_text=False,
                                            word_timestamps=True)
        ditas = [(palavras(w.word), w.start - .5, w.end - .5) for t in trechos for w in t.words]
        ditas = [(p[0], a, b) for p, a, b in ditas if p]
        esperadas = palavras(texto)
        if len(ditas) < 2 or not esperadas:
            return x, 0.
        primeira = next((k for k, (p, _, _) in enumerate(ditas) if parecidas(p, esperadas[0])), None)
        ultima = next((k for k in range(len(ditas) - 1, -1, -1) if parecidas(ditas[k][0], esperadas[-1])), None)
        ini, fim = 0, len(x)
        if primeira:  # há palavras antes da primeira do roteiro
            ini = max(0, round((ditas[primeira][1] - .04) * SR))
        if ultima is not None and ultima < len(ditas) - 1:
            fim = min(len(x), round((ditas[ultima][2] + .06) * SR))
        if (ini == 0 and fim == len(x)) or fim - ini < .2 * SR:
            return x, 0.
        y = np.array(x[ini:fim], "f")
        n = min(240, len(y) // 4)
        y[:n] *= np.linspace(0, 1, n, dtype="f")
        y[-n:] *= np.linspace(1, 0, n, dtype="f")
        return y, (len(x) - len(y)) / SR

    def conferir(self, x, texto):
        ouvido = self.ouvir(x)
        return nota(texto, ouvido), ouvido
