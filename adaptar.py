"""Revisão da tradução por um modelo de linguagem local, com o contexto da cena. Opcional.

A tradução do Dub é feita fala por fala e perde o que depende do contexto: a frase
partida em duas falas, o gênero de quem ouve, a parte que foi cortada. Aqui um modelo
pequeno (um arquivo GGUF, rodando em CPU) recebe a cena em volta, quem fala, o tempo
disponível e o rascunho do Dub, e devolve o rascunho corrigido e uma versão curta.

Modelo pequeno erra. Por isso nada do que ele escreve é aceito sem passar pelas
checagens de `aceitavel`; quando reprova, vale o rascunho. Pede requirements-texto.txt.
"""
import hashlib
import json
from pathlib import Path
import re

SISTEMA = """Você adapta diálogos de jogos para dublagem em português do Brasil.
Para cada fala você recebe a cena, a fala em inglês e um rascunho de tradução. Devolva:
- "intencao": em duas ou três palavras, o que o personagem quer com a fala (ameaçar, provocar, dar uma ordem, debochar, acalmar, perguntar por preocupação...).
- "normal": o que um brasileiro diria nessa situação, com essa intenção. Se o rascunho já serve, repita-o sem mudar.
- "curta": o mesmo sentido e a mesma intenção com menos sílabas, para caber em pouco tempo.
Regras:
1. Traduza a intenção, não as palavras. Uma provocação continua provocação; uma ordem continua ordem, firme.
2. Português brasileiro falado e neutro: "tá", "tô", "pra", "a gente". Sem gírias regionais e sem palavras em inglês.
3. Não acrescente informação que não esteja na fala em inglês: nada de "beleza?", "viu?", "né?".
4. Pergunta continua pergunta, grito continua grito. Mantenha reticências e a pontuação da emoção.
5. Uma frase pode estar partida em duas falas seguidas. Leia as falas vizinhas para entender o sentido e traduza só a fala marcada com >>.
6. Concorde o gênero com quem fala e com quem ouve.
7. Palavrão em inglês vira palavrão brasileiro de mesma força.
Responda só com JSON: {"intencao": "...", "normal": "...", "curta": "..."}

Exemplos:
Cena:
   Guarda: You okay, sir?
>> Homem: Yeah, I'm fine. Just tired.
Quem fala: Homem (homem). Rascunho: "Sim, eu estou bem. Apenas cansado."
{"intencao": "tranquilizar", "normal": "Tô bem, sim. Só cansado.", "curta": "Tô bem. Só cansado."}

Cena:
   Beto: You always ruin everything.
>> Ana: Go on. Say one more word.
Quem fala: Ana (mulher). Fala com: Beto (homem). Rascunho: "Continue. Diga mais uma palavra."
{"intencao": "desafiar, ameaçar", "normal": "Vai. Fala mais uma.", "curta": "Fala mais uma."}

Cena:
   Chefe: Quiet.
   Ana: But he started it!
>> Chefe: I told you to be quiet.
Quem fala: Chefe (homem). Rascunho: "Eu disse para você ficar quieto."
{"intencao": "dar uma ordem", "normal": "Eu mandei ficar quieta!", "curta": "Mandei calar!"}"""

