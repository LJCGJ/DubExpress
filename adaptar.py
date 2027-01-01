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
7. Palavrão em inglês vira palavrão brasileiro de mesma força. Ameaça continua ameaça.
8. As falas anteriores já aparecem com a tradução escolhida, depois da seta. Quando a fala repete ou responde a uma palavra que o outro personagem acabou de dizer, use a mesma palavra que está na tradução dele.
9. Não largue o assunto da fala: o objeto, a pessoa ou a ação de que ela trata tem de continuar na tradução, inclusive na curta.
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
   Chefe: Quiet. → "Quieta."
   Ana: But he started it! → "Mas foi ele que começou!"
>> Chefe: I told you to be quiet.
Quem fala: Chefe (homem). Rascunho: "Eu disse para você ficar quieto."
{"intencao": "dar uma ordem", "normal": "Eu mandei ficar quieta!", "curta": "Fica quieta!"}"""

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

SISTEMA_FIDELIDADE = """Você confere traduções de diálogos para dublagem em português do Brasil.
Recebe a fala em inglês e a tradução. A tradução pode ser livre e mais curta; o que não pode é perder informação.
Liste em "essenciais" as palavras ou expressões do inglês que carregam a informação da fala: objetos, pessoas, ações, insultos, ameaças, negações. Interjeições e muletas ("yeah", "well", "oh", "really?", "okay") e vocativos ("man", "bro", "dude", "miss") não são essenciais.
Para cada uma, diga em "pt" o trecho da tradução que a representa, ou null se a tradução não diz isso de nenhum jeito.
Responda só com JSON: {"essenciais": [{"en": "...", "pt": "..." ou null}]}

