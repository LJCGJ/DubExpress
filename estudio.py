"""Atalhos de desktop para os experimentos do DubExpress."""
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

RAIZ = Path(__file__).resolve().parent


def abrir():
    tela = tk.Tk()
    tela.title("DubExpress • laboratório local")
    tela.geometry("740x700")
    tela.minsize(660, 670)
    corpo = ttk.Frame(tela, padding=24)
    corpo.pack(expand=True, fill="both")
    corpo.columnconfigure(0, weight=1)
    ttk.Label(corpo, text="DubExpress", font=("Segoe UI", 22, "bold")).grid(sticky="w")
    ttk.Label(corpo, text="Compare a interpretação e o tempo das falas. A saída fica em uma pasta separada.").grid(sticky="w", pady=8)
    estado = tk.StringVar(value="Escolha um teste. O painel de revisão abre no navegador.")
    botoes = []
    processo = None
    parcial = tk.BooleanVar(value=True)
    usar_guia = tk.BooleanVar(value=False)
    preservar = tk.BooleanVar()
    mixar = tk.BooleanVar()
    folga = tk.BooleanVar()
    ajustar = tk.BooleanVar()
    reutilizar = tk.BooleanVar()
    versao = tk.StringVar()

    def executar(tipo):
        nonlocal processo
        args = []
        destino = RAIZ/"resultados"/datetime.now().strftime("%Y%m%d_%H%M%S")
        if tipo == "piloto":
            fonte = RAIZ/"exemplos"/"piloto.json"
            args = ["--neural"]
        elif tipo == "cache":
            fonte = filedialog.askdirectory(title="Pasta do projeto com segments.json")
        elif tipo == "roteiro":
            fonte = filedialog.askopenfilename(title="Vídeo com legenda PT, SRT ou JSON")
            args = ["--roteiro"]
        else:
            fonte = filedialog.askopenfilename(title="Roteiro JSON", filetypes=[("JSON","*.json")])
            if not fonte:
                return
            if tipo == "neural":
                args = ["--neural"]
                if messagebox.askyesno("Referências", "Usar referências próprias ou autorizadas por personagem?\nEscolha Não para a voz padrão de narrador único."):
                    mapa = filedialog.askopenfilename(title="Mapa JSON de vozes autorizadas", filetypes=[("JSON","*.json")])
                    if not mapa:
                        return
                    args += ["--vozes", mapa, "--autorizo-vozes"]
            else:
                wavs = filedialog.askdirectory(title="Pasta com as tomadas WAV")
                if not wavs:
                    return
                args = ["--wavs", wavs]
        if not fonte:
            return
        if tipo != "roteiro":
            if parcial.get():
                args += ["--limite", "3"]
            if usar_guia.get():
                guia = filedialog.askopenfilename(
                    title="Voz original isolada desde o início do vídeo",
                    filetypes=[("Áudio WAV", "*.wav")])
                if not guia:
                    return
                args += ["--guia", guia]
            if tipo == "cache" and preservar.get():
                if parcial.get():
                    messagebox.showerror("Projeto", "Desmarque o limite de três falas para preservar o projeto.")
                    return
                args += ["--preservar-dub"]
            if folga.get():
                args += ["--folga-ms", "200"]
            if ajustar.get():
                args += ["--ajustar-timbre"]
            if tipo in ("neural", "piloto"):
                if versao.get().strip():
                    args += ["--versao-modelo", versao.get().strip()]
                if reutilizar.get():
                    if not versao.get().strip():
                        messagebox.showerror("Tomadas", "Informe a mesma versão de pesos da prévia anterior.")
                        return
                    anterior = filedialog.askdirectory(title="Prévia anterior com tomadas.json")
                    if not anterior:
                        return
                    args += ["--reutilizar", anterior]
            if video.get() or mixar.get():
                mp4 = filedialog.askopenfilename(title="Vídeo de comparação", filetypes=[("MP4", "*.mp4")])
                if not mp4:
                    return
                args += ["--video", mp4]
                if mixar.get():
                    if tipo == "cache":
                        args += ["--fundo-projeto"]
                    else:
                        fundo = filedialog.askopenfilename(title="Fundo sem diálogos desde o início",
                                                           filetypes=[("Áudio WAV", "*.wav")])
                        if not fundo:
                            return
                        args += ["--fundo", fundo]
        estado.set("Processando localmente… Veja os detalhes no terminal.")
        for botao in botoes:
            botao.state(["disabled"])
        processo = subprocess.Popen([sys.executable, str(RAIZ/"dub.py"), str(fonte), str(destino), *args])
        def acompanhar():
            if processo.poll() is None:
                tela.after(500, acompanhar)
                return
            for botao in botoes:
                botao.state(["!disabled"])
            painel = destino/"painel.html"
            if painel.exists():
                estado.set(("Há pendências. " if processo.returncode else "") + str(destino))
                webbrowser.open(painel.as_uri())
            else:
                estado.set("Falha. Confira o terminal, o FFmpeg e a instalação do modelo, se aplicável.")
        acompanhar()

    for texto, tipo in [("1   •   Analisar legendas de um vídeo, SRT ou roteiro", "roteiro"),
                        ("2   •   Testar o cache de um projeto Dub", "cache"),
                        ("3   •   Comparar gravações WAV de um roteiro", "wav"),
                        ("4   •   Ouvir o piloto de Borderlands com voz neural", "piloto"),
                        ("5   •   Sintetizar meu roteiro com voz neural", "neural")]:
        botao = ttk.Button(corpo, text=texto, command=lambda t=tipo: executar(t))
        botao.grid(sticky="ew", pady=4, ipady=4)
        botoes.append(botao)
    video = tk.BooleanVar()
    ttk.Checkbutton(corpo, text="Testar só as três primeiras falas de áudio", variable=parcial).grid(sticky="w", pady=(10,2))
    ttk.Checkbutton(corpo, text="Selecionar voz original isolada (WAV) para guiar as pausas",
                    variable=usar_guia).grid(sticky="w")
    ttk.Checkbutton(corpo, text="Criar MP4 para conferir a sincronia com a imagem", variable=video).grid(sticky="w")
    ttk.Checkbutton(corpo, text="Preservar a dublagem nas pendências (projeto completo da opção 2)",
                    variable=preservar).grid(sticky="w")
    ttk.Checkbutton(corpo, text="Incluir o fundo separado do jogo no MP4", variable=mixar).grid(sticky="w")
    ttk.Checkbutton(corpo, text="Usar até 200 ms da pausa seguinte se necessário", variable=folga).grid(sticky="w")
    ttk.Checkbutton(corpo, text="Ajustar timbre por personagem (requer guia e dependências de timbre)",
                    variable=ajustar).grid(sticky="w")
    opcoes = ttk.Frame(corpo)
    opcoes.grid(sticky="ew")
    ttk.Label(opcoes, text="Versão dos pesos PyTorch").pack(side="left")
    ttk.Entry(opcoes, textvariable=versao, width=14).pack(side="left", padx=6)
    ttk.Checkbutton(opcoes, text="Reusar tomadas da prévia anterior", variable=reutilizar).pack(side="left")
    ttk.Label(corpo, textvariable=estado, wraplength=560).grid(sticky="w", pady=12)
    tela.mainloop()


if __name__ == "__main__":
    abrir()

