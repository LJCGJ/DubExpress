"""Conferência dos dados de um projeto Dub, sem gravar na origem."""


def incerta(linha):
    return linha.get("speaker_status") in ("unknown", "uncertain") and not linha.get("reviewed")


def conferir(linha, item, elenco, seguinte):
    personagem = elenco.get(item["personagem"], {})
    item["nome"] = personagem.get("name")
    item["voz_projeto"] = personagem.get("voice_id")
    item["original"] = linha.get("source_text") or ""
    item["confirmar_personagem"] = incerta(linha)
    if incerta(linha):
        item["avisos"].append("Confirme o personagem")
    if elenco and item["personagem"] and not personagem:
        item["avisos"].append("Personagem ausente do elenco do projeto.")
    if linha.get("pending_audio"):
        item["avisos"].append("Áudio anterior pendente de atualização.")
    elif seguinte and (linha.get("dub_end") or 0) > seguinte["start"]:
        item["avisos"].append("A dublagem anterior avançou sobre a próxima fala.")


def resumo(relatorio, meta, limite):
    grupos = {}
    for r in relatorio:
        c = r["personagem"]
        g = grupos.setdefault(c, dict(id=c, nome=r["nome"], voz_projeto=r["voz_projeto"],
                                      falas=0, confirmar=0, pendentes=0, preservadas=0, medidas=0,
                                      inicio_ms=0, fim_ms=0))
        g["falas"] += 1
        g["confirmar"] += int(r["confirmar_personagem"])
        g["pendentes"] += int(r["estado"] == "pendente")
        g["preservadas"] += int(r["estado"] == "preservada")
        if "desvio_inicio_ms" in r:
            g["medidas"] += 1
            for lado in ("inicio_ms", "fim_ms"):
                g[lado] += abs(r["desvio_" + lado])
    for g in grupos.values():
        for lado in ("inicio_ms", "fim_ms"):
            g[lado] = round(g[lado] / g["medidas"]) if g["medidas"] else None
    lacunas = [[a, b] for a, b in meta.get("unrecognized", []) if limite is None or a < limite]
    return dict(personagens=list(grupos.values()), sem_transcricao=lacunas,
                tomadas_reutilizadas=sum(len(r.get("reutilizadas", [])) for r in relatorio))


def grupos_do_dub(fonte, meta, linhas):
    """O Dub soma vozes concorrentes numa só pista. Recupere cada grupo por inteiro."""
    from math import isfinite

    caminho = (fonte/"voice_dubbed.wav").resolve()
    if not caminho.is_relative_to(fonte) or not caminho.is_file():
        raise ValueError("Falta voice_dubbed.wav dentro do projeto Dub.")
    if meta.get("pending_changes") or any(l.get("pending_audio") for l in linhas):
        raise ValueError("Reduble as edições pendentes no Dub antes de preservar o áudio.")
    grupos = []
    for i, l in enumerate(linhas):
        fim = l.get("dub_end")
        if (type(fim) not in (float, int) or not isfinite(fim)
                or not l["start"] < fim <= 4*3600 or l.get("kind") == "singing"):
            raise ValueError("Para preservar, use um projeto de diálogos com dub_end em todas as falas.")
        fim = max(fim, l["end"])
        if grupos and l["start"] < grupos[-1][1]:
            grupos[-1][1] = max(grupos[-1][1], fim)
            grupos[-1][2].append(i)
        else:
            grupos.append([l["start"], fim, [i]])
    return caminho, grupos


def preservar(grupos, linhas, relatorio, trilha, anterior, pasta):
    from motor import SR, salvar, equilibrar

    for inicio, fim, indices in grupos:
        if all(relatorio[i]["audio"] for i in indices):
            # Evite medir duas vozes sobrepostas como referência de volume.
            if len(indices) == 1:
                i = indices[0]
                r = relatorio[i]
                a = round(inicio*SR)
                b = round(r.get("fim_montagem", r["fim"])*SR)
                trecho = anterior[a:round(linhas[i]["dub_end"]*SR)]
                y, ganho = equilibrar(trilha[a:b], trecho)
                if ganho is not None:
                    r["ganho_db"] = ganho
                    trilha[a:b] = y
                    salvar(pasta/"trechos"/(r["id"]+"_depois.wav"), y)
            continue
        # Uma tentativa descartada pode ter usado parte da pausa após o grupo.
        fim = max(fim, *(relatorio[i].get("fim_montagem", 0) for i in indices))
        a, b = round(inicio*SR), round(fim*SR)
        trilha[a:b] = anterior[a:b]
        grupo = relatorio[indices[0]]["id"]
        salvar(pasta/"trechos"/(grupo+"_grupo.wav"), trilha[a:b])
        for i in indices:
            r = relatorio[i]
            # As medidas da nova tentativa não descrevem a voz recuperada.
            for campo in ("desvio_inicio_ms", "desvio_fim_ms", "fim_montagem", "extensao_ms",
                          "timbre", "tomada", "taxa", "folga_ms", "blocos", "inicio_ms", "fim_ms"):
                r.pop(campo, None)
            r.update(audio=True, estado="preservada", grupo_dub=grupo)
            r["avisos"].append("Mantida a versão do Dub neste grupo. Revise antes de publicar.")
            (pasta/"trechos"/(r["id"]+"_depois.wav")).unlink(missing_ok=True)