# O modelo pequeno (4B) segue melhor um pedido modesto: corrigir o rascunho. Com o pedido
# de traduzir pela intenção ele inventa ("mas manja muito mal", "Ele é seu?"); o de 12B
# acerta ("Ah, é? Grossa e maluca!", "Calma, tava brincando.", "Eu dirijo.").
SISTEMA_REVISAO = """Você revisa a tradução de diálogos de jogos para dublagem em português do Brasil.
Para cada fala você recebe a cena, a fala em inglês e um rascunho de tradução. Devolva duas versões:
- "normal": o rascunho corrigido. Se o rascunho já estiver certo e natural, repita-o sem mudar.
- "curta": o mesmo sentido com menos sílabas, para caber em pouco tempo.
Regras:
1. Português brasileiro falado e neutro: "tá", "tô", "pra", "a gente". Sem gírias regionais e sem palavras em inglês.
2. Não acrescente nada que não esteja na fala em inglês: nada de "beleza?", "viu?", "né?", "cara" a mais.
3. Pergunta continua pergunta, grito continua grito. Mantenha reticências e a pontuação da emoção.
4. Uma frase pode estar partida em duas falas seguidas. Leia as falas vizinhas para entender o sentido e traduza só a fala marcada com >>, deixando a parte da vizinha para a vizinha.
5. Concorde o gênero com quem fala e com quem ouve.
6. Palavrão em inglês vira palavrão brasileiro de mesma força.
Responda só com JSON: {"normal": "...", "curta": "..."}

Exemplos:
Cena:
   Guarda: You okay, sir?
>> Homem: Yeah, I'm fine. Just tired.
Quem fala: Homem (homem). Rascunho: "Sim, eu estou bem. Apenas cansado."
{"normal": "Tô bem, sim. Só cansado.", "curta": "Tô bem. Só cansado."}

Cena:
>> Ana: Well, you look...
   Ana: terrible! And also old.
Quem fala: Ana (mulher). Fala com: Beto (homem). Rascunho: "Bem, você parece..."
{"normal": "Olha, você tá...", "curta": "Você tá..."}

Cena:
   Ana: Well, you look...
>> Ana: terrible! And also old.
Quem fala: Ana (mulher). Fala com: Beto (homem). Rascunho: "terrível! E também velho."
{"normal": "horrível! E velho também.", "curta": "horrível! E velho."}"""

# A partir deste tamanho de arquivo o modelo recebe o pedido por intenção.
GRANDE = 4.5e9

SISTEMA_MINIMA = """Você encurta falas de dublagem em português do Brasil para caberem no tempo do ator.
Você recebe a fala em inglês, a tradução atual e o número máximo de sílabas. Devolva a versão mais curta que ainda diz o essencial, com a mesma emoção.
Pode: cortar vocativos, repetições e detalhes; trocar por uma expressão mais curta de mesmo sentido; usar "tá", "tô", "pra".
Não pode: mudar o sentido, inverter uma negação, trocar pergunta por afirmação, usar inglês, nem passar do número de sílabas.
Responda só com JSON: {"minima": "..."}

Exemplos:
Inglês: "Really? We need to check this car's registration." Atual: "Sério? A gente precisa conferir o documento do carro." Máximo: 8 sílabas.
{"minima": "Sério? Vou ver o documento."}
Inglês: "Yeah, I'm fine. Just tired." Atual: "Tô bem, sim. Só cansado." Máximo: 4 sílabas.
{"minima": "Tô bem. Cansado."}
Inglês: "Say that again, man." Atual: "Fala isso de novo, cara." Máximo: 4 sílabas.
{"minima": "Repete isso."}"""

GENERO = {"female": "mulher", "male": "homem"}
# Iguais ou quase nas duas línguas: não contam como inglês que sobrou.
COMUNS = set("no ok okay a o e me se do da de um uma total final real normal animal local "
             "hotel bar taxi piano radio video motor doctor idea".split())


def _palavras(texto):
    return re.findall(r"[^\W\d_]+", texto.lower())


def _fim(texto):
    t = texto.rstrip(' "”’\'')
    if t.endswith(("...", "…")):
        return "…"
    return t[-1] if t[-1:] in "?!" else "."


def silabas(texto):
    """Estimativa: cada grupo de vogais é uma sílaba. Serve para português e, por alto, para inglês."""
    return max(1, len(re.findall(r"[aeiouyáéíóúâêôãõàü]+", texto.lower())))


def pedido_minimo(ingles, atual, maximo):
    return f'Inglês: "{ingles.strip()}" Atual: "{atual.strip()}" Máximo: {maximo} sílabas.'


