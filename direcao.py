"""Correções de direção por segmento, com conferência do inglês antes de aplicar."""
from dub import ESTILOS


def aplicar(falas, nomes, plano, duracao):
    """Um ID pode originar partes separadas por réplicas de outros personagens."""
    originais = {f["segment_id"]: f for f in falas}
    if not isinstance(plano, dict) or not plano or plano.keys() - originais.keys():
        raise ValueError("Direção vazia ou com IDs ausentes no projeto.")
    usados = set(originais)
    elenco = {c: nomes.get(c, c) for c in {f.get("character_id") for f in falas} if c}
    elenco.update(nomes)
    saida = [f.copy() for k, f in originais.items() if k not in plano]
    for chave, partes in plano.items():
        original = originais[chave]
        if not isinstance(partes, list) or not partes:
            raise ValueError(f"{chave}: indique uma lista de partes.")
        anterior = -1
        fonte = []
        for i, parte in enumerate(partes):
            if not isinstance(parte, dict) or set(parte) - {"ingles", "texto", "inicio", "fim", "personagem", "estilo"}:
                raise ValueError(f"{chave}: parte inválida.")
            if any(not isinstance(parte.get(k), str) or not parte[k].strip() for k in ("ingles", "texto")):
                raise ValueError(f"{chave}: faltam inglês ou texto.")
            fonte.append(parte["ingles"])
            inicio = parte.get("inicio", original["start"])
            fim = parte.get("fim", original["end"])
            if (type(inicio) not in (float, int) or type(fim) not in (float, int)
                    or not 0 <= inicio < fim <= duracao or not .2 <= round(fim-inicio, 6) <= 90 or inicio < anterior):
                raise ValueError(f"{chave}: janela inválida.")
            anterior = fim
            estilo = parte.get("estilo", "auto")
            if not isinstance(estilo, str) or (estilo != "auto" and estilo not in ESTILOS):
                raise ValueError(f"{chave}: estilo desconhecido.")
            ator = original.get("character_id")
            if "personagem" in parte:
                opcoes = [c for c, nome in elenco.items() if parte["personagem"] in (nome, c)]
                if len(opcoes) != 1:
                    raise ValueError(f"{chave}: personagem desconhecido ou ambíguo.")
                ator = opcoes[0]
            codigo = f"{chave}_p{i+1}" if i else chave
            if i and codigo in usados:
                raise ValueError(f"{codigo}: ID já utilizado.")
            usados.add(codigo)
            f = dict(original, segment_id=codigo, character_id=ator, start=inicio, end=fim,
                     target_text=parte["texto"].strip(), source_text=parte["ingles"].strip(),
                     direcao=True, estilo=estilo, reviewed=True, revisao="direção manual",
                     alternativas=[], alternativas_conferidas=True, pending_audio=True, audio_hash="")
            if ator != original.get("character_id"):
                f["personagem_anterior"] = nomes.get(original.get("character_id"), original.get("character_id"))
            saida.append(f)
        if " ".join(" ".join(fonte).split()) != " ".join((original.get("source_text") or "").split()):
            raise ValueError(f"{chave}: inglês diferente do projeto. Confira a transcrição.")
    saida.sort(key=lambda f: f["start"])
    for a, b in zip(saida, saida[1:]):
        if (a.get("direcao") or b.get("direcao")) and a["end"] > b["start"]:
            raise ValueError(f"Direção sobreposta entre {a['segment_id']} e {b['segment_id']}.")
    return saida
