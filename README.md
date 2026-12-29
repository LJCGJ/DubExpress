# DubExpress 0.1 • laboratório local de dublagem

## Dublar um vídeo pelo PowerShell sem instalador

No Windows 10/11 x64 com suporte a AVX2, abra o terminal do VS Code na pasta do projeto. Use uma sessão autorizada para scripts e aplicativos portáteis. Não execute Abrir.cmd neste modo. A entrada é um vídeo local em inglês com áudio. Substitua o caminho do exemplo pelo seu.

~~~powershell
.\Dublar.ps1 -Video "D:\Videos\minha cena.mp4" -TesteSegundos 30
~~~

Para o vídeo inteiro, remova o limite de tempo. Se o teste já baixou os modelos, pode usar o modo offline.

~~~powershell
.\Dublar.ps1 -Video "D:\Videos\minha cena.mp4" -Offline
~~~

O script usa a [CLI portátil do Dub_Aud_Vid 0.6.3](https://github.com/LJCGJ/Dub_Aud_Vid/releases/tag/v0.6.3). O pacote de 134 MB inclui FFmpeg e FFprobe. Antes de extrair, o script confere o SHA-256 publicado. Depois, a CLI baixa os modelos necessários do GitHub e do Hugging Face. O nível médio usa aproximadamente 1,2 GB de modelos. Reserve espaço adicional para os arquivos intermediários e o MP4. Com vídeos longos, prefira manter o repositório em uma unidade com espaço livre.

A CLI usa a CPU para transcrever o inglês, traduzir, atribuir vozes e montar o MP4 com o áudio dublado, o original em outra faixa e as legendas. O vídeo permanece local. O modo automático usa as vozes nativas do Dub, incluindo Piper e Kokoro. O limite de aceleração do encaixe é de 1,08×. Falas grandes ainda podem ultrapassar a janela. O fluxo não usa a seleção de tomadas de dub.py nem o Chatterbox experimental.

- **Resultado** — cada execução usa uma subpasta nova em resultados. Procure dublado.pt-BR.mp4, a pasta projeto e, quando disponível, sincronia.html. O arquivo de entrada fica intacto.
- **Armazenamento** — .dub-portatil guarda ferramentas, temporários, índice de projetos e modelos. Essa pasta, entrada e resultados são ignoradas pelo Git. Confira o tamanho do disco antes de processar um vídeo longo.
- **Diagnóstico** — rode o primeiro comando abaixo para preparar só as ferramentas e conferir o hardware. O segundo prepara também os modelos, sem precisar de vídeo.
- **Permissões** — se a empresa bloquear scripts, executáveis ou downloads, consulte a TI. O script não altera a política de execução nem exige elevação.

~~~powershell
.\Dublar.ps1 -Diagnostico
.\Dublar.ps1 -Preparar -Qualidade medio
~~~

O padrão é -Qualidade medio para separar a voz original do fundo. Use minimo para consumir menos memória com o áudio original atenuado, ou alto para aumentar a precisão da transcrição. Ao trocar o nível, faça a primeira execução com internet. A opção -Voz auto mantém o elenco. Para narrador único, experimente -Voz pm_alex, -Voz pm_santa ou -Voz pf_dora. Para a melhor compatibilidade com MP4, prefira entradas H.264 com AAC.

### Revisar e redublar sem instalar outro programa

Use a pasta **projeto** da execução. Para escolher a mais recente com roteiro salvo, rode na raiz do DubExpress

~~~powershell
$p = (Get-ChildItem .\resultados -Recurse -File -Filter segments.json |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1).DirectoryName
.\Dublar.ps1 -Projeto $p -Offline
.\Dublar.ps1 -Projeto $p -Acao Duvidas -Offline
.\Dublar.ps1 -Projeto $p -Acao Comparar -Fala 1 -Offline
~~~

Confira o título, o personagem e o número da fala antes de editar. Comparar gera um HTML com áudio e medidas das mixagens da última exportação para uma fala de até 15 segundos. Elenco mede a semelhança vocal por personagem e Perfil mostra a sugestão de ajuste sem aplicá-la. Dependem de áudio disponível e modelos locais. Vozes lista o catálogo instalado.

~~~powershell
.\Dublar.ps1 -Projeto $p -Acao Elenco -Offline
.\Dublar.ps1 -Projeto $p -Acao Perfil -Personagem CHAR_001 -Offline
.\Dublar.ps1 -Projeto $p -Acao Vozes -Offline
~~~

Os exemplos abaixo **editam o projeto**. Execute apenas as correções desejadas, substituindo os IDs e o texto. Redublar usa o cache do Dub, atualiza o projeto e grava outro MP4 em resultados, preservando o vídeo anterior. Mantenha a entrada e os arquivos intermediários no local original.

~~~powershell
.\Dublar.ps1 -Projeto $p -Acao Renomear -Personagem CHAR_001 -Valor "Jason" -Offline
.\Dublar.ps1 -Projeto $p -Acao Atribuir -Fala 7 -Personagem CHAR_001 -Offline
.\Dublar.ps1 -Projeto $p -Acao Traduzir -Fala 7 -Valor "Calma, eu só tava brincando!" -Offline
.\Dublar.ps1 -Projeto $p -Acao Redublar -Offline
~~~

Também há `-Acao Confirmar -Fala 7`, `-Acao Adicionar -Valor "Novo papel"` e `-Acao TrocarVoz -Personagem CHAR_001 -Valor pm_alex`. Se já tiver uma legenda **em inglês** sincronizada, use `-LegendaIngles .\entrada\cena.srt` junto com `-Video` no vídeo inteiro. Aceita SRT ou VTT e substitui a transcrição automática. Sem legenda, o fluxo segue igual.

## Laboratório experimental com Python

O experimento começa com uma tradução pronta. Compare a voz bruta com a versão encaixada e veja o vídeo sem alterar o projeto Dub. O primeiro teste recomendado usa as três primeiras falas de uma adaptação das legendas do seu vídeo de Borderlands. O roteiro de 19 falas é uma hipótese de direção em PT-BR. Confira o sentido no inglês original antes de publicar. O arquivo de vídeo e as vozes não estão incluídos.

### Instalação opcional no Windows 11

1. Extraia a pasta completa, de preferência para D:\DubExpress. Instale o [Python 3.11 x64](https://www.python.org/downloads/windows/) com Launcher e Tcl/Tk. Coloque o [ffmpeg.exe](https://ffmpeg.org/download.html) ao lado de Abrir.cmd ou use o FFmpeg já disponível no PATH.
2. Abra **Abrir.cmd**. Ele cria um ambiente Python isolado e instala NumPy na primeira vez. Para examinar um cache existente, escolha **1** no menu do terminal e o segundo botão do estúdio. Selecione a pasta que contém project.json e segments.json. O modo cache conserva quaisquer ajustes já embutidos na saída do sintetizador do Dub.
3. Para testar uma interpretação nova, escolha **2 no terminal**. Isso instala Chatterbox Multilingual, PyTorch e os pesos do modelo. Reserve vários GB livres e conexão na preparação inicial. Modelos, pacotes e temporários do instalador vão para a pasta extraída. Se a instalação do modelo falhar, o modo de áudio local continua independente do Chatterbox.
4. Volte à opção **1 no terminal** e clique no quarto botão do estúdio. Deixe o limite de três falas ligado. Para comparar com a imagem, marque a opção de MP4 e selecione a mesma versão do vídeo. A primeira síntese pode demorar na CPU. O modo automático usa CUDA apenas se o PyTorch instalado a detectar.
5. Abra resultados/<data_hora>/painel.html se o navegador não abrir. Ouça a tomada bruta, a ajustada e as alternativas. O botão “Só com avisos” mostra pendências. O arquivo comparar.mp4, quando solicitado, traz a voz em uma faixa e a primeira faixa de áudio do arquivo de entrada em outra. No VLC, alterne as faixas. Uma prévia limitada cobre até o fim do último trecho selecionado, contando desde o início do vídeo.

Para ver o roteiro sem instalar nada, abra **exemplos/revisao/painel.html**. Essa versão é só texto.

## Como ouvir o que mudou

- Compare a mesma linha primeiro em “Tomada sem ajuste” e depois em “Dentro da janela”. Se a leitura já vem mecânica, troque o texto, a referência autorizada ou o estilo. Se piora só na segunda, confira velocidade, pausas e o isolamento da guia.
- Comece em 00:05,16, 00:09,94 e 00:15,39. A terceira fala tem só 700 ms. Em 00:46,52 há uma janela de 7,20 s para pouco texto. Veja onde o narrador realmente faz pausas. Uma legenda pode cobrir silêncio.
- Para avaliar expressividade, renderize uma vez com estilo natural e outra com o estilo do piloto. Use o mesmo personagem e a mesma frase. Compare a ênfase das palavras, as pausas e se parece que alguém está contando uma história. Uma boa duração por si só não aprova a fala.
- O modo cache serve de controle. A voz original isolada guia a energia e as pausas. Não use música ou áudio misto como guia. Se o projeto tiver separated=true e voice_path dentro dele, a leitura da guia é automática. No estúdio, marque **Selecionar voz original isolada (WAV) para guiar as pausas** e escolha uma faixa que comece no instante zero do vídeo, com os silêncios iniciais preservados. No CLI, use `--guia`. A guia manual tem prioridade sobre a faixa do projeto.
- Na prévia, somente as falas inseridas reservam tempo. Se houver uma sobreposição, a fala recusada fica pendente e sua janela deixa de bloquear as seguintes. A tomada recusada continua disponível para ouvir no painel. Corrija uma cópia do JSON ou forneça outra gravação, e execute em uma pasta de saída nova. Para usar uma variante específica, copie o WAV para uma pasta vazia com o nome do ID, como L001.wav, e use --wavs com o roteiro.

## Terminal

No PowerShell, após preparar o ambiente com Abrir.cmd, entre na pasta extraída.

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m unittest -v
& $py dub.py "D:\Teste\cena.mp4" leitura --roteiro
& $py dub.py "D:\Projetos\Dub01" cache01 --limite 3
& $py dub.py exemplos\piloto.json piloto01 --neural --limite 3 --tomadas 2 --video "D:\Teste\borderlands_dub_v4.mp4"
& $py dub.py exemplos\piloto.json piloto02 --neural --limite 3 --device cpu
& $py dub.py leitura\roteiro.json teste01 --wavs gravacoes --guia voz_isolada.wav
```

Fora do Windows, use Python 3.11 em um venv, FFmpeg e NumPy. Instale requirements-neural.txt e rode `python dub.py --baixar-modelo` apenas se quiser o modo neural. Após a preparação, o adaptador solicita operação offline ao Hugging Face. Para a interface, use `python estudio.py` com Tk instalado. **Códigos de saída** — 0 para leitura ou montagem completa, 2 para montagem parcial ou com falas preservadas, 1 para erro de execução. Erros de uso do argparse também retornam 2.

### Revisão e montagem com um projeto do Dub

O laboratório lê o elenco, a transcrição, as traduções e os tempos da pasta gerada pelo modo portátil. Abra a pasta **projeto** na opção 2 do estúdio ou use o terminal. Os comandos abaixo pressupõem o ambiente Python e as variáveis `$py` e `$p` dos exemplos anteriores. Use sempre uma saída nova em `resultados`.

~~~powershell
& $py dub.py $p resultados\revisao --roteiro
& $py dub.py $p resultados\previa --limite 10 --folga-ms 200
& $py dub.py $p resultados\filme --video "D:\Videos\minha cena.mp4" --fundo-projeto --ganho-fundo 0.85 --folga-ms 200 --preservar-dub
~~~

- **Revisão** — veja no painel o inglês, o português, o nome e a voz do projeto de origem. Use “Confirmar personagem” para filtrar as falas em dúvida. O painel apenas exibe os dados. Faça a correção pelo PowerShell no projeto ou edite uma cópia do roteiro. `resumo.json` lista possíveis falas sem transcrição e mostra por personagem o número de medições e o desvio médio absoluto de início e fim em milissegundos. A medição usa atividade sonora da guia, sem análise labial.
- **Tempo** — por padrão a janela é estrita. Com `--folga-ms` de 1 a 250, só se todas as tomadas falharem, a última parte pode usar um trecho livre antes da próxima fala, reservando 150 ms de intervalo. A guia, se presente, veta os quadros acima de aproximadamente −46 dBFS. Sem guia, só os tempos do roteiro estão disponíveis. A última fala não se estende além da janela.
- **Preservação** — `--preservar-dub` requer o projeto completo de diálogos, sem edições pendentes, com `voice_dubbed.wav` e `dub_end` válidos. Se um encaixe falhar, mantém a voz PT anterior naquele trecho. Quando as vozes se cruzam, mantém o grupo inteiro para evitar duplicação. Nas substituições isoladas, aproxima o volume ativo da faixa anterior. “Preservada” indica que a fala ainda precisa de revisão. O retorno continua sendo 2 quando sobram pendências. Para substituir apenas alguns trechos, combine esta opção com `--wavs` e forneça as novas tomadas por ID.
- **Mixagem** — `--fundo-projeto` usa o fundo separado dentro da pasta. Para um WAV externo sincronizado, use `--fundo caminho.wav` em seu lugar. Use música e efeitos sem diálogos. A faixa de voz em `previa.wav` continua isolada. No MP4, a faixa padrão inclui o fundo quando selecionado e a segunda contém o áudio de entrada, se houver. O vídeo recebe aviso de IA e legendas opcionais em português. `previa.srt` contém as falas com áudio e texto. Use o vídeo correspondente à linha de tempo do projeto, inclusive se for um recorte.

### Reutilizar tomadas neurais

~~~powershell
& $py dub.py cena.json resultados\v1 --neural --versao-modelo pesos1 --vozes vozes.json --autorizo-vozes
& $py dub.py cena.json resultados\v2 --neural --versao-modelo pesos1 --vozes vozes.json --autorizo-vozes --reutilizar resultados\v1
~~~

O PyTorch usa o identificador dos pesos que você informou. Troque-o sempre que mudar os pesos. No estúdio, preencha a versão já na primeira execução. No CLI com ONNX, o índice é automático e lê o conteúdo dos pesos e do tokenizador. A conferência pode levar algum tempo. Acrescente `--reutilizar` à segunda execução com o mesmo modelo.

Mantenha os IDs estáveis. A assinatura considera personagem, texto, referência efetiva, intensidade, semente, modelo, adaptador e versões de bibliotecas. Somente WAVs íntegros da pasta `trechos` com assinatura em `tomadas.json` são reaproveitados. A cada revisão, o encaixe e a mixagem são refeitos. O índice não substitui a autorização das referências. Guarde essas saídas localmente.

## Direção de voz

O roteiro é uma lista JSON. Os tempos são absolutos em segundos. MP4 com legenda de texto e SRT importam o primeiro fluxo de legendas, que deve estar em português. A importação marca todos como NARRADOR. Ajuste os IDs antes da síntese. Essa via não faz diarização. Um projeto Dub já traz os identificadores.

```json
[
  {"segment_id":"L001","character_id":"ANA","start":0.5,"end":2.2,"target_text":"Espera... ouviu isso?","estilo":"tenso"},
  {"segment_id":"L002","character_id":"RUI","start":2.4,"end":3.6,"target_text":"Corre!","estilo":"urgente"}
]
```

Estilos disponíveis — auto, contido, natural, curioso, tenso e urgente. Os nomes são atalhos para graus de expressividade. O parâmetro exaggeration do Chatterbox regula intensidade e não garante uma emoção específica. Em auto, o motor considera a variação de energia da guia se disponível ou uma exclamação no texto. O idioma pt não garante sotaque brasileiro. Para maior consistência, use gravações próprias ou autorizadas, limpas, em PT-BR e sem fundo. Use uma referência estável por personagem. O padrão para um narrador é a voz incluída no modelo, sem copiar o ator do vídeo.

Para vários papéis, crie vozes.json com caminhos relativos ao mapa. Exemplo:

```json
{"ANA":"vozes/ana.wav","RUI":"vozes/rui.wav"}
```

```powershell
& $py dub.py cena.json prova --neural --vozes vozes.json --autorizo-vozes --guia original_limpo.wav
```

O sinalizador confirma que você pode usar as vozes. Mantenha as gravações e as saídas privadas. Identifique a voz sintética ao publicar.

### Uma voz por personagem, com referências de interpretação

O modo neural de `dub.py` também aceita uma gravação natural e outras gravações **da mesma pessoa** por estilo. Os caminhos são relativos a `vozes.json`. O formato simples continua válido.

~~~json
{
  "ANA": {
    "natural": "vozes/ana-conversa.wav",
    "contido": "vozes/ana-baixo.wav",
    "urgente": "vozes/ana-alerta.wav"
  },
  "RUI": "vozes/rui.wav"
}
~~~

Em cada fala do roteiro, use `character_id` para identificar quem fala e `estilo` para dirigir a interpretação. Com `auto`, uma exclamação sugere urgente e uma interrogação sugere curioso. Nos demais casos a intensidade pode sugerir tenso ou contido. Na falta do estilo solicitado, o programa usa a gravação natural do próprio personagem. O relatório registra `referencia_estilo` e avisa quando personagens compartilham o mesmo caminho de áudio. Ele não identifica se gravações diferentes pertencem à mesma pessoa.

### Chatterbox Multilingual ONNX em CPU

Opção experimental do modo neural em Python, independente do fluxo automático de `Dublar.ps1`. Use Python 3.12 com as dependências de `requirements-onnx.txt` em um ambiente separado e FFmpeg. Prepare referências WAV de 1 a 15 segundos com fala limpa de uma só pessoa, de preferência com várias palavras. O modelo não garante a identidade, o sotaque nem a emoção. Ouça as tomadas e confira também se alguma palavra foi omitida ou repetida.

Baixe os pesos do [Chatterbox Multilingual ONNX](https://huggingface.co/onnx-community/chatterbox-multilingual-ONNX/tree/452d3f434aa592098f1eedac9099f33642ab2da5). Em `modelos/chatterbox/`, coloque `tokenizer.json` e a subpasta `onnx/` com os arquivos `.onnx` e `.onnx_data` de cada um destes quatro componentes.

- `speech_encoder`
- `embed_tokens`
- `language_model_q4`
- `conditional_decoder`

Com o Python desse ambiente em `$py`, rode uma cena curta. A síntese funciona com os arquivos locais e pode demorar em CPU.

~~~powershell
& $py dub.py cena.json prova-onnx --neural --modelo-onnx modelos/chatterbox --device cpu --vozes vozes.json --autorizo-vozes --tomadas 2
~~~

A geração ONNX usa amostragem com semente por tomada. Quando uma tentativa não termina no limite de tokens, o programa descarta essa tentativa. Se todas falharem, a fala fica pendente. Confira o relatório e o painel antes de aprovar a cena.

### Manter uma única tomada quando a legenda divide uma frase

Em um roteiro JSON, marque cada continuação com o ID do primeiro segmento da frase. Use o mesmo personagem em todos os segmentos consecutivos. A primeira linha define o estilo e o ajuste de tom do conjunto.

~~~json
[
  {"segment_id":"A","character_id":"RUI","start":0.4,"end":1.0,"target_text":"Espera...","estilo":"tenso"},
  {"segment_id":"B","character_id":"RUI","start":1.2,"end":2.4,"target_text":"ouviu isso?","continuacao_de":"A"}
]
~~~

Em `dub.py --neural`, cada opção cobre a frase inteira. Para `--wavs`, forneça a gravação completa como `A.wav` ou `A_t1.wav` numa pasta própria. O programa não usa B.wav. Confira o agrupamento com `--roteiro` antes de renderizar. O relatório lista os IDs em `segmentos_origem`. Não marque continuação se houver mudança de personagem, interrupção por outra voz ou sobreposição.

Com uma guia vocal, o encaixe distribui parte do tempo livre antes da fala, com deslocamento de até 60 ms dentro da janela. O painel e o relatório mostram os desvios estimados no início e no fim em relação à guia, em milissegundos. Valores positivos indicam atraso. Essas medidas vêm do áudio e podem incluir respirações.

### Ajuste fino de timbre após a escolha das tomadas

O parâmetro opcional `--ajustar-timbre` de `dub.py` usa uma guia de diálogos isolados e o campo `character_id` de cada fala para estimar uma equalização suave por personagem. Use um roteiro JSON revisado com IDs distintos. Um SRT importado como narrador único mistura os perfis. Gravações com música ou personagens trocados comprometem a comparação.

Com as dependências adicionais de `requirements-timbre.txt`, é possível reutilizar os WAVs existentes. A pasta de saída deve ser nova.

~~~powershell
& $py dub.py cena.json prova-timbre --wavs gravacoes --guia original_limpo.wav --ajustar-timbre
~~~

Por padrão, o ajuste mantém a altura e o número de amostras. Para aproximar também o tom de uma fala, acrescente `"semitons": "auto"` ao objeto dessa fala no roteiro. O ajuste automático usa uma correção comum por personagem, a partir da mediana das diferenças nas falas marcadas como automáticas. A correção limita a mudança a 1,7 semitom para cima ou para baixo. Para controlar manualmente, use um número de -2 a 2, como `"semitons": -0.85`. Não há alteração de altura sem medição válida de voz. O relatório registra a correção e as frequências medianas estimadas antes do ajuste. Compare a escuta de cada versão. Proximidade de frequência não mede identidade vocal.

O programa exclui falas de identificação incerta ainda sem confirmação, sobreposições e janelas sem guia completa do cálculo. As alterações afetam a prévia e os trechos finais. As gravações originais permanecem intactas. O comando portátil `Dublar.ps1` continua independente deste modo experimental.

## O que o motor faz

1. Lê segmentos planos e o WAV audio_cache/<audio_hash>.wav de projetos Dub. Ignora cache com pending_audio. Também aceita gravações ID.wav ou ID_t1.wav, ID_t2.wav etc. O modo neural gera de uma a três opções por fala com sementes diferentes.
2. Detecta atividade por energia em quadros de 10 ms. Preserva uma margem e só reposiciona blocos quando a quantidade de blocos detectados coincide. A guia pode indicar um início posterior ao início da legenda. A guia e a tomada usam o mesmo limiar de pausa interna de 240 ms. Quando a contagem de blocos diverge, a tomada recebe um aviso e perde prioridade na seleção.
3. Mantém o ritmo se couber. Se necessário, tenta FFmpeg atempo até 1,08× a partir do original, confere a duração produzida e rejeita o excesso. A variação lenta de energia segue a guia até ±3 dB. Não corrige pitch artificialmente. A escolha automática favorece tempo e pausas, sem reconhecer se as palavras foram pronunciadas corretamente. Na síntese neural, o relatório guarda a intensidade inicial em `expressao_solicitada` e a da opção selecionada em `expressao`. A intensidade é um parâmetro do gerador, não uma medição da emoção ouvida.
4. Posiciona cada fala por amostra absoluta a 24 kHz mono. Não empurra as seguintes. A janela posterior em conflito vai para revisão. O WAV contém apenas voz. O MP4 opcional mantém uma trilha separada para comparar. O fundo separado é opcional. Não há sincronização labial por imagem.

**Limites.** O piloto não analisa lábios, não corrige uma marcação original errada e não garante equivalência emocional. Trechos curtos, respirações e áudio com ruído podem enganar a detecção de energia. Se faltar uma palavra, revise o corte ou a síntese. Canto e sobreposições não são resolvidos automaticamente. A trilha e a guia são carregadas em RAM. Priorize cenas curtas. O limite de 8% e os avisos de caracteres/s são escolhas experimentais.

## Verificação e origem

Em Linux, a suíte automatizada cobriu o encaixe, preservação aproximada de frequência, sobreposição, pausas, referências por personagem com sintetizador simulado, isolamento da origem e saídas. No vídeo de teste, a importação recuperou 19 legendas. Com sinais técnicos nas 19 janelas, a duração da imagem permaneceu em 98,110833 s. Os sinais não demonstram naturalidade. A suíte do modo portátil no Windows inclui uma rodada completa com vídeo sintético quando a mensagem de commit contém `[teste-e2e]`. A janela gráfica e a qualidade subjetiva das vozes exigem conferência manual.

Na revisão de [Dub_Aud_Vid](https://github.com/LJCGJ/Dub_Aud_Vid), confira crates/dub-core/src/pipeline.rs nas linhas 776–803, 916–921 e 1133–1137, crates/dub-core/src/timing.rs nas linhas 27–78 e crates/dub-runtime/src/voices.rs nas linhas 14–15 e 311–313. A velocidade inicial pode depender da proporção de caracteres e depois há um ajuste de duração. São hipóteses de escuta. A arquitetura deste experimento usa Python para validar a proposta separadamente do núcleo Rust/C++. O motor opcional segue a [API do Chatterbox Multilingual](https://pypi.org/project/chatterbox-tts/0.1.7/). Pesos e ferramentas externas têm licenças próprias.