def escolher_minima(ingles, atual, maximo, perguntar):
    """A versão que cabe no número de sílabas, ou None. Tolera uma sílaba a mais: a conta é uma estimativa."""
    recusas = []
    for temperatura in (0., .5, .8):
        valor = perguntar(temperatura).get("minima")
        if not isinstance(valor, str):
            continue
        valor = valor.strip()
        motivo = aceitavel(valor, ingles)
        if not motivo and silabas(valor) > maximo + 1:
            motivo = f"{silabas(valor)} sílabas para {maximo}"
        if not motivo and len(valor) >= len(atual.strip()) - 1:
            motivo = "não ficou mais curta"
        if not motivo:
            return valor, recusas
        recusas.append(f"minima: «{valor}» ({motivo})")
    return None, recusas


def _frases(texto):
    return max(1, len(re.findall(r"[.!?…]+(?=\s|[\"”’']*$)", texto.strip())))


# Adjetivos comuns que mudam com o gênero de quem ouve. Forma masculina; a feminina troca o final.
ADJETIVOS = ("louco maluco doido grosso maldoso malvado chato bonito lindo feio burro lerdo lento cego surdo "
             "mentiroso medroso nojento safado metido teimoso fraco velho sozinho quieto calado ridículo "
             "estúpido cretino otário bobo tonto sujo culpado atrasado enganado errado certo pronto "
             "cansado maravilhoso perigoso corajoso esperto").split()
PRIMEIRA = r"\b(?:eu|tô|estou|sou|fui|me|meu|minha|comigo)\b"
TERCEIRA = r"\b(?:ele|ela|eles|elas|esse|essa|este|esta|aquele|aquela|cara|moço|moça|homem|mulher)\b"


def _feminino(adj):
    return adj[:-1] + "a"


def corrigir_genero(texto, ouvinte, falante=None):
    """Concorda o adjetivo solto com a pessoa de quem ele fala. Devolve (texto, trocas).

    Frase dirigida a quem ouve: "E também louco.", dito a uma mulher, vira "E também louca.".
    Frase sobre si: "Não me chama de louco.", dito por uma mulher, vira "... de louca.".
    Frase sobre um terceiro ("Ele é louco.") fica como está.
    """
    if re.search(TERCEIRA, texto, re.I):
        return texto, []
    alvo = falante if re.search(PRIMEIRA, texto, re.I) else ouvinte
    if alvo not in GENERO:
        return texto, []
    ouvinte = alvo
    trocas = []

    def por(m):
        palavra = m.group(0)
        base = palavra.lower()
        masc = base if base in ADJETIVOS else base[:-1] + "o"
        certo = _feminino(masc) if ouvinte == "female" else masc
        if certo == base:
            return palavra
        trocas.append(f"{palavra} → {certo}")
        return certo.capitalize() if palavra[0].isupper() else certo

    formas = "|".join(ADJETIVOS + [_feminino(a) for a in ADJETIVOS])
    return re.sub(rf"\b(?:{formas})\b", por, texto, flags=re.I), trocas


def grupos(falas):
    """Frases partidas em falas seguidas do mesmo personagem: listas de índices.

    Sinal: a fala termina em reticências ou sem pontuação e a seguinte, colada a
    ela, começa com minúscula.
    """
    saida, k = [], 0
    while k < len(falas) - 1:
        g = [k]
        while g[-1] + 1 < len(falas) and len(g) < 3:
            a, b = falas[g[-1]], falas[g[-1] + 1]
            fim, ini = a["source_text"].strip(), b["source_text"].strip()
            aberta = fim.endswith(("...", "…", "-", "—", ",")) or (fim and fim[-1].isalnum())
            if a["nome"] == b["nome"] and aberta and ini[:1].islower() and b["start"] - a["end"] < 1.:
                g.append(g[-1] + 1)
            else:
                break
        if len(g) > 1:
            saida.append(g)
        k = g[-1] + 1
    return saida


def _ouvinte(falas, primeiro, ultimo=None):
    ultimo = primeiro if ultimo is None else ultimo
    return next((falas[j] for j in (primeiro - 1, ultimo + 1, primeiro - 2, ultimo + 2)
                 if 0 <= j < len(falas) and falas[j]["nome"] != falas[primeiro]["nome"]), None)


