"""DubExpress. CLI, importação e renderização. Nenhuma escrita no projeto de origem."""
import argparse
import json
import re
from pathlib import Path
import sys

import numpy as np
from conferir import analisar
from interpretacao import Audicao, refinar_entradas
from cache import contexto_voz
from motor import ff, ler, salvar, recorte, posicionar, intensidade, SR, rms, blocos, LIMITE, dinamica, tempo, compactar

ESTILOS = {"contido": .36, "natural": .48, "curioso": .56, "tenso": .62, "urgente": .72}


def json_ler(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def json_gravar(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def segundos(t):
    h, m, s = t.replace(",", ".").split(":")
    return 3600*int(h) + 60*int(m) + float(s)


def legendas(fonte):
    if fonte.suffix.lower() == ".srt":
        data = fonte.read_bytes()
    else:
        data = ff("-i", fonte, "-map", "0:s:0", "-f", "srt", "-")
    s = data.decode("utf-8-sig").replace("\r", "")
    linhas = []
    for grupo in re.split(r"\n\s*\n", s.strip()):
        campos = grupo.strip().splitlines()
        if len(campos) < 3 or "-->" not in campos[1]:
            raise ValueError("Legenda inválida ou ausente. Use SRT UTF-8.")
        a, b = campos[1].split("-->")
        texto = re.sub("<[^>]*>", "", " ".join(campos[2:])).strip()
        linhas.append(dict(segment_id=f"L{len(linhas)+1:03}", start=segundos(a.strip()),
                           end=segundos(b.split()[0]), character_id="NARRADOR",
                           target_text=texto, estilo="auto"))
    return linhas


def importar(fonte):
    fonte = fonte.resolve()
    meta = {}
    if fonte.is_dir():
        meta = json_ler(fonte/"project.json")
        linhas = json_ler(fonte/"segments.json")
    elif fonte.suffix.lower() == ".json":
        linhas = json_ler(fonte)
    else:
        linhas = legendas(fonte)
    if not isinstance(linhas, list) or not linhas:
        raise ValueError("Esperada uma lista de falas")
    ids = set()
    for k, l in enumerate(linhas, 1):
        l.setdefault("segment_id", f"L{k:03}")
        i = l["segment_id"]
        if i in ids or not re.fullmatch(r"[\w-]+", i):
            raise ValueError(f"ID inválido ou duplicado: {i}")
        ids.add(i)
        a, b = float(l["start"]), float(l["end"])
        if not (0 <= a < b <= 4*3600 and .04 <= b-a <= 90):
            raise ValueError(f"{i}: confira início e fim (limite de 90 s por fala e 4 h por sessão)")
        l.update(start=a, end=b)
        l.setdefault("estilo", "auto")
    return meta, sorted(linhas, key=lambda l: l["start"])


def agrupar_continuacoes(linhas):
    """Uma fala marcada usa uma única tomada e a direção do primeiro segmento."""
    grupos = []
    for linha in linhas:
        if "continuacao_de" not in linha:
            grupos.append(linha.copy())
            continue
        anterior = grupos[-1] if grupos else None
        if anterior is None or linha["continuacao_de"] != anterior["segment_id"]:
            raise ValueError("A continuação deve apontar para o início da fala imediatamente anterior.")
        if not linha.get("character_id") or linha["character_id"] != anterior.get("character_id"):
            raise ValueError("A continuação precisa ser do mesmo personagem.")
        if linha["start"] < anterior["end"] or any(
                item.get("overlapped") or item.get("kind") == "singing"
                for item in (linha, anterior)):
            raise ValueError("Não agrupe canto ou falas sobrepostas.")
        if linha["end"] - anterior["start"] > 90:
            raise ValueError("A fala agrupada ultrapassa 90 segundos.")
        textos = [(item.get("target_text") or "").strip() for item in (anterior, linha)]
        if not all(textos):
            raise ValueError("Preencha o texto de todos os trechos da fala.")
        anterior["target_text"] = " ".join(textos)
        anterior["end"] = linha["end"]
        ids = anterior.get("segmentos_origem", [anterior["segment_id"]])
        if not isinstance(ids, list):
            raise ValueError("Lista de segmentos de origem inválida.")
        anterior["segmentos_origem"] = [*ids, linha["segment_id"]]
        if linha.get("speaker_status") in ("unknown", "uncertain") and not linha.get("reviewed"):
            anterior.update(speaker_status="uncertain", reviewed=False)
        # Uma tomada de apenas um pedaço não serve para a frase completa.
        anterior.pop("audio_hash", None)
        anterior["pending_audio"] = True
    return grupos


def referencias(linhas, arquivo, autorizei):
    if not arquivo:
        voces = {l.get("character_id") for l in linhas}
        if len(voces) > 1 or None in voces or "" in voces:
            raise ValueError("Atribua personagens e defina um mapa de vozes para cenas com vários papéis.")
        return {}
    if not autorizei:
        raise ValueError("Use --autorizo-vozes apenas para vozes próprias ou autorizadas.")
    mapa = json_ler(arquivo)
    if not isinstance(mapa, dict):
        raise ValueError("O mapa de vozes deve ser um objeto JSON.")
    refs = {}
    for l in linhas:
        c = l.get("character_id")
        if not c or not mapa.get(c):
            raise ValueError(f"Falta uma referência para {c} em {arquivo}")
        if c in refs:
            continue
        perfil = mapa[c]
        if isinstance(perfil, str):
            perfil = {"natural": perfil}
        if not isinstance(perfil, dict) or "natural" not in perfil:
            raise ValueError(f"Defina a referência natural de {c}")
        refs[c] = {}
        for estilo, nome in perfil.items():
            if estilo not in ESTILOS or not isinstance(nome, str) or not nome.strip():
                raise ValueError(f"Referência inválida para {c} ({estilo})")
            p = (arquivo.parent/nome).resolve()
            if not p.is_file() or p.suffix.lower() != ".wav":
                raise ValueError(f"Confira a referência WAV de {c} ({estilo})")
            refs[c][estilo] = p
    return refs


def referencia_da_fala(perfil, estilo, texto, intensidade_guia):
    """Nunca procura gravações em outro personagem."""
    if not perfil:
        return None, "incluída"
    if estilo == "auto":
        final = texto.rstrip()
        if final.endswith("!"):
            estilo = "urgente"
        elif final.endswith("?"):
            estilo = "curioso"
        elif intensidade_guia >= .62:
            estilo = "tenso"
        elif intensidade_guia <= .4:
            estilo = "contido"
        else:
            estilo = "natural"
    if estilo not in perfil:
        estilo = "natural"
    return perfil[estilo], estilo


def escolher(opcoes, n, guia, limite=LIMITE, ate_o_fim=False, audicao=None):
    resultados, falhas = [], []
    for nome, audio in opcoes:
        try:
            x = recorte(audio)
            y, info, alertas = posicionar(x, n, guia, limite, ate_o_fim)
            custo = len(alertas)*1000 + abs(info["folga_ms"]) + (info["taxa"]-1)*1300
            resultados.append((custo, nome, x, y, info, alertas))
        except ValueError as e:
            falhas.append(str(e))
    if not resultados:
        raise ValueError(falhas[0] if falhas else "Nenhuma tomada. Forneça WAV ou ative a síntese.")
    if audicao is not None:
        custos = audicao.custos([r[1] for r in resultados])
        resultados = [(c + custos[nome], nome, *resto) for c, nome, *resto in resultados]
    return min(resultados, key=lambda item: item[0])


def escolher_com_folga(opcoes, reserva, n, guia, teto, so_na_boca=False, audicao=None):
    """Do encaixe mais fiel ao mais tolerante. Para na primeira etapa que serve.

    A sincronia com a boca vem antes da velocidade natural:
    1. tomadas dentro da voz da guia, até 1,08×;
    2. as mesmas, aceleradas até `teto`, ainda dentro da voz da guia;
    3. usando o silêncio que sobra na janela, até 1,08× e depois até `teto`;
    4. a voz de reserva, do mesmo jeito.
    Com `so_na_boca`, param nas etapas 1 e 2. Devolve também os avisos da etapa usada.
    """
    rapida = f"Acelerada além de 1,08× (até {teto:.2f}×).".replace(".", ",", 2).replace(",)", ".)")
    velocidades = [(LIMITE, None)] + ([(teto, rapida)] if teto > LIMITE else [])
    etapas = [(opcoes, limite, False, aviso) for limite, aviso in velocidades]
    if not so_na_boca:
        etapas += [(opcoes, limite, True, aviso) for limite, aviso in velocidades]
        if reserva:
            etapas += [(reserva, LIMITE, False, "Voz de reserva. A interpretada não coube."),
                       (reserva, LIMITE, True, "Voz de reserva. A interpretada não coube.")]
            if teto > LIMITE:
                etapas.append((reserva, teto, True, "Voz de reserva, acelerada além de 1,08×."))
    erro = None
    for lista, limite, ate_o_fim, aviso in etapas:
        if not lista:
            continue
        try:
            resultado = escolher(lista, n, guia, limite, ate_o_fim, audicao)
        except ValueError as e:
            erro = erro or e
            continue
        return resultado, ([aviso] if aviso else [])
    raise erro or ValueError("Nenhuma tomada. Forneça WAV ou ative a síntese.")


DUVIDA = "O reconhecedor ouviu outra coisa"
# Acima disto, a tomada tem tom demais longe da mediana: soa grave e aguda na mesma fala.
OSCILA = .25
# No último recurso, pausa interna maior que isto (em segundos) é encolhida até aqui.
PAUSA_MINIMA = .09


def motivo_descarte(duracoes, janela, limite):
    menor = min(duracoes)
    medida = f"{menor:.2f} s em janela de {janela:.2f} s".replace(".", ",")
    if menor > janela * limite:
        return "não coube nem no limite de velocidade: " + medida
    return "não selecionada na comparação de tomadas: " + medida


# Palavras que o modelo de voz não consegue dizer como estão escritas. Em seis tomadas
# de três frases, "tô" saiu "sou te", "tem", "de" ou sumiu; "estou" saiu certo em todas.
# A legenda e o roteiro continuam com a forma falada; só o texto entregue à voz muda.
GRAFIAS = [(r"\btô\b", "estou")]


def para_a_voz(texto):
    for de, para in GRAFIAS:
        texto = re.sub(de, lambda m, para=para: para.capitalize() if m.group(0)[0].isupper() else para,
                       texto, flags=re.I)
    return texto


# A partir desta intensidade medida a fala é tratada como intensa (o mesmo corte do roteiro).
FALA_INTENSA = .68

# Limites experimentais da conferência de palavras, de 0 a 1.
APROVA, COMPARA, REFAZ = .9, .75, .5


# A partir de quantas palavras a frase é julgada pelo reconhecedor, e a partir de quantas é "longa".
JULGAVEL, LONGA = 3, 6


def diagnostico(tomadas, palavras, janela, teto):
    """Por que um texto tentado não foi o usado. `tomadas`: [(nota de 0 a 1, duração em s)].

    Só diz "não coube" quando é verdade: nenhuma tomada de pronúncia aceitável cabe na
    janela nem com a aceleração permitida. Se alguma cabia, o motivo foi outro — a
    pronúncia ficou abaixo de aprovada e um texto seguinte teve tomada aprovada.
    """
    def num(v):
        return f"{v:.2f}".replace(".", ",")
    if not tomadas:
        return "nenhuma tomada saiu"
    boas = [(nota, d) for nota, d in tomadas if nota >= limiar(COMPARA, palavras)]
    if not boas:
        return f"pronúncia: a melhor tomada foi entendida em {round(100 * max(nota for nota, _ in tomadas))}%"
    cabem = [(nota, d) for nota, d in boas if d <= janela * teto]
    if not cabem:
        curta = min(d for _, d in boas)
        return (f"não coube: a tomada mais curta com boa pronúncia tem {num(curta)} s e a janela tem {num(janela)} s "
                f"(precisaria de {num(curta / janela)}×)")
    melhor = max(nota for nota, _ in cabem)
    if melhor < limiar(APROVA, palavras):
        return (f"preterida: a melhor tomada que cabia ({num(max(d for nota, d in cabem if nota == melhor))} s) foi entendida em "
                f"{round(100 * melhor)}%, abaixo de aprovada, e outro texto teve tomada aprovada")
    return "preterida: tinha tomada aprovada que cabia na janela, mas só com o silêncio depois da fala; outro texto encaixou junto com a boca"


def limiar(minimo, palavras):
    """A nota mínima de cada degrau, conforme o tamanho da fala (em palavras).

    Uma ou duas palavras: o reconhecedor erra demais para reprovar. "Aprovada" é
    ter ouvido tudo; abaixo disso a nota só ordena as tomadas.
    Seis ou mais: uma palavra trocada some na média ("avó" por "árvore" ainda dá
    88%), então a faixa de comparação exige os mesmos 90% da aprovação.
    """
    if palavras < JULGAVEL:
        return {APROVA: .99, COMPARA: .5}.get(minimo, 0.)
    if palavras >= LONGA and minimo == COMPARA:
        return APROVA
    return minimo


def faixa(nota, palavras=JULGAVEL):
    if palavras < JULGAVEL:
        # Fala curta: ou o reconhecedor ouviu tudo, ou fica para revisar.
        return "aprovada" if nota >= limiar(APROVA, palavras) else "mediana"
    for nome, minimo in (("aprovada", APROVA), ("comparada", COMPARA), ("mediana", REFAZ)):
        if nota >= limiar(minimo, palavras):
            return nome
    return "rejeitada"


def selecionar(opcoes, notas, minimo, palavras, n, guia, teto, preferidas=(), fracas=(), casadas=None, vivas=None, audicao=None):
    """Entre as tomadas com a pronúncia pedida, a que melhor encaixa.

    A vez é, nesta ordem, das que seguem a fala do ator, das de tom firme e das
    demais; e primeiro terminando junto com a boca, depois usando o silêncio.
    Sem notas (sem conferência), todas concorrem.

    `casadas`: tomadas gravadas com a referência que a emoção da fala pede (calma com a
    voz natural, intensa com a voz intensa). Primeiro as firmes do estilo pedido,
    depois as demais firmes, por último as instáveis. `vivas`: entre as casadas de uma fala intensa, as de entonação mais variada.
    """
    corte = limiar(minimo, palavras)
    candidatas = [o for o in opcoes if notas.get(o[0], 1.) >= corte] if notas else list(opcoes)
    if not candidatas:
        raise ValueError("Nenhuma tomada com a pronúncia pedida.")
    # A mais bem entendida primeiro: em empate de encaixe, é ela que fica.
    candidatas.sort(key=lambda o: -notas.get(o[0], 1.))
    firmes = [o for o in candidatas if o[0] not in fracas]
    grupos = [[o for o in firmes if o[0] in preferidas], firmes]
    camadas = [grupos]
    if casadas is not None:
        certas = [[o for o in g if o[0] in casadas] for g in grupos]
        camadas = [certas, grupos]
        if vivas:
            camadas.insert(0, [[o for o in g if o[0] in vivas] for g in certas[:2]])
    # Uma voz que salta de registro só entra se nenhuma firme couber, mesmo com folga.
    instaveis = [o for o in candidatas if o[0] in fracas]
    if instaveis:
        if casadas is not None:
            camadas.append([[o for o in instaveis if o[0] in casadas]])
        camadas.append([instaveis])
    erro = None
    for camada in camadas:
        for na_boca in (True, False):
            for grupo in camada:
                if grupo:
                    try:
                        return escolher_com_folga(grupo, [], n, guia, teto, so_na_boca=na_boca, audicao=audicao)
                    except ValueError as err:
                        erro = err
    raise erro


def guia_de_entonacao(original, linhas, k, minimo=3., maximo=12.):
    """A fala original desta linha, precedida de outras do mesmo personagem até dar `minimo` s.

    O motor precisa de pelo menos 1 s de fala para tirar o ritmo e a melodia.
    A linha fica por último, que é a parte que mais pesa. Devolve None sem material.
    """
    def corte(l):
        a, b = round(l.get("guia_inicio", l["start"])*SR), round(l.get("guia_fim", l["end"])*SR)
        limpa = not l.get("overlapped") and l.get("guia_de_voz", True)
        return original[a:b] if b <= len(original) and limpa else None
    atual = corte(linhas[k])
    if atual is None or not len(atual):
        return None
    partes, total = [atual], len(atual)
    vizinhas = sorted((j for j in range(len(linhas)) if j != k
                       and linhas[j].get("character_id") == linhas[k].get("character_id")),
                      key=lambda j: abs(linhas[j]["start"]-linhas[k]["start"]))
    for j in vizinhas:
        if total >= minimo*SR:
            break
        x = corte(linhas[j])
        if x is not None and len(x):
            partes.insert(0, x)
            total += len(x)
    x = np.concatenate(partes)[-round(maximo*SR):]
    return x if len(x) >= SR and rms(x) > .003 else None


def executar(a):
    fonte, pasta = a.fonte.resolve(), a.saida.resolve()
    if fonte.is_dir() and pasta.is_relative_to(fonte):
        raise ValueError("Escolha uma pasta de saída fora do projeto Dub.")
    meta, linhas = importar(fonte)
    if any("continuacao_de" in l for l in linhas):
        if not (a.roteiro or a.neural or a.wavs):
            raise ValueError("Continuação exige uma tomada inteira. Use --wavs ou --neural.")
        linhas = agrupar_continuacoes(linhas)
    if a.limite:
        linhas = linhas[:a.limite]
    if pasta.exists():
        raise ValueError("Use uma pasta de saída nova para manter os testes anteriores.")
    if (a.vozes or a.autorizo_vozes) and not a.neural:
        raise ValueError("Referências de voz exigem o modo --neural.")
    if a.neural and fonte.is_file() and fonte.suffix.lower() != ".json":
        raise ValueError("Exporte com --roteiro e confira os personagens no JSON antes da síntese.")
    if not a.roteiro and not a.neural and not a.wavs and not fonte.is_dir():
        raise ValueError("Escolha --roteiro, --wavs ou use um roteiro JSON com --neural.")
    refs = referencias(linhas, a.vozes, a.autorizo_vozes) if a.neural else {}
    guia = a.guia
    if not guia and meta.get("separated") and meta.get("voice_path"):
        p = (fonte/meta["voice_path"]).resolve()
        if p.is_relative_to(fonte) and p.is_file():
            guia = p
    original = ler(guia) if guia and not a.roteiro else None
    seguir = getattr(a, "seguir_melodia", False)
    if a.ajustar_timbre or seguir:
        if original is None:
            raise ValueError("--ajustar-timbre ou --seguir-melodia exige uma guia de voz isolada.")
        for linha in linhas:
            valor = linha.get("semitons", 0)
            if valor != "auto" and (type(valor) not in (int, float) or not -2 <= valor <= 2):
                raise ValueError(f"{linha['segment_id']} tem semitons inválidos. Use -2 a 2 ou auto.")
        from timbre import ajustar, perfis, trecho_do_ator
    if not LIMITE <= a.aceleracao_maxima <= 1.30:
        raise ValueError("--aceleracao-maxima vai de 1.08 a 1.30.")
    emergencia = getattr(a, "aceleracao_necessaria", None)
    if emergencia is not None and not 1 <= emergencia <= 1.30:
        raise ValueError("--aceleracao-necessaria vai de 1 a 1.30.")
    if a.entonacao and not (a.modelo_onnx and original is not None):
        raise ValueError("--entonacao exige --modelo-onnx e uma guia de voz isolada.")
    if a.modelo_onnx:
        if not a.neural or not refs:
            raise ValueError("--modelo-onnx exige --neural e referências de voz.")
        if a.device == "cuda":
            raise ValueError("O adaptador ONNX usa CPU. Escolha --device cpu.")
        from neural_onnx import NeuralOnnx
        sintetizador = NeuralOnnx(a.modelo_onnx)
    elif a.neural:
        from neural import Neural
        sintetizador = Neural(a.device)
    if a.neural and getattr(a, "cache", None):
        from cache import ComCache
        sintetizador = ComCache(sintetizador, a.cache, "onnx" if a.modelo_onnx else "torch")
    melhores = None
    if a.neural and getattr(a, "melhores", None):
        from cache import Melhores
        melhores = Melhores(a.melhores)
    conferente = None
    if getattr(a, "conferir", None):
        if not a.neural:
            raise ValueError("--conferir exige --neural.")
        from conferir import Conferente
        conferente = Conferente(a.conferir)
    try:
        from timbre import instavel as medir_tom, variacao as medir_vida
    except ImportError:
        medir_tom = medir_vida = None
    ancoras = {}
    identidade = getattr(sintetizador, "identidade", None) if a.neural else None
    if a.wavs or (a.neural and not getattr(a, "roteiro_revisado", False)):
        refinar_entradas(linhas, original)
    pasta.mkdir(parents=True)
    json_gravar(pasta/"roteiro.json", linhas)
    total = max(round(l["end"]*SR) for l in linhas)
    if original is not None and not a.limite:
        total = max(total, len(original))
    if not a.roteiro:
        trilha = np.zeros(total, "f")
        sobras = np.zeros(total, "f")
        (pasta/"trechos").mkdir()
    relatorio = []
    fim_anterior = 0
    quant = 0
    for k, l in enumerate(linhas):
        i = l["segment_id"]
        ini, fim = (round(l[key]*SR) for key in ("start", "end"))
        n = fim-ini
        texto = (l.get("target_text") or "").strip()
        estilo = l["estilo"]
        r = dict(id=i, personagem=l.get("character_id"), inicio=l["start"], fim=l["end"],
                 texto=texto, cps=round(len(texto)*SR/n, 1), estilo=estilo,
                 estado="roteiro", avisos=[], audio=False)
        if "segmentos_origem" in l:
            r["segmentos_origem"] = l["segmentos_origem"]
        if "entrada_automatica" in l:
            r["entrada_automatica"] = l["entrada_automatica"]
        relatorio.append(r)
        avisos = r["avisos"]
        colide = ini < fim_anterior
        if r["cps"] > 17:
            avisos.append("Texto denso. Teste uma versão curta.")
        if r["cps"] < 6:
            avisos.append("Pouco texto para o intervalo. Confira pausas.")
        if l.get("speaker_status") in ("unknown", "uncertain") and not l.get("reviewed"):
            avisos.append("Confirme o personagem")
        if colide or l.get("overlapped"):
            avisos.append("Sobreposição. Confira os personagens e tempos.")
        if a.roteiro:
            # Na análise de texto, informe todas as sobreposições do roteiro.
            fim_anterior = max(fim_anterior, fim)
            continue
        print(f"[{k+1}/{len(linhas)}] {i}", flush=True)
        try:
            if colide:
                raise ValueError("Janela sobreposta. Separe as pistas para preservar as duas falas.")
            if l.get("kind") == "singing":
                raise ValueError("Canto fora do escopo deste teste de diálogo.")
            g = fala_original = None
            if original is not None:
                # Janela redistribuída: a voz original desta fala está em outro
                # horário. Ela ainda dá a intensidade, mas não posiciona a tomada.
                movida = "guia_inicio" in l
                gi, gf = (round(l.get(c, l[p])*SR) for c, p in (("guia_inicio", "start"), ("guia_fim", "end")))
                if max(fim, gf) > len(original):
                    avisos.append("Guia incompleto nesta janela")
                elif not l.get("overlapped"):
                    fala_original = original[gi:gf]
                    g = None if movida else fala_original
                    salvar(pasta/"trechos"/f"{i}_guia.wav", fala_original)
            medida = l.get("expressao")
            if medida is not None and (type(medida) not in (int, float) or not .3 <= medida <= 1):
                raise ValueError(f"{i} tem expressao inválida. Use de 0.3 a 1.")
            if estilo not in ESTILOS and estilo != "auto":
                raise ValueError(f"Estilo não reconhecido: {estilo}")
            if medida is not None:
                # Intensidade medida contra o normal do personagem no vídeo inteiro.
                # O estilo, quando definido, continua escolhendo a referência.
                ex = float(medida)
            elif estilo == "auto":
                ex = intensidade(fala_original) if fala_original is not None \
                    else (.64 if texto.endswith("!") else .50)
            elif estilo in ESTILOS:
                ex = ESTILOS[estilo]
            else:
                raise ValueError(f"Estilo não reconhecido: {estilo}")
            expressoes, notas, ouvidos, guiadas, casadas = {}, {}, {}, set(), set()
            perfil = refs.get(r["personagem"]) if a.neural else None
            if a.neural:
                if not texto:
                    raise ValueError("Texto PT-BR vazio")
                ref, usado = referencia_da_fala(perfil, estilo, texto, ex)
                r["referencia_estilo"] = usado
                r["referencia"] = Path(ref).name if ref else None
                if ref and any(ref in outro.values() for c, outro in refs.items()
                               if c != r["personagem"]):
                    avisos.append("Gravação compartilhada por personagens diferentes. Confira o timbre.")
                r["expressao_solicitada"] = ex
                guia_extra = guia_de_entonacao(original, linhas, k) \
                    if a.entonacao and original is not None else None
                # Em fala calma a guia do ator só entra se a pronúncia não sair sem ela.
                entonacao = None if l.get("guia_so_se_preciso") else guia_extra
                outra = None
                if isinstance(perfil, dict):
                    outra = next((perfil[e] for e in ("natural", "tenso") if e in perfil and perfil[e] != ref), None)
                # Esgota a referência do registro pedido antes de trocar de voz.
                configuracoes = [(ref, entonacao)]
                # Fala intensa: antes de trocar de referência, a voz intensa sem a guia do ator.
                # A guia é o que mais atrapalha a pronúncia; a referência é o que dá a emoção.
                if ex >= FALA_INTENSA and entonacao is not None:
                    configuracoes.append((ref, None))
                if outra:
                    combinacoes = [(ref, guia_extra), (outra, None), (outra, guia_extra)]
                else:
                    # Sem alternativa, mantenha a segunda tentativa com sementes novas.
                    combinacoes = [(ref, None), (ref, guia_extra)]
                for ref_, guia_ in combinacoes:
                    if not ref_:
                        continue
                    repetida = any(c[0] == ref_ and (c[1] is None) == (guia_ is None) for c in configuracoes)
                    # A mesma combinação só se repete uma vez, com outras sementes: são "novas tomadas".
                    if not repetida or (len(configuracoes) == 1 and guia_ is None and entonacao is None):
                        configuracoes.append((ref_, guia_))
                if not conferente:
                    configuracoes = configuracoes[:1]
            reserva = []
            if a.neural and l.get("audio_reserva"):
                p = Path(l["audio_reserva"])
                if p.is_file():
                    reserva = [("reserva", ler(p))]

            detalhes = {}
            ancora = perfil.get("natural") if perfil else None
            if ancora and identidade and ancora not in ancoras:
                ancoras[ancora] = identidade(ler(ancora))
            guia_limpa = fala_original if l.get("guia_de_voz", True) else None
            audicao = Audicao(guia_limpa, identidade, ancoras.get(ancora))
            contextos = ({p: contexto_voz(p, guia_limpa) for p in {c[0] for c in configuracoes}}
                         if a.neural else {})

            def gravar(dito, marca, cfg, primeira):
                """Tomadas de um texto numa configuração (referência, guia). Numera a partir de `primeira`."""
                ref_, guia_ = configuracoes[cfg]
                opcoes = []
                curta = len(dito.split()) <= 2
                # Fala curta é onde o sintetizador mais erra: três tomadas na primeira leva.
                quantas = max(a.tomadas, 3) if curta and conferente and cfg == 0 else a.tomadas
                for j in range(quantas):
                    nome = f"{i}{marca}_t{primeira+j}"
                    intensidade_j = round(float(np.clip(ex + [0, -.07, .06][j % 3], .30,
                                                        1. if medida is not None else .80)), 2)
                    expressoes[nome] = intensidade_j
                    # Sem conferência, a segunda tomada fica sem a guia: costuma sair mais
                    # curta e serve quando a guiada não cabe. Com conferência, a
                    # configuração seguinte cumpre esse papel.
                    guiar = guia_ is not None and (conferente is not None or j != 1)
                    if guiar:
                        guiadas.add(nome)
                    try:
                        x = sintetizador.gerar(para_a_voz(dito), ref_, intensidade_j, pasta/"trechos"/f"{nome}.wav",
                                               101 + 3*k + j + 50*len(marca) + 1000*cfg,
                                               **({"estilo": guia_} if guiar else {}))
                    except ValueError as err:
                        avisos.append(f"{nome} recusada. {err}")
                        continue
                    detalhes[nome] = dict(texto=dito, referencia=Path(ref_).name if ref_ else None,
                                          contexto_voz=contextos[ref_], guiada=guiar)
                    if ref_ == ref:
                        casadas.add(nome)
                    if conferente:
                        notas[nome], ouvidos[nome] = conferente.conferir(x, dito)
                        # Som inventado antes ou depois do texto: corta só ele, se o resto continuar valendo.
                        if hasattr(conferente, "aparar") and any(
                                p.startswith("a mais") for p in analisar(dito, ouvidos[nome])[1]):
                            limpa, tirado = conferente.aparar(x, dito)
                            if tirado > .05:
                                nota_, ouvido_ = conferente.conferir(limpa, dito)
                                if nota_ >= notas[nome]:
                                    x, notas[nome], ouvidos[nome] = limpa, nota_, ouvido_
                                    salvar(pasta/"trechos"/f"{nome}.wav", x)
                                    detalhes[nome]["som_cortado_s"] = round(tirado, 2)
                        detalhes[nome].update(palavras=notas[nome], ouvido=ouvidos[nome])
                    opcoes.append((nome, x))
                return opcoes

            def arquivos_prontos():
                if a.wavs:
                    arquivos = [a.wavs/f"{i}.wav", *sorted(a.wavs.glob(f"{i}_t*.wav"))]
                elif fonte.is_dir() and not l.get("pending_audio"):
                    h = l.get("audio_hash") or ""
                    arquivos = [fonte/"audio_cache"/f"{h}.wav"] if re.fullmatch(r"[\w-]+", h) else []
                else:
                    arquivos = []
                return [(p.stem, ler(p)) for p in arquivos if p.is_file()]

            fracas, medidas, vida = set(), set(), {}

            def decidir(opcoes, dito, minimo, teto):
                for nome_, x_ in opcoes:
                    audicao.medir(nome_, x_)
                if medir_tom and (a.neural or guia_limpa is not None):
                    # Tomada que pula de grave para agudo perde a vez para uma de tom firme.
                    for nome_, x_ in opcoes:
                        if nome_ not in medidas:
                            medidas.add(nome_)
                            if len(x_) >= .09 * SR and medir_tom(x_) > OSCILA:
                                fracas.add(nome_)
                            if (a.neural and ex >= FALA_INTENSA and audicao.curva is None
                                    and len(x_) >= .09 * SR and blocos(x_)):
                                vida[nome_] = medir_vida(recorte(x_))
                # Fala intensa: entre as tomadas com a referência certa, a vez é das que têm
                # pelo menos três quartos da variação de tom da mais viva.
                vivas = None
                if vida:
                    daqui = [vida.get(o[0], 0) for o in opcoes if o[0] in casadas]
                    if daqui and max(daqui) > 0:
                        vivas = {o[0] for o in opcoes if o[0] in casadas and vida.get(o[0], 0) >= .75 * max(daqui)}
                # Fala curta com alguma tomada entendida por inteiro: só essas concorrem.
                # Sem isso, a que saiu "O dirijo" ganha de "Eu dirijo" por caber sem acelerar.
                if len(dito.split()) < JULGAVEL and minimo and any(
                        notas.get(o[0], 0) >= limiar(APROVA, 1) for o in opcoes):
                    minimo = APROVA
                (c, nome, x, y, info, alertas), extras = selecionar(
                    opcoes, notas, minimo, len(dito.split()), n, g, teto, guiadas, fracas,
                    casadas if a.neural else None, vivas, audicao)
                if nome in fracas:
                    extras = extras + ["Tom instável nesta tomada. Ouça no painel."]
                return (c, nome, x, y, info, alertas), extras

            # 1. O texto do roteiro. 2. Se não couber, versões mais curtas dele.
            # 3. Se ainda não couber, a fala entra assim mesmo e o conflito fica avisado.
            tentativas = [(texto, "")]
            if a.neural:
                # Versões mais curtas que vieram com o roteiro (da revisão de tradução).
                for m, v in enumerate(l.get("alternativas") or []):
                    if isinstance(v, str) and v.strip() and v.strip() not in [t for t, _ in tentativas]:
                        tentativas.append((v.strip(), f"_a{m+1}"))
            # Com as alternativas já conferidas contra o inglês, as versões por regra vieram junto.
            if a.neural and getattr(a, "encurtar", False) and not l.get("alternativas_conferidas"):
                from encurtar import versoes
                for m, v in enumerate(versoes(tentativas[-1][0])[-2:]):
                    if v not in [t for t, _ in tentativas]:
                        tentativas.append((v, f"_c{m+1}"))
            todas, por_texto, sobra, erro, achou = [], [], None, None, None
            necessaria = max(a.aceleracao_maxima, getattr(a, "aceleracao_necessaria", 0) or 0)
            for dito, marca in tentativas:
                if not a.neural:
                    opcoes = arquivos_prontos()
                    todas += [(o, dito) for o in opcoes]
                    por_texto.append((dito, opcoes))
                    try:
                        achou = decidir(opcoes, dito, 0, a.aceleracao_maxima), dito
                    except ValueError as err:
                        erro = erro or err
                    break
                opcoes = []
                guardada = melhores.obter(r["personagem"], dito, contextos[ref]) if melhores else None
                if guardada:
                    # A escolhida numa rodada anterior concorre com as novas, com a nota medida de novo.
                    nome_ = f"{i}{marca}_anterior"
                    salvar(pasta/"trechos"/f"{nome_}.wav", guardada[0])
                    opcoes.append((nome_, guardada[0]))
                    todas.append((opcoes[-1], dito))
                    detalhes[nome_] = dict(texto=dito, referencia=guardada[1].get("referencia"),
                                           contexto_voz=contextos[ref], guiada=bool(guardada[1].get("guiada")), anterior=True)
                    if ref:
                        casadas.add(nome_)
                    expressoes[nome_] = ex
                    if guardada[1].get("guiada"):
                        guiadas.add(nome_)
                    if conferente:
                        notas[nome_], ouvidos[nome_] = conferente.conferir(guardada[0], dito)
                        detalhes[nome_].update(palavras=notas[nome_], ouvido=ouvidos[nome_])
                        try:
                            # Continua aprovada, cabe e foi gravada com a referência que a
                            # emoção da fala pede: não precisa gerar nada.
                            if nome_ in casadas:
                                escolha = decidir(opcoes, dito, APROVA, a.aceleracao_maxima)
                                if nome_ not in fracas:
                                    achou = escolha, dito
                        except ValueError:
                            pass
                novas_ate = len(opcoes)
                for cfg in range(len(configuracoes)):
                    if achou:
                        break
                    novas = gravar(dito, marca, cfg, len(opcoes) - novas_ate + 1)
                    opcoes += novas
                    todas += [(o, dito) for o in novas]
                    if not conferente:
                        break
                    try:
                        achou = decidir(opcoes, dito, APROVA, a.aceleracao_maxima), dito
                        # Aprovação só com a voz que não combina: antes de aceitar,
                        # a referência pedida ganha mais uma chance.
                        if achou[0][0][1] not in casadas and \
                                cfg + 1 < len(configuracoes) and configuracoes[cfg + 1][0] == ref:
                            reserva_de_emocao, achou = achou, None
                            continue
                        break
                    except ValueError as err:
                        erro = erro or err
                    # A pronúncia saiu aprovada e mesmo assim não coube: outra referência
                    # não muda isso; o que resolve é o texto mais curto.
                    if opcoes and max(notas[o[0]] for o in opcoes) >= limiar(APROVA, len(dito.split())):
                        break
                    # "Comparar com outras tomadas": só vale a nota média depois de outra configuração.
                    if cfg >= 1:
                        try:
                            achou = decidir(opcoes, dito, COMPARA, a.aceleracao_maxima), dito
                            break
                        except ValueError:
                            pass
                por_texto.append((dito, opcoes))
                if achou:
                    break
                if a.neural and not opcoes and not reserva:
                    erro = erro or ValueError("Nenhuma tomada neural utilizável.")
                    continue
                if not conferente or len(configuracoes) == 1:
                    try:
                        achou = decidir(opcoes, dito, COMPARA if conferente else 0, a.aceleracao_maxima), dito
                        break
                    except ValueError as err:
                        erro = erro or err
            # Nada aprovado em 1,08×. Em ordem: um pouco mais rápido com boa pronúncia;
            # a voz de reserva, que diz o texto; e só então pronúncia mediana, avisada.
            def varrer(minimo, teto):
                for dito_, opcoes_ in por_texto:
                    try:
                        res, extras_ = decidir(opcoes_, dito_, minimo, teto)
                        return (res, extras_ + ([DUVIDA] if minimo == REFAZ else [])), dito_
                    except ValueError:
                        pass
                return None

            if not achou and a.neural:
                # Antes de acelerar mais: as mesmas tomadas com as pausas internas encurtadas.
                for n_texto, (dito_, opcoes_) in enumerate(por_texto):
                    enxutas = []
                    for nome_, x_ in opcoes_:
                        try:
                            y_, tirado = compactar(recorte(x_))
                        except ValueError:
                            continue
                        if tirado >= .06:
                            novo = nome_ + "_enxuta"
                            enxutas.append((novo, y_))
                            salvar(pasta/"trechos"/f"{novo}.wav", y_)
                            detalhes[novo] = dict(detalhes.get(nome_, {}), pausas_encurtadas_s=round(tirado, 2))
                            expressoes[novo] = expressoes.get(nome_, ex)
                            if nome_ in notas:
                                notas[novo], ouvidos[novo] = conferente.conferir(y_, dito_)
                                detalhes[novo].update(palavras=notas[novo], ouvido=ouvidos[novo])
                            if nome_ in casadas:
                                casadas.add(novo)
                            if nome_ in guiadas:
                                guiadas.add(novo)
                            if nome_ in fracas:
                                fracas.add(novo)
                            medidas.add(novo)
                    por_texto[n_texto] = (dito_, opcoes_ + enxutas)
                    todas += [(o, dito_) for o in enxutas]
                achou = varrer(COMPARA if conferente else 0, a.aceleracao_maxima)
            if not achou and conferente and necessaria > a.aceleracao_maxima:
                achou = varrer(COMPARA, necessaria)
            if not achou and reserva:
                try:
                    achou = escolher_com_folga([], reserva, n, g, necessaria), texto
                except ValueError as err:
                    erro = erro or err
            # Fala de uma ou duas palavras em que alguma tomada foi entendida: a tomada que o
            # reconhecedor ouviu como outra coisa não passa na frente dela só por ser mais curta.
            # A entendida entra pelo último recurso, um pouco mais rápida e avisada.
            entendida = len(texto.split()) < JULGAVEL and getattr(a, "nunca_descartar", False) and any(
                notas.get(o[0], 0) >= limiar(APROVA, len(d.split())) for o, d in todas)
            if not achou and conferente and not entendida:
                achou = varrer(REFAZ, a.aceleracao_maxima) or \
                    (varrer(REFAZ, necessaria) if necessaria > a.aceleracao_maxima else None)
            if achou:
                ((_, nome, x, y, info, alertas), extras), dito = achou
                if dito != texto:
                    r.update(texto_original=texto, texto=dito)
                    extras = extras + [f"Texto encurtado para caber. Era: «{texto}»"]
            else:
                if not (todas and getattr(a, "nunca_descartar", False)):
                    if todas:
                        salvar(pasta/"trechos"/f"{i}_antes.wav", todas[0][0][1])
                    raise erro or ValueError("Nenhuma tomada. Forneça WAV ou ative a síntese.")
                # Nunca descartar: fica a melhor disponível. Primeiro a que diz o texto,
                # depois a mais curta. Entra começando com o ator e seguindo além da janela.
                def ordem(item):
                    (nome_, x_), dito_ = item
                    tamanho = len(dito_.split())
                    nota = notas.get(nome_, 1.)
                    degrau = 0 if nota >= limiar(APROVA, tamanho) else 1 if nota >= limiar(COMPARA, tamanho) \
                        else 2 if nota >= limiar(REFAZ, tamanho) else 3
                    return (degrau, len(recorte(x_)))
                (nome, x), dito = min(todas, key=ordem)
                fala, extras_do_aperto = recorte(x), []
                proxima = round(linhas[k+1]["start"]*SR) if k + 1 < len(linhas) else total
                taxa = min(necessaria, max(1., len(fala) / n))
                cabe_antes = max(1, proxima - round(.08*SR) - ini)
                if len(fala) / taxa > cabe_antes:
                    # Ainda entraria na fala seguinte: as pausas de dentro da fala encolhem
                    # antes de qualquer aceleração a mais ("Por quê? Louca?" tem meio segundo
                    # de pausa entre as duas perguntas).
                    justa, tirado = compactar(fala, PAUSA_MINIMA)
                    if tirado > .02:
                        fala = justa
                        extras_do_aperto = [f"Pausas internas encurtadas em {tirado:.2f} s para caber.".replace(".", ",", 1)]
                        taxa = min(necessaria, max(1., len(fala) / n))
                if len(fala) / taxa > cabe_antes:
                    taxa = min(necessaria, len(fala) / cabe_antes + .01)
                fala = dinamica(tempo(fala, taxa) if taxa > 1.005 else fala, g)
                passa = (ini + len(fala) - fim) / SR
                invade = (ini + len(fala) - proxima) / SR
                y = np.zeros(n, "f")
                y[:min(n, len(fala))] = fala[:n]
                sobra = fala[n:]
                info = dict(taxa=round(float(taxa), 4), folga_ms=-round(passa*1000),
                            blocos=len(blocos(fala)), ultimo_recurso=True)
                alertas, extras = [], []
                if passa > 0:
                    info["passa_da_janela_s"] = round(passa, 5)
                    extras.append(f"Não coube: passa {max(1, round(passa*1000))} ms do tempo da fala.")
                else:
                    extras.append("Tomada de último recurso. Confira a pronúncia e o encaixe.")
                extras += extras_do_aperto
                if invade > .02:
                    extras.append(f"Conflito: entra {invade:.2f} s na fala seguinte. Revise o texto.".replace(".", ",", 1))
                    r["conflito"] = True
                if nome in notas and notas[nome] < limiar(COMPARA, len(dito.split())):
                    extras.append(DUVIDA)
                if dito != texto:
                    r.update(texto_original=texto, texto=dito)
                    extras.append(f"Texto encurtado para caber. Era: «{texto}»")
            if a.neural and len(por_texto) > 1 or (a.neural and "passa_da_janela_s" in info):
                # Por que cada versão do texto ficou ou não ficou.
                tentados = []
                for dito_, opcoes_ in por_texto:
                    if dito_ == dito:
                        tentados.append(dict(texto=dito_, motivo="usada"))
                        continue
                    motivo = diagnostico(
                        [(notas.get(nome_, 1.), len(recorte(x_)) / SR) for nome_, x_ in opcoes_],
                        len(dito_.split()), n / SR, necessaria)
                    tentados.append(dict(texto=dito_, motivo=motivo))
                r["textos_tentados"] = tentados
            medidas_voz = {k_: v for k_, v in audicao.medidas.items() if v}
            if medidas_voz:
                r["interpretacoes"] = medidas_voz
            if detalhes:
                r["tomadas"] = detalhes
                r["configuracoes_tentadas"] = len({(d["referencia"], d["guiada"]) for d in detalhes.values()})
            if nome in detalhes:
                r["referencia"] = detalhes[nome]["referencia"]
                r["contexto_voz"] = detalhes[nome]["contexto_voz"]
                if detalhes[nome].get("anterior"):
                    r["tomada_de_rodada_anterior"] = True
                elif melhores and not info.get("ultimo_recurso"):
                    melhores.guardar(r["personagem"], r["texto"], pasta/"trechos"/f"{nome}.wav",
                                     palavras=notas.get(nome), referencia=detalhes[nome]["referencia"],
                                     contexto=r["contexto_voz"], guiada=detalhes[nome]["guiada"], origem=pasta.name)
            if nome in notas:
                r["faixa"] = faixa(notas[nome], len(r["texto"].split()))
            if a.neural:
                avisos.append("Confira pronúncia, palavras e interpretação")
            if nome in guiadas:
                r["entonacao_guiada"] = True
            if nome in notas:
                r["palavras"], r["ouvido"] = notas[nome], ouvidos[nome]
                extras = [f"{DUVIDA}: «{ouvidos[nome]}»" if e == DUVIDA else e for e in extras]
            avisos.extend(alertas + extras)
            if g is not None:
                bb = blocos(g, pausa=24)
                if bb:
                    r["guia_inicio_ms"] = round(bb[0][0]*1000/SR)
                    r["guia_fim_ms"] = round(bb[-1][1]*1000/SR)
                    voz = blocos(y, pausa=24)
                    if voz:
                        r["desvio_inicio_ms"] = round((voz[0][0]-bb[0][0])*1000/SR)
                        r["desvio_fim_ms"] = round((voz[-1][1]-bb[-1][1])*1000/SR)
            salvar(pasta/"trechos"/f"{i}_antes.wav", x)
            salvar(pasta/"trechos"/f"{i}_depois.wav", y)
            trilha[ini:fim] = y
            if sobra is not None and len(sobra):
                # O que passa da janela vai para uma pista à parte: a fala seguinte
                # escreve na janela dela sem apagar este fim.
                ate = min(total, fim + len(sobra))
                sobras[fim:ate] += sobra[:ate-fim]
            # Só a montagem bem-sucedida ocupa a janela. Uma recusa não bloqueia a próxima.
            fim_anterior = fim
            r.update(info, tomada=nome, bruto_ms=round(len(x)*1000/SR), audio=True)
            if a.neural and para_a_voz(r["texto"]) != r["texto"]:
                # O que a voz recebeu não é o que a legenda mostra ("tô" é dito "estou").
                r["texto_para_a_voz"] = para_a_voz(r["texto"])
                avisos.append(f"A voz recebeu «{r['texto_para_a_voz']}»: o modelo não diz a forma falada.")
            if a.neural and nome in detalhes:
                # Compatibilidade emocional: a referência usada é a que a intensidade pede?
                # E quanto o tom da tomada varia, ao lado do quanto varia o do ator.
                r["referencia_da_tomada"] = detalhes[nome].get("referencia")
                r["referencia_compativel"] = nome in casadas
                if medir_vida:
                    r["entonacao_st"] = round(medir_vida(recorte(x)), 2)
                    if fala_original is not None:
                        r["entonacao_do_ator_st"] = round(medir_vida(fala_original), 2)
                if not r["referencia_compativel"]:
                    avisos.append("Referência alternativa selecionada. Confira o registro e a pronúncia.")
            if a.neural and nome in expressoes:
                r["expressao"] = expressoes[nome]
                r["entonacao_guiada"] = bool(r.get("entonacao_guiada"))
            elif a.neural:
                r["entonacao_guiada"] = False
            quant += 1
            r["estado"] = "conferir" if avisos else "encaixada"
        except (ValueError, RuntimeError, OSError) as err:
            r["estado"] = "pendente"
            avisos.append(str(err))
    if quant and (a.ajustar_timbre or seguir):
        filtros, elegiveis = perfis(linhas, relatorio, trilha, original)
        for l, r in zip(linhas, relatorio):
            if not r["audio"] or "passa_da_janela_s" in r:
                # A fala que passa da janela tem o fim em outra pista: ajustar só o
                # começo mudaria o tom no meio dela.
                continue
            ini, fim = (round(l[k]*SR) for k in ("start", "end"))
            filtro = filtros.get(r["personagem"])
            if filtro is None or r["id"] not in elegiveis:
                if not l.get("guia_de_voz", True):
                    motivo = "guia de voz descartada"
                elif "guia_inicio" in l:
                    motivo = "janela redistribuída"
                elif r["id"] not in elegiveis:
                    motivo = "guia incompleta ou sobreposta"
                else:
                    motivo = "sem filtro confiável para o personagem"
                r["timbre"] = dict(aplicado=False, motivo=motivo)
                r["avisos"].append(f"Timbre mantido. Motivo registrado ({motivo}).")
                r["estado"] = "conferir"
                continue
            o_ini, o_fim = trecho_do_ator(l)
            # A melodia só se copia quando a fala está no lugar do ator; movida, só o timbre.
            y, dados = ajustar(trilha[ini:fim], original[o_ini:o_fim], filtro, l.get("semitons", 0),
                               seguir=seguir and (o_ini, o_fim) == (ini, fim))
            r["timbre"] = dados
            if not dados["aplicado"]:
                r["avisos"].append(dados["motivo"])
                r["estado"] = "conferir"
                continue
            trilha[ini:fim] = y
            salvar(pasta/"trechos"/f"{r['id']}_depois.wav", y)
    if quant and medir_tom and (a.neural or a.wavs):
        # O encaixe e a equalização também podem alterar a estabilidade medida.
        for l, r in zip(linhas, relatorio):
            if not r["audio"] or "passa_da_janela_s" in r or r.get("fim_ms", 0) < 90:
                continue
            ini, fim = (round(l[k]*SR) for k in ("start", "end"))
            if fim-ini < .09 * SR:
                continue
            oscilacao = medir_tom(trilha[ini:fim])
            r["oscilacao_final"] = round(oscilacao, 4)
            r["tom_instavel_final"] = oscilacao > OSCILA
            if r["tom_instavel_final"]:
                r["avisos"].append("Tom instável após o encaixe. Ouça a versão final.")
                r["estado"] = "conferir"
    if quant and conferente:
        for l, r in zip(linhas, relatorio):
            if not r["audio"] or "passa_da_janela_s" in r:
                # O fim em outra pista pode coincidir com fala vizinha.
                continue
            if not (r.get("taxa", 1) > 1.005 or r.get("timbre", {}).get("aplicado")
                    or r.get("ultimo_recurso") or r.get("tomada") == "reserva"):
                continue
            ini, fim = (round(l[k]*SR) for k in ("start", "end"))
            nota_final, ouvido_final = conferente.conferir(trilha[ini:fim], r["texto"])
            r.update(palavras_finais=nota_final, ouvido_final=ouvido_final,
                     faixa_final=faixa(nota_final, len(r["texto"].split())))
            if r["faixa_final"] != "aprovada":
                r["avisos"].append(f"Revise o áudio após o encaixe. O reconhecedor ouviu «{ouvido_final}».")
                r["estado"] = "conferir"
    if quant:
        trilha += sobras
        pico = max(1., float(np.max(np.abs(trilha)))/.97)
        trilha /= pico
        salvar(pasta/"previa.wav", trilha)
    json_gravar(pasta/"relatorio.json", relatorio)
    if a.video and quant:
        # Segunda faixa opcional do arquivo de entrada para comparação, sem misturar.
        ff("-i", a.video.resolve(), "-i", pasta/"previa.wav",
           "-map", "0:v:0", "-map", "1:a:0", "-map", "0:a:0?",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-filter:a:0", "apad",
           "-shortest", "-disposition:a:0", "default", "-disposition:a:1", "0",
           "-metadata:s:a:0", "title=DubExpress - previa de voz por IA",
           "-metadata:s:a:1", "title=Audio de comparacao",
           *([ "-t", f"{total/SR:.6f}" ] if a.limite else []), pasta/"comparar.mp4")
    if a.neural and getattr(a, "cache", None):
        print(f"Tomadas: {sintetizador.geradas} geradas, {sintetizador.reaproveitadas} reaproveitadas do cache.")
    from painel import publicar
    publicar(relatorio, pasta, quant)
    print(f"{quant}/{len(linhas)} falas na prévia. Painel: {pasta/'painel.html'}")
    return 0 if a.roteiro or quant == len(linhas) else 2


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("fonte", type=Path, help="Pasta Dub, roteiro JSON, SRT ou vídeo com legenda PT")
    p.add_argument("saida", type=Path, help="Pasta nova")
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--neural", action="store_true", help="Síntese local com Chatterbox")
    modo.add_argument("--roteiro", action="store_true", help="Só analisar texto e tempos")
    modo.add_argument("--wavs", type=Path, help="Pasta com ID.wav ou ID_t1.wav, ID_t2.wav…")
    p.add_argument("--limite", type=int, choices=range(1, 100001), metavar="N")
    p.add_argument("--video", type=Path, help="MP4 com imagem de referência para a prévia")
    p.add_argument("--guia", type=Path, help="Voz original isolada, sincronizada com o vídeo")
    p.add_argument("--vozes", type=Path, help="Mapa de referências próprio ou autorizado")
    p.add_argument("--autorizo-vozes", action="store_true")
    p.add_argument("--tomadas", type=int, choices=[1, 2, 3], default=2)
    p.add_argument("--seguir-melodia", action="store_true",
                   help="Ativa o ajuste de timbre e aproxima a subida ou descida do tom da guia")
    p.add_argument("--ajustar-timbre", action="store_true",
                   help="Equalização por personagem usando a guia de voz isolada")
    p.add_argument("--modelo-onnx", type=Path, help="Pasta local do Chatterbox Multilingual ONNX (CPU)")
    p.add_argument("--entonacao", action="store_true",
                   help="Com --modelo-onnx e guia, a fala original orienta o ritmo e a melodia")
    p.add_argument("--cache", type=Path, metavar="PASTA",
                   help="Guarda as tomadas e reaproveita as que não mudaram na rodada seguinte")
    p.add_argument("--aceleracao-necessaria", type=float, metavar="X",
                   help="Segundo limite de velocidade, usado só quando nada coube no primeiro (ex.: 1.15)")
    p.add_argument("--melhores", type=Path, metavar="PASTA",
                   help="Guarda a tomada escolhida de cada fala e a põe para concorrer na rodada seguinte")
    p.add_argument("--encurtar", action="store_true",
                   help="Se a fala não couber, tentar versões mais curtas do texto")
    p.add_argument("--nunca-descartar", action="store_true",
                   help="A fala que não cabe entra assim mesmo, com o conflito avisado")
    p.add_argument("--conferir", type=Path, metavar="PASTA",
                   help="Reconhecedor que confere as palavras de cada tomada (requirements-conferencia.txt)")
    p.add_argument("--aceleracao-maxima", type=float, default=LIMITE, metavar="X",
                   help="Último recurso quando nada cabe em 1,08× (de 1.08 a 1.30)")
    p.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    return p


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--baixar-modelo"]:
            from neural import Neural
            Neural("cpu", baixar=True)
            print("Modelo preparado.")
        else:
            sys.exit(executar(parser().parse_args()))
    except (ValueError, KeyError, RuntimeError, OSError, ImportError) as e:
        sys.exit(f"DubExpress: {e}")

