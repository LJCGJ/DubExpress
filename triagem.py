"""Evidências automáticas para orientar a escuta de uma rodada do modo completo."""
from collections import Counter


def triagem(relatorio, linhas, conflitos, vozes_externas=False):
    por_id = {l["segment_id"]: l for l in linhas}
    personagens = {}
    fila = []
    for r in relatorio:
        i, c = r["id"], r["personagem"]
        l = por_id.get(i, {})
        dados = personagens.setdefault(c, Counter())
        dados["falas"] += 1
        alertas = []

        def incluir(nivel, motivo, acao):
            alertas.append(dict(prioridade=nivel, motivo=motivo, teste=acao))

        if not r["audio"]:
            incluir("P0", "Sem dublagem", "Verificar a última falha no painel e refazer a fala.")
        if i in conflitos:
            incluir("P0", f"Possível sobreposição de {round(conflitos[i]*1000)} ms",
                    "Ouvir com a próxima fala e medir o som ativo antes de alterar a janela.")
        elif r.get("passa_da_janela_s", 0) > 0:
            incluir("P1", f"Excesso de {round(r['passa_da_janela_s']*1000)} ms",
                    "Comparar o fim da fala com o silêncio disponível e testar texto mais curto.")
        if l.get("voz_ambigua"):
            disputa = ", ".join(f"{nome} ({valor:.3f})" for nome, valor in l["voz_ambigua"].items())
            incluir("P1", f"Vozes próximas na atribuição inicial — {disputa}",
                    "Conferir quem fala no original e comparar com duas falas limpas de cada candidato.")
        if l.get("guias_recusadas"):
            dados["guias_recusadas"] += 1
        if l.get("referencia_emergencial") and not vozes_externas:
            incluir("P0", "Referência sintética de emergência",
                    "Revisar o cadastro de voz e fornecer uma referência própria antes de publicar.")
        if r.get("referencia_compativel") is False:
            dados["referencias_alternativas"] += 1
            incluir("P1", "Referência alternativa",
                    "Comparar natural e expressiva com o mesmo texto, semente e tempo.")
        if r.get("tomada") == "reserva":
            incluir("P1", "Áudio sintético de reserva", "Comparar a identidade com as falas vizinhas e conferir o texto.")
        if r.get("tom_instavel_final"):
            dados["tom_instavel"] += 1
            incluir("P1", "Tom instável após o encaixe",
                    "Ouvir antes e depois com a fala anterior do mesmo personagem. Isolar o ajuste de tom.")
        if r.get("palavras_finais") is not None:
            dados["reconferidas"] += 1
        faixa = r.get("faixa_final", r.get("faixa"))
        if faixa in ("rejeitada", "mediana", "comparada"):
            dados["revisar_pronuncia"] += 1
            etapa = "após encaixe" if "faixa_final" in r else "na tomada"
            ouvido = r.get("ouvido_final", r.get("ouvido")) or "sem transcrição"
            incluir("P0" if faixa == "rejeitada" else "P1", f"Reconhecimento {etapa} — «{ouvido}»",
                    "Ouvir sem legenda. Comparar a tomada bruta e a encaixada antes de mudar o texto.")
        if r.get("audio") and not l.get("direcao") and (
                l.get("speaker_status") in ("unknown", "uncertain") or l.get("overlapped")):
            incluir("P2", "Locutor incerto ou áudio simultâneo", "Confirmar a identidade no diálogo original.")
        if alertas:
            fila.append(dict(id=i, personagem=c, inicio=r["inicio"], texto=r["texto"],
                             prioridade=min(a["prioridade"] for a in alertas), alertas=alertas))
    fila.sort(key=lambda f: (f["prioridade"], f["inicio"]))
    return dict(personagens=personagens, fila=fila)