Exemplos:
Inglês: "Hey, did you lock the door?" Tradução: "Você trancou?"
{"essenciais": [{"en": "lock", "pt": "trancou"}, {"en": "the door", "pt": null}]}
Inglês: "Well, I never liked your brother." Tradução: "Nunca gostei do seu irmão."
{"essenciais": [{"en": "never liked", "pt": "Nunca gostei"}, {"en": "your brother", "pt": "do seu irmão"}]}
Inglês: "What? Tired?" Tradução: "O quê?"
{"essenciais": [{"en": "What?", "pt": "O quê?"}, {"en": "Tired?", "pt": null}]}
Inglês: "I'm gonna kill you!" Tradução: "Sai daqui!"
{"essenciais": [{"en": "kill you", "pt": null}]}"""

# Palavras do inglês que a tradução pode largar sem perder informação.
MULETAS = set("yeah yep yes yup no nope nah oh ah uh um hmm huh well okay ok alright right really so like just "
              "hey man bro dude miss sir ma'am buddy pal guys though then now too also very pretty "
              "fucking fuckin' damn bloody actually literally you i it's it a the".split())


# Palavras de sentido forte, comuns em diálogo de jogo, e os radicais que as dizem em
# português. É uma conferência que não depende do modelo: ele deixa passar "Vai se ferrar!"
# para "You're fucking dead!", e escolhe essa tradução até quando comparado com "Vou te matar!".
# Não é dicionário: só entra palavra que, perdida, muda a cena.
GLOSSARIO = [
    (r"kill(s|ed|ing)?|murder(s|ed)?", r"mat|assassin"),
    (r"dead|die(s|d)?|dying|death", r"mort|morr|mat"),
    (r"shoot(s|ing)?|shot", r"atir|tiro|bala"),
    (r"guns?|pistols?", r"arma|pistola|revólver"),
    (r"money|cash", r"dinheiro|grana"),
    (r"cars?", r"carro"),
    (r"driv(e|es|ing)|drove", r"dirig|dirij|volante|pilot"),
    (r"plates?", r"placa"),
    (r"crazy|insane|nuts", r"louc|maluc|doid|pirad|insan"),
    (r"boyfriend|girlfriend", r"namorad"),
    (r"husband", r"marido"), (r"wife", r"esposa|mulher"),
    (r"mother|mom|mommy", r"mãe|mamãe"), (r"father|dad|daddy", r"pai"),
    (r"brothers?", r"irmão|irmãos"), (r"sisters?", r"irmã"),
    (r"police|cops?", r"polícia|policia|tira"),
    (r"help", r"ajud|socorr"),
    (r"sorry", r"descul|perd|foi mal|lament"),
    (r"never", r"nunca|jamais"), (r"nobody", r"ninguém"), (r"nothing", r"nada"),
    (r"doors?", r"porta"), (r"house|home", r"casa"),
    (r"love(s|d)?", r"amo|ama|amar|ador|gost"), (r"hate(s|d)?", r"odei|odi[oa]|detest"),
    (r"steal(s|ing)?|stole|rob(s|bed)?", r"roub|assalt"),
    (r"l(ie|ies|ying)|liars?", r"ment"),
]


def perdas_do_glossario(ingles, texto):
    """Palavras de sentido forte do inglês que o português não diz de nenhum jeito."""
    en, pt = " ".join(re.findall(r"[a-z']+", ingles.lower())), texto.lower()
    return [achado.group(0) for de, para in GLOSSARIO
            for achado in [re.search(rf"\b(?:{de})\b", en)] if achado and not re.search(para, pt)]


def _chave(texto):
    return " ".join(_palavras(texto))


def perguntas_que_contam(ingles):
    """Quantas frases do inglês são pergunta de verdade, e não só "Really?" ou "Oh, yeah?"."""
    return sum(1 for frase in re.findall(r"[^.!?…]+\?", ingles)
               if any(w not in MULETAS for w in _palavras(frase)))


def fidelidade(ingles, texto, essenciais):
    """O que o inglês diz e a tradução não. Lista vazia: nada importante se perdeu.

    `essenciais`: a lista que o modelo devolveu, [{"en": ..., "pt": ... ou None}]. O modelo
    pequeno inventa correspondências, então cada uma é conferida: o trecho em português tem de
    estar mesmo na tradução, e um mesmo trecho não vale para duas coisas do inglês
    ("mean" e "crazy" não cabem os dois em "louca").
    """
    faltas, usados, alvo = perdas_do_glossario(ingles, texto), set(), _chave(texto)
    validos = 0
    if perguntas_que_contam(ingles) > texto.count("?"):
        faltas.append("uma pergunta")
    for item in essenciais if isinstance(essenciais, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get("en"), str):
            continue
        en = item["en"].strip()
        if not en or all(w in MULETAS for w in _palavras(en)) or _chave(en) not in _chave(ingles):
            continue
        validos += 1
        pt = item.get("pt")
        trecho = _chave(pt) if isinstance(pt, str) else ""
        if not trecho or trecho not in alvo or trecho in usados:
            if not (en.endswith("?") and "uma pergunta" in faltas) and \
                    not any(f in en.lower() for f in faltas):
                faltas.append(en.strip(" ?!.,") or "avaliação inconclusiva")
        else:
            usados.add(trecho)
    if not isinstance(essenciais, list) or (not validos and any(
            w not in MULETAS for w in _palavras(ingles))):
        faltas.append("avaliação inconclusiva")
    return faltas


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
    # "?!" é pergunta: o modelo pequeno gosta de escrever "Louca?!" para "Crazy?".
    if t.endswith(("?!", "!?")):
        return "?"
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
            # Reticências anunciam a pausa: a hesitação de um segundo ("you're pretty... mean!") ainda é a mesma frase.
            pausa = 1.6 if fim.endswith(("...", "…")) else 1.
            if a["nome"] == b["nome"] and aberta and ini[:1].islower() and b["start"] - a["end"] < pausa:
                g.append(g[-1] + 1)
            else:
                break
        if len(g) > 1:
            saida.append(g)
        k = g[-1] + 1
    return saida


def _ouvinte(falas, primeiro, ultimo=None):
    ultimo = primeiro if ultimo is None else ultimo
    # A segunda parte de uma fala interrompida continua dirigida a quem a primeira era:
    # "Why?" ... (o policial corta) ... "Crazy?" ainda é com a Lucia, não com o policial.
    pai = falas[primeiro].get("pai")
    if pai:
        irma = next((j for j in range(primeiro) if falas[j].get("pai") == pai), None)
        if irma is not None:
            return _ouvinte(falas, irma)
    return next((falas[j] for j in (primeiro - 1, ultimo + 1, primeiro - 2, ultimo + 2)
                 if 0 <= j < len(falas) and falas[j]["nome"] != falas[primeiro]["nome"]), None)


def pedido(falas, k, contexto=3, com_traducao=False):
    """`falas`: em ordem, com nome, genero, source_text, target_text, start, end.

    Com `com_traducao`, as falas anteriores levam a tradução já escolhida: é o que deixa
    o modelo responder "maluca" a quem acabou de ouvir "maluca".
    """
    f = falas[k]
    cena = [f"{'>>' if j == k else '  '} {falas[j]['nome']}: {falas[j]['source_text'].strip()}" +
            (f" → \"{falas[j]['target_text'].strip()}\"" if com_traducao and j < k and falas[j].get("target_text") else "")
            for j in range(max(0, k - contexto), min(len(falas), k + contexto + 1))]
    quem = f["nome"] + (f" ({GENERO[f['genero']]})" if f.get("genero") in GENERO else "")
    outro = _ouvinte(falas, k)
    com = ""
    if outro:
        com = f" Fala com: {outro['nome']}" + (f" ({GENERO[outro['genero']]})." if outro.get("genero") in GENERO else ".")
    duracao = f["end"] - f["start"]
    from intencao import atos
    riscos = atos(f["source_text"])
    direcao = (" Preserve a intenção no contexto: " + ", ".join(riscos) + ".") if riscos else ""
    tom = " Fala gritada ou muito intensa." if f.get("expressao", 0) >= .68 else ""
    return (f"Cena:\n" + "\n".join(cena) + f"\n\nQuem fala: {quem}.{com}{tom}{direcao}\n"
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
    def __init__(self, modelo, guardar=None, threads=None, modo=None, camadas_gpu=0):
        self.arquivo = Path(modelo)
        if not self.arquivo.is_file():
            raise ValueError(f"Modelo de texto ausente: {modelo}")
        # O modelo só entra na memória na primeira pergunta que não está no cache.
        self._llm, self.threads, self.perguntas, self.segundos = None, threads, 0, 0.
        # Quantas camadas do modelo vão para a placa de vídeo (-1: todas). Exige um
        # llama-cpp-python compilado com suporte à placa; sem ele, o valor é ignorado.
        self.camadas_gpu = camadas_gpu
        # "intencao" ou "revisao"; sem escolha, decide o tamanho do modelo.
        self.modo = modo or ("intencao" if self.arquivo.stat().st_size >= GRANDE else "revisao")
        self.sistema = SISTEMA if self.modo == "intencao" else SISTEMA_REVISAO
        self.guardar = Path(guardar) if guardar else None
        self.memoria = json.loads(self.guardar.read_text(encoding="utf-8")) if self.guardar and self.guardar.is_file() else {}

    @property
    def llm(self):
        if self._llm is None:
            from llama_cpp import Llama
            import os
            self._llm = Llama(str(self.arquivo), n_ctx=4096, n_threads=self.threads or max(1, (os.cpu_count() or 2)),
                              n_gpu_layers=self.camadas_gpu, verbose=False, seed=7)
        return self._llm

    def fechar(self):
        """Tira o modelo da memória. Volta sozinho se for preciso."""
        import gc
        self._llm = None
        gc.collect()

    def _perguntar(self, texto, temperatura, sistema=None, tokens=160):
        import time
        sistema = sistema or self.sistema
        chave = hashlib.sha256(f"{self.arquivo.name}\x1f{temperatura}\x1f{sistema}\x1f{texto}".encode()).hexdigest()
        if chave not in self.memoria:
            agora = time.time()
            r = self._responder(sistema, texto, temperatura, tokens)
            self.perguntas, self.segundos = self.perguntas + 1, self.segundos + time.time() - agora
            self.memoria[chave] = r["choices"][0]["message"]["content"]
            if self.guardar:
                self.guardar.write_text(json.dumps(self.memoria, ensure_ascii=False), encoding="utf-8")
        try:
            dados = json.loads(self.memoria[chave])
        except ValueError:
            return {}
        return dados if isinstance(dados, dict) else {}

    def _responder(self, sistema, texto, temperatura, tokens):
        return self.llm.create_chat_completion(
                messages=[{"role": "system", "content": sistema}, {"role": "user", "content": texto}],
                temperature=temperatura, max_tokens=tokens, response_format={"type": "json_object"})

    def adaptar(self, falas, k, recusada=None):
        """Devolve (normal, curta, recusas). `normal` é None quando vale o rascunho.

        `recusada`: uma proposta anterior e o que ela perdeu; o pedido já sai com esse aviso.
        """
        def perguntar(temperatura, motivo=None):
            texto = pedido(falas, k, com_traducao=self.modo == "intencao")
            for aviso in (recusada, motivo):
                if aviso:
                    texto += f"\nProposta recusada: {aviso}. Corrija só isso."
            return self._perguntar(texto, temperatura)
        return escolher(falas, k, perguntar, julgada=True)

    def fidelidade(self, ingles, texto):
        """O que a tradução perdeu do inglês (lista vazia: nada)."""
        dados = self._perguntar(f'Inglês: "{ingles.strip()}" Tradução: "{texto.strip()}"', 0., SISTEMA_FIDELIDADE, 220)
        return fidelidade(ingles, texto, dados.get("essenciais"))

    def minima(self, ingles, atual, maximo):
        """Devolve (texto ou None, recusas)."""
        return escolher_minima(ingles, atual, maximo,
                               lambda t: self._perguntar(pedido_minimo(ingles, atual, maximo), t, SISTEMA_MINIMA))


def escolher(falas, k, perguntar, julgada=False):
    """Devolve (normal, curta, recusas).

    `julgada`: quem chama confere a fidelidade das propostas. Em fala de uma ou duas
    palavras a proposta do modelo vem então inteira no lugar da curta, mesmo que seja
    mais longa que o rascunho ("Por quê?" → "Por quê? Maluca?").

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
        serve = normal and normal != rascunho and (julgada or len(normal) < len(rascunho) - 1)
        return None, (normal if serve else None), recusas
    if normal == rascunho:
        normal = None
    base = normal or rascunho
    if curta is not None and (len(curta) >= len(base) - 1 or curta == rascunho):
        curta = None
    return normal, curta, recusas
