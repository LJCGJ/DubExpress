"""DubExpress. CLI, importação e renderização. Nenhuma escrita no projeto de origem."""
import argparse
import json
import re
from pathlib import Path
import sys

import numpy as np
import exportar
import revisao
from tomadas import Tomadas, assinatura
from motor import ff, ler, salvar, recorte, posicionar, intensidade, SR, blocos, espaco_livre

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


def escolher(opcoes, n, guia, extra=0):
    resultados, falhas = [], []
    for nome, audio in opcoes:
        try:
            x = recorte(audio)
            y, info, alertas = posicionar(x, n, guia, extra)
            custo = len(alertas)*1000 + abs(info["folga_ms"]) + (info["taxa"]-1)*1300
            resultados.append((custo, nome, x, y, info, alertas))
        except ValueError as e:
            falhas.append(str(e))
    if not resultados:
        raise ValueError(falhas[0] if falhas else "Nenhuma tomada. Forneça WAV ou ative a síntese.")
    return min(resultados, key=lambda item: item[0])


def executar(a):
    fonte, pasta = a.fonte.resolve(), a.saida.resolve()
    if fonte.is_dir() and pasta.is_relative_to(fonte):
        raise ValueError("Escolha uma pasta de saída fora do projeto Dub.")
    meta, linhas = importar(fonte)
    elenco = {}
    if fonte.is_dir() and (fonte/"characters.json").is_file():
        elenco = {c["character_id"]: c for c in json_ler(fonte/"characters.json")}
    fundo = exportar.fundo_selecionado(a, meta, fonte)
    if not 0 <= a.folga_ms <= 250:
        raise ValueError("A folga deve estar entre 0 e 250 ms.")
    if not 0 <= a.ganho_fundo <= 1 or (not fundo and a.ganho_fundo != .85):
        raise ValueError("Use --ganho-fundo entre 0 e 1 junto com um fundo.")
    if a.versao_modelo is not None and not a.versao_modelo.strip():
        raise ValueError("Indique uma versão dos pesos ou remova --versao-modelo.")
    if (a.reutilizar or a.versao_modelo) and not a.neural:
        raise ValueError("Reaproveitar tomadas exige --neural.")
    if any("continuacao_de" in l for l in linhas):
        if not (a.roteiro or a.neural or a.wavs):
            raise ValueError("Continuação exige uma tomada inteira. Use --wavs ou --neural.")
        linhas = agrupar_continuacoes(linhas)
    if a.preservar_dub:
        if not fonte.is_dir() or a.limite or a.roteiro:
            raise ValueError("--preservar-dub exige a pasta do projeto completo, sem --limite ou --roteiro.")
        caminho, grupos = revisao.grupos_do_dub(fonte, meta, linhas)
        anterior = ler(caminho)
        if round(grupos[-1][1]*SR) > len(anterior):
            raise ValueError("A trilha anterior termina antes das falas. Confira o projeto.")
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
        from timbre import ajustar, perfis, tons_por_personagem
    if a.modelo_onnx:
        if not a.neural or not refs:
            raise ValueError("--modelo-onnx exige --neural e referências de voz.")
        if a.device == "cuda":
            raise ValueError("O adaptador ONNX usa CPU. Escolha --device cpu.")
    sintetizador = None
    banco = Tomadas(a) if a.neural else None
    pasta.mkdir(parents=True)
    json_gravar(pasta/"roteiro.json", linhas)
    total = max(round(l["end"]*SR) for l in linhas)
    if original is not None and not a.limite:
        total = max(total, len(original))
    if a.preservar_dub:
        total = max(total, len(anterior))
    if not a.roteiro:
        trilha = np.zeros(total, "f")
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
        revisao.conferir(l, r, elenco, linhas[k+1] if k+1 < len(linhas) else None)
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
            g = None
            if original is not None:
                if fim > len(original):
                    avisos.append("Guia incompleto nesta janela")
                elif not l.get("overlapped"):
                    g = original[ini:fim]
                    salvar(pasta/"trechos"/f"{i}_guia.wav", g)
            if estilo == "auto":
                ex = intensidade(g) if g is not None else (.64 if texto.endswith("!") else .50)
            elif estilo in ESTILOS:
                ex = ESTILOS[estilo]
            else:
                raise ValueError(f"Estilo não reconhecido: {estilo}")
            expressoes = {}
            opcoes = []
            if a.neural:
                if not texto:
                    raise ValueError("Texto PT-BR vazio")
                perfil = refs.get(r["personagem"])
                ref, usado = referencia_da_fala(perfil, estilo, texto, ex)
                r["referencia_estilo"] = usado
                if ref and any(ref in outro.values() for c, outro in refs.items()
                               if c != r["personagem"]):
                    avisos.append("Gravação compartilhada por personagens diferentes. Confira o timbre.")
                r["expressao_solicitada"] = ex
                r["reutilizadas"] = []
                for j in range(a.tomadas):
                    nome = f"{i}_t{j+1}"
                    intensidade_j = round(float(np.clip(ex + [0, -.07, .06][j], .30, .80)), 2)
                    expressoes[nome] = intensidade_j
                    destino = pasta/"trechos"/f"{nome}.wav"
                    # O ID permanece estável se alguém inserir uma fala antes desta.
                    seed = int(assinatura(i, j)[:8], 16) if banco.habilitado else 101 + 3*k+j
                    dados = (a, nome, r["personagem"], texto, ref, intensidade_j, seed)
                    chave = banco.chave(*dados) if banco.anterior else None
                    x = banco.recuperar(chave, destino)
                    if x is not None:
                        r["reutilizadas"].append(nome)
                    elif sintetizador is None:
                        if a.modelo_onnx:
                            from neural_onnx import NeuralOnnx
                            sintetizador = NeuralOnnx(a.modelo_onnx)
                        else:
                            from neural import Neural
                            sintetizador = Neural(a.device)
                    try:
                        if x is None:
                            x = sintetizador.gerar(texto, ref, intensidade_j, destino, seed)
                        if destino.is_file() and banco.habilitado:
                            banco.registrar(chave or banco.chave(*dados), destino)
                    except ValueError as err:
                        avisos.append(f"{nome} recusada. {err}")
                        continue
                    opcoes.append((nome, x))
                if not opcoes:
                    raise ValueError("Nenhuma tomada neural utilizável.")
                avisos.append("Confira pronúncia, palavras e interpretação")
            else:
                if a.wavs:
                    arquivos = [a.wavs/f"{i}.wav", *sorted(a.wavs.glob(f"{i}_t*.wav"))]
                elif fonte.is_dir() and not l.get("pending_audio"):
                    h = l.get("audio_hash") or ""
                    arquivos = [fonte/"audio_cache"/f"{h}.wav"] if re.fullmatch(r"[\w-]+", h) else []
                else:
                    arquivos = []
                for p in arquivos:
                    if p.is_file():
                        opcoes.append((p.stem, ler(p)))
            try:
                _, nome, x, y, info, alertas = escolher(opcoes, n, g)
            except ValueError:
                # Primeiro tente todas as tomadas no tempo original.
                extra = 0
                if opcoes and a.folga_ms and k+1 < len(linhas) and not l.get("overlapped"):
                    proximo = round(linhas[k+1]["start"]*SR)
                    extra = espaco_livre(fim, proximo, a.folga_ms, original)
                try:
                    if not extra:
                        raise
                    _, nome, x, y, info, alertas = escolher(opcoes, n, g, extra)
                except ValueError:
                    if opcoes:
                        salvar(pasta/"trechos"/f"{i}_antes.wav", opcoes[0][1])
                    raise
                fim = ini + len(y)
                r["fim_montagem"] = fim / SR
            avisos.extend(alertas)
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
            # Só a montagem bem-sucedida ocupa a janela. Uma recusa não bloqueia a próxima.
            fim_anterior = fim
            r.update(info, tomada=nome, bruto_ms=round(len(x)*1000/SR), audio=True)
            if a.neural:
                r["expressao"] = expressoes[nome]
            quant += 1
            r["estado"] = "conferir" if avisos else "encaixada"
        except (ValueError, RuntimeError, OSError) as err:
            r["estado"] = "pendente"
            avisos.append(str(err))
    if banco and banco.habilitado:
        json_gravar(pasta/"tomadas.json", banco.novas)
    if quant and a.ajustar_timbre:
        filtros, elegiveis = perfis(linhas, relatorio, trilha, original)
        tons = tons_por_personagem(linhas, relatorio, trilha, original, elegiveis)
        for l, r in zip(linhas, relatorio):
            if not r["audio"]:
                continue
            ini = round(l["start"]*SR)
            fim = round(r.get("fim_montagem", l["end"])*SR)
            filtro = filtros.get(r["personagem"])
            if filtro is None or r["id"] not in elegiveis:
                r["avisos"].append("Timbre mantido. Confira a guia e o personagem.")
                r["estado"] = "conferir"
                continue
            tom = l.get("semitons", 0)
            if tom == "auto":
                tom = tons.get(r["personagem"], 0)
            y, dados = ajustar(trilha[ini:fim], original[ini:fim], filtro, tom)
            r["timbre"] = dados
            if not dados["aplicado"]:
                r["avisos"].append(dados["motivo"])
                r["estado"] = "conferir"
                continue
            trilha[ini:fim] = y
            salvar(pasta/"trechos"/f"{r['id']}_depois.wav", y)
    if a.preservar_dub:
        revisao.preservar(grupos, linhas, relatorio, trilha, anterior, pasta)
        quant = sum(r["audio"] and r["estado"] != "preservada" for r in relatorio)
    preservadas = sum(r["estado"] == "preservada" for r in relatorio)
    na_previa = quant + preservadas
    if na_previa:
        pico = max(1., float(np.max(np.abs(trilha)))/.97)
        trilha /= pico
        salvar(pasta/"previa.wav", trilha)
    json_gravar(pasta/"relatorio.json", relatorio)
    resumo = revisao.resumo(relatorio, meta, total/SR if a.limite else None)
    json_gravar(pasta/"resumo.json", resumo)
    legenda = exportar.legendar(pasta, relatorio)
    from painel import publicar
    publicar(relatorio, pasta, na_previa, resumo)
    if a.video and na_previa:
        exportar.video(pasta, a.video, fundo, a.ganho_fundo, legenda, total/SR if a.limite else None)
    if resumo["tomadas_reutilizadas"]:
        print(f'{resumo["tomadas_reutilizadas"]} tomadas reutilizadas.')
    if preservadas:
        print(f"{preservadas} falas mantidas da dublagem anterior. Confira os avisos.")
    print(f"{na_previa}/{len(linhas)} falas na prévia. Painel: {pasta/'painel.html'}")
    return 0 if a.roteiro or quant == len(linhas) else 2


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("fonte", type=Path, help="Pasta Dub, roteiro JSON, SRT ou vídeo com legenda PT")
    p.add_argument("saida", type=Path, help="Pasta nova")
    modo = p.add_mutually_exclusive_group()
    modo.add_argument("--neural", action="store_true", help="Síntese local com Chatterbox")
    modo.add_argument("--roteiro", action="store_true", help="Só analisar texto e tempos")
    modo.add_argument("--wavs", type=Path, help="Pasta com ID.wav ou ID_t1.wav, ID_t2.wav…")
    p.add_argument("--preservar-dub", action="store_true",
                   help="Usar a dublagem anterior nos grupos que não couberem (projeto inteiro)")
    p.add_argument("--folga-ms", type=int, default=0, help="Usar até 250 ms da pausa se nenhuma tomada couber")
    p.add_argument("--limite", type=int, choices=range(1, 100001), metavar="N")
    p.add_argument("--video", type=Path, help="MP4 com imagem de referência para a prévia")
    fundo = p.add_mutually_exclusive_group()
    fundo.add_argument("--fundo", type=Path, help="WAV de música e efeitos sem diálogos, desde o início")
    fundo.add_argument("--fundo-projeto", action="store_true", help="Usar fundo separado do projeto Dub")
    p.add_argument("--ganho-fundo", type=float, default=.85, help="Volume do fundo de 0 a 1")
    p.add_argument("--reutilizar", type=Path, help="Saída neural anterior com tomadas.json")
    p.add_argument("--versao-modelo", help="Identificador dos pesos locais para indexar o modelo PyTorch")
    p.add_argument("--guia", type=Path, help="Voz original isolada, sincronizada com o vídeo")
    p.add_argument("--vozes", type=Path, help="Mapa de referências próprio ou autorizado")
    p.add_argument("--autorizo-vozes", action="store_true")
    p.add_argument("--tomadas", type=int, choices=[1, 2, 3], default=2)
    p.add_argument("--ajustar-timbre", action="store_true",
                   help="Equalização por personagem usando a guia de voz isolada")
    p.add_argument("--modelo-onnx", type=Path, help="Pasta local do Chatterbox Multilingual ONNX (CPU)")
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

