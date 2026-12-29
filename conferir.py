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
             "ce": "voce", "vc": "voce", "ne": "nao", "num": "nao"}
    return [troca.get(p, p) for p in re.findall(r"[a-z0-9]+", t)]


def parecidas(a, b):
    """Mesma palavra, ou quase: o reconhecedor troca uma letra com frequência."""
    if a == b:
        return True
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    # Distância de edição até 1.
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    curta, longa = sorted((a, b), key=len)
    return any(longa[:i] + longa[i+1:] == curta for i in range(len(longa)))


def nota(esperado, ouvido):
    """Fração das palavras do roteiro encontradas, em ordem, no que foi ouvido."""
    e, o = palavras(esperado), palavras(ouvido)
    if not e:
        return 1.
    achadas, j = 0, 0
    for p in e:
        for k in range(j, len(o)):
            if parecidas(p, o[k]):
                achadas, j = achadas + 1, k + 1
                break
    # Palavras a mais também contam contra: a tomada inventou fala.
    sobra = max(0, len(o) - len(e) - 1) / max(1, len(e))
    return round(max(0., achadas / len(e) - .5 * sobra), 2)


class Conferente:
    def __init__(self, pasta, threads=2):
        from faster_whisper import WhisperModel
        pasta = Path(pasta)
        if not all((pasta / n).is_file() for n in ARQUIVOS):
            raise ValueError(f"Reconhecedor ausente em {pasta}. Rode: python completo.py --baixar-modelo")
        self.modelo = WhisperModel(str(pasta), device="cpu", compute_type="int8", cpu_threads=threads)

    def ouvir(self, x):
        """Texto reconhecido num áudio mono a 24 kHz."""
        dados = ff("-f", "f32le", "-ar", SR, "-ac", 1, "-i", "-", "-ar", 16000, "-f", "f32le", "-",
                   dados=np.asarray(x, "<f4").tobytes())
        audio = np.frombuffer(dados, "<f4")
        if len(audio) < 1600:
            return ""
        # Meio segundo de silêncio em volta: o reconhecedor erra menos no começo e no fim.
        audio = np.concatenate([np.zeros(8000, "f"), audio, np.zeros(8000, "f")])
        trechos, _ = self.modelo.transcribe(audio, language="pt", beam_size=1,
                                            condition_on_previous_text=False, without_timestamps=True)
        return " ".join(t.text.strip() for t in trechos)

    def conferir(self, x, texto):
        ouvido = self.ouvir(x)
        return nota(texto, ouvido), ouvido