def pedido(falas, k, contexto=3):
    """`falas`: em ordem, com nome, genero, source_text, target_text, start, end."""
    f = falas[k]
    cena = [f"{'>>' if j == k else '  '} {falas[j]['nome']}: {falas[j]['source_text'].strip()}"
            for j in range(max(0, k - contexto), min(len(falas), k + contexto + 1))]
    quem = f["nome"] + (f" ({GENERO[f['genero']]})" if f.get("genero") in GENERO else "")
    outro = _ouvinte(falas, k)
    com = ""
    if outro:
        com = f" Fala com: {outro['nome']}" + (f" ({GENERO[outro['genero']]})." if outro.get("genero") in GENERO else ".")
    duracao = f["end"] - f["start"]
    tom = " Fala gritada ou muito intensa." if f.get("expressao", 0) >= .68 else ""
    return (f"Cena:\n" + "\n".join(cena) + f"\n\nQuem fala: {quem}.{com}{tom}\n"
            f"Tempo disponível: {duracao:.1f} s (cerca de {max(2, round(duracao * 5.5))} sílabas).\n"
            f"Fala em inglês: \"{f['source_text'].strip()}\"\nRascunho: \"{f['target_text'].strip()}\"")


def aceitavel(proposta, ingles, vizinhas=(), completa=False):
    """None se a proposta serve; senão, o motivo da recusa.

    `vizinhas` são os rascunhos das falas ao redor: o modelo às vezes traduz a cena
    em vez da fala.
    """
    p = (proposta or "").strip()
    pal, pal_en = _palavras(p), _palavras(ingles)
    if not pal:
        return "vazia"
    if re.search(r"[^\x00-\u024F\u2010-\u2027…]", p):
        return "caracteres de outra escrita"
    if len(pal) > 1.5 * len(pal_en) + 2:
        return "longa demais para a fala em inglês"
    if _frases(p) > _frases(ingles):
        return "mais frases do que a fala em inglês"
    # Ponto que vira exclamação passa: a legenda em inglês quase nunca marca a ordem ou a
    # ameaça ("I said that's enough."), e em português ela se escreve "Eu disse que chega!".
    # Pergunta, reticências e grito não podem sumir.
    if "?" in ingles and "?" not in p:
        return "perdeu a pergunta"
    # Só na versão completa: a curta existe para largar o que não é essencial.
    if completa and re.search(r"(?:\.\.\.|…)\s*\S", ingles) and not re.search(r"(?:\.\.\.|…)\s*\S", p):
        return "perdeu a hesitação no meio da fala"
    if _fim(p) != _fim(ingles) and (_fim(ingles), _fim(p)) != (".", "!"):
        return "mudou a pontuação final"
    sobra = [w for w in pal if len(w) >= 3 and w in pal_en and w not in COMUNS
             and not re.search(rf"\b{w.capitalize()}\b", ingles[1:])]  # nome próprio fica
    if sobra:
        return "palavra em inglês: " + sobra[0]
    for v in vizinhas:
        pv = _palavras(v)
        for i in range(len(pv) - 2):
            trio = " ".join(pv[i:i + 3])
            if trio in " ".join(pal) and trio not in " ".join(_palavras(ingles)):
                return "trouxe a fala vizinha"
    return None


