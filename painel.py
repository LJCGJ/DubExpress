from html import escape


def tempo(s):
    return f"{int(s//60):02}:{s%60:05.2f}"


def publicar(linhas, pasta, quant, resumo):
    alertas = sum(bool(r["avisos"]) for r in linhas)
    def audio(nome, titulo):
        if not (pasta/nome).is_file():
            return ""
        return f'<label>{titulo}<audio preload="none" controls src="{escape(nome)}"></audio></label>'
    topo = f"""<header><b>DUB EXPRESS &nbsp; / &nbsp; ESTÚDIO LOCAL</b>
    <h1>Revisão das falas</h1><p>{len(linhas)} falas &nbsp; · &nbsp; {alertas} com aviso &nbsp; · &nbsp; {quant} na prévia</p>"""
    if quant:
        topo += audio("previa.wav", "Voz isolada · confira os trechos antes de usar")
    if quant < len(linhas):
        topo += "<p>Prévia parcial com silêncio nas pendências.</p>" if quant else "<p>Sem áudio montado. Consulte as janelas e os avisos abaixo.</p>"
    topo += f'<p>{resumo["tomadas_reutilizadas"]} tomadas reutilizadas</p>'
    topo += '<details><summary>Elenco e sincronia por personagem</summary><ul>'
    for g in resumo["personagens"]:
        nome = escape(str(g["nome"] or g["id"] or "Sem personagem"))
        topo += (f'<li><b>{nome}</b> · {g["falas"]} falas · {g["confirmar"]} a confirmar'
                 f' · {g["pendentes"]} pendentes · {g["preservadas"]} preservadas')
        if g["medidas"]:
            topo += (f' · desvio médio absoluto em {g["medidas"]} falas com guia'
                     f' · início {g["inicio_ms"]} ms · fim {g["fim_ms"]} ms')
        topo += '</li>'
    topo += '</ul></details>'
    if resumo["sem_transcricao"]:
        topo += '<details class="aviso"><summary>Possíveis falas sem transcrição</summary>'
        topo += " · ".join(f"{tempo(a)} – {tempo(b)}" for a,b in resumo["sem_transcricao"])
        topo += '</details>'
    topo += """</header><nav><input type="search" placeholder="Buscar personagem ou texto" id="busca">
    <button id="duvida" aria-pressed="false">Confirmar personagem</button>
    <button id="modo" aria-pressed="false">Só com avisos</button></nav>"""
    itens = []
    for r in linhas:
        i = escape(r["id"])
        avisos = " ".join(escape(t) for t in r["avisos"])
        estado = escape(r["estado"])
        dados = f'{r["cps"]} caracteres/s &nbsp; · &nbsp; {escape(r["estilo"])}'
        if r["voz_projeto"]:
            dados += " · voz no projeto " + escape(str(r["voz_projeto"]))
        if r.get("reutilizadas"):
            dados += f' · {len(r["reutilizadas"])} tomadas reutilizadas'
        if "ganho_db" in r:
            dados += f' · volume {r["ganho_db"]:+.1f} dB'
        if r.get("timbre", {}).get("aplicado"):
            dados += f' · ajuste de {r["timbre"]["semitons"]:+.2f} semitons'
        if "taxa" in r:
            dados += f' &nbsp; · &nbsp; {r["taxa"]:.3f}× &nbsp; · &nbsp; sobra de {r["folga_ms"]} ms &nbsp; · &nbsp; {r["blocos"]} bloco(s)'
        if "desvio_inicio_ms" in r:
            dados += (f' &nbsp; · &nbsp; diferença para a guia no início {r["desvio_inicio_ms"]:+d} ms'
                      f' e no fim {r["desvio_fim_ms"]:+d} ms')
        if "tomada" in r and "expressao_solicitada" in r:
            dados += (f' &nbsp; · &nbsp; tomada {escape(r["tomada"])}'
                      f' &nbsp; · &nbsp; intensidade aplicada {r["expressao"]:.2f}')
        midia = "".join(audio(f"trechos/{i}_{s}.wav", t) for s,t in [
            ("guia","Voz original"), ("antes","Tomada sem ajuste"), ("depois","Dentro da janela")])
        if "grupo_dub" in r:
            midia += audio(f'trechos/{r["grupo_dub"]}_grupo.wav', "Grupo preservado")
        if (pasta/"trechos"/f"{i}_t1.wav").exists():
            extras = "".join(audio(f"trechos/{i}_t{k}.wav", f"Opção {k}") for k in (1,2,3))
            midia += f'<details><summary>Ouvir todas as tomadas</summary>{extras}</details>'
        nome = escape(str(r["nome"] or r["personagem"] or "Sem personagem"))
        if r["nome"]:
            nome += " · " + escape(str(r["personagem"]))
        itens.append(f"""<article data-duvida="{int(r["confirmar_personagem"])}" data-aviso="{int(bool(avisos))}">
        <div class="tempo">{tempo(r['inicio'])} – {tempo(r['fim'])}<br><small>{i} · {estado}</small></div>
        <section><b>{nome}</b>
        <div><small lang="en">{escape(r["original"])}</small></div>
        <h2>{escape(r['texto'])}</h2><small>{dados}</small>
        <div class="aviso">{avisos}</div><div class="som">{midia}</div></section></article>""")
    html = """<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>DubExpress · Revisão</title><style>
    *{box-sizing:border-box}body{background:#0d1721;color:#f2f7fa;font:16px/1.5 system-ui;margin:0 auto;max-width:1150px;padding:24px}
    b,.tempo{color:#69dfc5;font-size:14px;letter-spacing:.04em}h1{font-size:clamp(28px,5vw,46px);margin:.2em 0}
    h2{font-size:20px;margin:6px 0;font-weight:550}small,p,label{color:#b6cada}
    nav{display:flex;flex-wrap:wrap;gap:12px;position:sticky;top:0;padding:15px 0;background:#0d1721}
    input,button{border:1px solid #476175;background:#192a3b;color:inherit;font:inherit;padding:10px;border-radius:8px}
    input{flex:1;min-width:0}button{cursor:pointer}button[aria-pressed=true]{color:#0d1721;background:#69dfc5}
    article{display:grid;grid-template-columns:215px 1fr;gap:12px;border-top:1px solid #314558;padding:22px 0}
    article[hidden]{display:none}.tempo{font-variant-numeric:tabular-nums}.aviso{color:#ffca82;margin-top:6px;font-size:14px}
    .som{display:flex;flex-wrap:wrap;gap:10px}label{display:block;font-size:13px;margin-top:8px}
    audio{display:block;width:250px;height:38px;margin-top:6px}header audio{width:min(100%,620px)}
    @media(max-width:740px){article{grid-template-columns:1fr}body{padding:16px}}
    </style>""" + topo + "".join(itens) + """<script>
    const q=document.querySelector('#busca'),b=document.querySelector('#modo'),d=document.querySelector('#duvida');
    function filtrar(){document.querySelectorAll('article').forEach(a=>a.hidden=
      (d.getAttribute('aria-pressed')==='true'&&a.dataset.duvida==='0')||
      (b.getAttribute('aria-pressed')==='true'&&a.dataset.aviso==='0')||!a.textContent.toLowerCase().includes(q.value.toLowerCase()))}
    q.oninput=filtrar;
    for(const btn of [b,d]) btn.onclick=()=>{btn.setAttribute('aria-pressed',String(btn.getAttribute('aria-pressed')!=='true'));filtrar()};
    document.addEventListener('play',e=>{document.querySelectorAll('audio').forEach(a=>{if(a!==e.target)a.pause()})},true);
    </script></html>"""
    (pasta/"painel.html").write_text(html, encoding="utf-8")

