"""DubExpress. CLI, importação e renderização. Nenhuma escrita no projeto de origem."""
import argparse
import json
import re
from pathlib import Path
import sys

import numpy as np
from conferir import CORTE, LIMPA
from motor import ff, ler, salvar, recorte, posicionar, intensidade, SR, rms, blocos, LIMITE, dinamica, tempo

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


def escolher(opcoes, n, guia, limite=LIMITE, ate_o_fim=False):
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
    return min(resultados, key=lambda item: item[0])


def escolher_com_folga(opcoes, reserva, n, guia, teto, so_na_boca=False):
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
            resultado = escolher(lista, n, guia, limite, ate_o_fim)
        except ValueError as e:
            erro = erro or e
            continue
        return resultado, ([aviso] if aviso else [])
    raise erro or ValueError("Nenhuma tomada. Forneça WAV ou ative a síntese.")


DUVIDA = "O reconhecedor ouviu outra coisa"
# Acima disto, a tomada tem tom demais longe da mediana: soa grave e aguda na mesma fala.
OSCILA = .25
# Até quanto acelerar a fala que não coube, só para ela não invadir a seguinte.
SEM_CONFLITO = 1.25


def escolher_pelas_palavras(opcoes, reserva, notas, julgavel, n, guia, teto, preferidas=()):
    """Como `escolher_com_folga`, dando a vez primeiro às tomadas que dizem o texto.

    1. as que o reconhecedor ouviu sem tropeço (em qualquer frase: desempata);
    2. as aceitáveis e a voz de reserva;
    3. só em frase julgável: as reprovadas, com aviso. Melhor que o silêncio.
    Frase curta não é julgável: nela nenhuma tomada é reprovada.
    """
    certas = [o for o in opcoes if notas.get(o[0], 1) >= CORTE] if julgavel and notas else opcoes
    limpas = [o for o in certas if notas.get(o[0], 0) >= LIMPA]
    # As que seguem a fala original têm a vez, desde que digam o texto.
    primeiras = [o for o in (limpas if notas else certas) if o[0] in preferidas]
    # Primeiro quem termina junto com a boca do ator: as que seguem a fala
    # original, depois as outras. Só então vale avançar sobre o silêncio.
    # Em frase curta a nota não reprova, mas ordena: a mais clara primeiro.
    medias = [o for o in certas if notas.get(o[0], 0) >= CORTE] if notas and not julgavel else []
    for grupo in (primeiras, limpas if notas else certas, medias):
        if grupo:
            try:
                return escolher_com_folga(grupo, [], n, guia, teto, so_na_boca=True)
            except ValueError:
                pass
    if primeiras and len(primeiras) < len(opcoes):
        try:
            return escolher_com_folga(primeiras, [], n, guia, teto)
        except ValueError:
            pass
    if limpas and len(limpas) < len(opcoes):
        try:
            return escolher_com_folga(limpas, [], n, guia, teto)
        except ValueError:
            pass
    try:
        return escolher_com_folga(certas, reserva, n, guia, teto)
    except ValueError:
        if len(certas) == len(opcoes):
            raise
    resultado, extras = escolher_com_folga(opcoes, [], n, guia, teto)
    return resultado, extras + [DUVIDA]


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
    if a.ajustar_timbre:
        if original is None:
            raise ValueError("--ajustar-timbre exige uma guia de voz isolada.")
        for linha in linhas:
            valor = linha.get("semitons", 0)
            if valor != "auto" and (type(valor) not in (int, float) or not -2 <= valor <= 2):
                raise ValueError(f"{linha['segment_id']} tem semitons inválidos. Use -2 a 2 ou auto.")
        from timbre import ajustar, perfis
    if not LIMITE <= a.aceleracao_maxima <= 1.30:
        raise ValueError("--aceleracao-maxima vai de 1.08 a 1.30.")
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
    conferente = None
    if getattr(a, "conferir", None):
        if not a.neural:
            raise ValueError("--conferir exige --neural.")
        from conferir import Conferente
        conferente = Conferente(a.conferir)
    try:
        from timbre import instavel as medir_tom
    except ImportError:
        medir_tom = None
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
            expressoes, notas, ouvidos, guiadas = {}, {}, {}, set()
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
                entonacao = guia_de_entonacao(original, linhas, k) \
                    if a.entonacao and original is not None else None
            reserva = []
            if a.neural and l.get("audio_reserva"):
                p = Path(l["audio_reserva"])
                if p.is_file():
                    reserva = [("reserva", ler(p))]

            def gravar(dito, marca):
                """Tomadas de um texto. `marca` separa as do texto encurtado."""
                opcoes = []
                curta = len(dito.split()) <= 2
                # Fala curta é onde o sintetizador mais erra: ao menos três tomadas para escolher.
                quantas = max(a.tomadas, 3) if curta and conferente else a.tomadas
                for j in range(quantas):
                    nome = f"{i}{marca}_t{j+1}"
                    intensidade_j = round(float(np.clip(ex + [0, -.07, .06][j], .30,
                                                        1. if medida is not None else .80)), 2)
                    expressoes[nome] = intensidade_j
                    # A segunda tomada fica sem a guia: costuma sair mais curta
                    # e serve quando a guiada não cabe.
                    extra = {"estilo": entonacao} if entonacao is not None and j != 1 else {}
                    if extra:
                        guiadas.add(nome)
                    try:
                        x = sintetizador.gerar(dito, ref, intensidade_j,
                                               pasta/"trechos"/f"{nome}.wav", 101 + 3*k+j + 50*len(marca), **extra)
                    except ValueError as err:
                        avisos.append(f"{nome} recusada. {err}")
                        continue
                    opcoes.append((nome, x))
                    if conferente:
                        notas[nome], ouvidos[nome] = conferente.conferir(x, dito)
                # Frases de três palavras ou mais: se o reconhecedor não ouviu o
                # texto em nenhuma tomada, tenta mais uma, sem a guia.
                if conferente and not curta and len(dito.split()) >= 3 and opcoes \
                        and max(notas[o[0]] for o in opcoes) < CORTE:
                    nome = f"{i}{marca}_t{quantas+1}"
                    expressoes[nome] = round(float(np.clip(ex - .1, .30, .80)), 2)
                    try:
                        x = sintetizador.gerar(dito, ref, expressoes[nome],
                                               pasta/"trechos"/f"{nome}.wav", 977 + 3*k + 50*len(marca))
                        opcoes.append((nome, x))
                        notas[nome], ouvidos[nome] = conferente.conferir(x, dito)
                    except ValueError as err:
                        avisos.append(f"{nome} recusada. {err}")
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

            def decidir(opcoes, dito):
                oscilantes = set()
                if a.neural and medir_tom:
                    oscilantes = {nome_ for nome_, x_ in opcoes if medir_tom(x_) > OSCILA}
                argumentos = (reserva, notas, len(dito.split()) >= 3, n, g, a.aceleracao_maxima, guiadas)
                # Tomada que pula de grave para agudo perde a vez para uma de tom firme.
                firmes = [o for o in opcoes if o[0] not in oscilantes]
                try:
                    if not firmes or len(firmes) == len(opcoes):
                        raise ValueError
                    return escolher_pelas_palavras(firmes, *argumentos)
                except ValueError:
                    (c, nome, x, y, info, alertas), extras = escolher_pelas_palavras(opcoes, *argumentos)
                    if nome in oscilantes:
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
            if a.neural and getattr(a, "encurtar", False):
                from encurtar import versoes
                for m, v in enumerate(versoes(tentativas[-1][0])[-2:]):
                    if v not in [t for t, _ in tentativas]:
                        tentativas.append((v, f"_c{m+1}"))
            todas, sobra, erro = [], None, None
            for dito, marca in tentativas:
                opcoes = gravar(dito, marca) if a.neural else arquivos_prontos()
                todas += [(o, dito) for o in opcoes]
                if a.neural and not opcoes and not reserva:
                    erro = erro or ValueError("Nenhuma tomada neural utilizável.")
                    continue
                try:
                    (_, nome, x, y, info, alertas), extras = decidir(opcoes, dito)
                except ValueError as err:
                    erro = erro or err
                    continue
                if dito != texto:
                    r.update(texto_original=texto, texto=dito)
                    extras = extras + [f"Texto encurtado para caber. Era: «{texto}»"]
                break
            else:
                if not (todas and getattr(a, "nunca_descartar", False)):
                    if todas:
                        salvar(pasta/"trechos"/f"{i}_antes.wav", todas[0][0][1])
                    raise erro or ValueError("Nenhuma tomada. Forneça WAV ou ative a síntese.")
                # Nunca descartar: entra a tomada mais curta que diz o texto, do texto mais
                # curto, começando com o ator e seguindo além da janela.
                def ordem(item):
                    (nome_, x_), dito_ = item
                    return (notas.get(nome_, 1) < CORTE and len(dito_.split()) >= 3, len(recorte(x_)))
                (nome, x), dito = min(todas, key=ordem)
                fala = recorte(x)
                proxima = round(linhas[k+1]["start"]*SR) if k + 1 < len(linhas) else total
                taxa = min(a.aceleracao_maxima, max(1., len(fala) / n))
                cabe_antes = max(1, proxima - round(.08*SR) - ini)
                if len(fala) / taxa > cabe_antes:
                    # Só para não falar por cima da fala seguinte, vale acelerar um pouco mais.
                    taxa = min(SEM_CONFLITO, len(fala) / cabe_antes + .01)
                fala = dinamica(tempo(fala, taxa) if taxa > 1.005 else fala, g)
                passa = (ini + len(fala) - fim) / SR
                invade = (ini + len(fala) - proxima) / SR
                y = np.zeros(n, "f")
                y[:min(n, len(fala))] = fala[:n]
                sobra = fala[n:]
                info = dict(taxa=round(float(taxa), 4), passa_da_janela_s=round(passa, 2),
                            folga_ms=-round(passa*1000), blocos=len(blocos(fala)))
                alertas = []
                extras = [f"Não coube: passa {passa:.2f} s do tempo da fala.".replace(".", ",", 1)]
                if taxa > a.aceleracao_maxima + .001:
                    extras.append(f"Acelerada a {taxa:.2f}× para não entrar na fala seguinte.".replace(".", ",", 1))
                if invade > 0:
                    extras.append(f"Conflito: entra {invade:.2f} s na fala seguinte. Revise o texto.".replace(".", ",", 1))
                    r["conflito"] = True
                if dito != texto:
                    r.update(texto_original=texto, texto=dito)
                    extras.append(f"Texto encurtado para caber. Era: «{texto}»")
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
            if a.neural and nome in expressoes:
                r["expressao"] = expressoes[nome]
                r["entonacao_guiada"] = bool(r.get("entonacao_guiada")) and not nome.endswith("_t2")
            elif a.neural:
                r["entonacao_guiada"] = False
            quant += 1
            r["estado"] = "conferir" if avisos else "encaixada"
        except (ValueError, RuntimeError, OSError) as err:
            r["estado"] = "pendente"
            avisos.append(str(err))
    if quant and a.ajustar_timbre:
        filtros, elegiveis = perfis(linhas, relatorio, trilha, original)
        for l, r in zip(linhas, relatorio):
            if not r["audio"] or "passa_da_janela_s" in r:
                # A fala que passa da janela tem o fim em outra pista: ajustar só o
                # começo mudaria o tom no meio dela.
                continue
            ini, fim = (round(l[k]*SR) for k in ("start", "end"))
            filtro = filtros.get(r["personagem"])
            if filtro is None or r["id"] not in elegiveis:
                r["avisos"].append("Timbre mantido. Confira a guia e o personagem.")
                r["estado"] = "conferir"
                continue
            y, dados = ajustar(trilha[ini:fim], original[ini:fim], filtro, l.get("semitons", 0))
            r["timbre"] = dados
            if not dados["aplicado"]:
                r["avisos"].append(dados["motivo"])
                r["estado"] = "conferir"
                continue
            trilha[ini:fim] = y
            salvar(pasta/"trechos"/f"{r['id']}_depois.wav", y)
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
    p.add_argument("--ajustar-timbre", action="store_true",
                   help="Equalização por personagem usando a guia de voz isolada")
    p.add_argument("--modelo-onnx", type=Path, help="Pasta local do Chatterbox Multilingual ONNX (CPU)")
    p.add_argument("--entonacao", action="store_true",
                   help="Com --modelo-onnx e guia, a fala original orienta o ritmo e a melodia")
    p.add_argument("--cache", type=Path, metavar="PASTA",
                   help="Guarda as tomadas e reaproveita as que não mudaram na rodada seguinte")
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