class Adaptador:
    def __init__(self, modelo, guardar=None, threads=None, modo=None):
        from llama_cpp import Llama
        import os
        self.arquivo = Path(modelo)
        if not self.arquivo.is_file():
            raise ValueError(f"Modelo de texto ausente: {modelo}")
        self.llm = Llama(str(self.arquivo), n_ctx=4096, n_threads=threads or max(1, (os.cpu_count() or 2)),
                         verbose=False, seed=7)
        # "intencao" ou "revisao"; sem escolha, decide o tamanho do modelo.
        self.modo = modo or ("intencao" if self.arquivo.stat().st_size >= GRANDE else "revisao")
        self.sistema = SISTEMA if self.modo == "intencao" else SISTEMA_REVISAO
        self.guardar = Path(guardar) if guardar else None
        self.memoria = json.loads(self.guardar.read_text(encoding="utf-8")) if self.guardar and self.guardar.is_file() else {}

    def _perguntar(self, texto, temperatura, sistema=None):
        sistema = sistema or self.sistema
        chave = hashlib.sha256(f"{self.arquivo.name}\x1f{temperatura}\x1f{sistema}\x1f{texto}".encode()).hexdigest()
        if chave not in self.memoria:
            r = self.llm.create_chat_completion(
                messages=[{"role": "system", "content": sistema}, {"role": "user", "content": texto}],
                temperature=temperatura, max_tokens=160, response_format={"type": "json_object"})
            self.memoria[chave] = r["choices"][0]["message"]["content"]
            if self.guardar:
                self.guardar.write_text(json.dumps(self.memoria, ensure_ascii=False), encoding="utf-8")
        try:
            dados = json.loads(self.memoria[chave])
        except ValueError:
            return {}
        return dados if isinstance(dados, dict) else {}

    def adaptar(self, falas, k):
        """Devolve (normal, curta, recusas). `normal` é None quando vale o rascunho."""
        def perguntar(temperatura, recusada=None):
            texto = pedido(falas, k)
            if recusada:
                texto += f"\nProposta recusada: {recusada}. Corrija só isso."
            return self._perguntar(texto, temperatura)
        return escolher(falas, k, perguntar)

    def minima(self, ingles, atual, maximo):
        """Devolve (texto ou None, recusas)."""
        return escolher_minima(ingles, atual, maximo,
                               lambda t: self._perguntar(pedido_minimo(ingles, atual, maximo), t, SISTEMA_MINIMA))


def escolher(falas, k, perguntar):
    """Devolve (normal, curta, recusas).

    `perguntar(temperatura)` devolve a resposta do modelo; `perguntar(temperatura, recusa)`
    repete o pedido dizendo o que foi recusado e por quê.
    """
    f = falas[k]
    ingles, rascunho = f["source_text"].strip(), f["target_text"].strip()
    vizinhas = [falas[j]["target_text"] for j in range(max(0, k - 2), min(len(falas), k + 3)) if j != k]
    normal = curta = None
    recusas = []
    # Até três tentativas. A segunda conta ao modelo o que foi recusado na primeira
    # ("perdeu a pergunta"); a terceira só pede variedade.
    recusada = None
    for tentativa, temperatura in enumerate((0., 0., .8)):
        if tentativa == 1 and not recusada:
            continue
        dados = perguntar(temperatura, recusada) if tentativa == 1 else perguntar(temperatura)
        for campo in ("normal", "curta"):
            valor = dados.get(campo)
            if not isinstance(valor, str):
                continue
            motivo = aceitavel(valor, ingles, vizinhas, completa=campo == "normal")
            if motivo:
                recusas.append(f"{campo}: «{valor.strip()}» ({motivo})")
                if campo == "normal" and tentativa == 0:
                    recusada = f"«{valor.strip()}»: {motivo}"
            elif campo == "normal" and normal is None:
                normal = valor.strip()
            elif campo == "curta" and curta is None:
                curta = valor.strip()
        if normal is not None:
            break
    # Em fala de uma ou duas palavras o rascunho fica: o modelo erra tanto quanto acerta
    # ("Why? Crazy?" virou "Por que não?"). A proposta dele só entra como alternativa, e só
    # se for mais curta: é tentada quando o rascunho não cabe ("Eu tô dirigindo." → "Eu dirijo.").
    # A "curta" dele, nessas falas, corta sentido ("Eu vou.") e não é usada.
    if len(ingles.split()) < 3:
        return None, (normal if normal and len(normal) < len(rascunho) - 1 else None), recusas
    if normal == rascunho:
        normal = None
    base = normal or rascunho
    if curta is not None and (len(curta) >= len(base) - 1 or curta == rascunho):
        curta = None
    return normal, curta, recusas
