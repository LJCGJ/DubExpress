# DubExpress 0.1 • laboratório local de dublagem

## Rodada 32 • proteção de música e de falas incertas

No Windows, use a opção `-Completo` com qualidade média ou alta.

```powershell
.\Dublar.ps1 -Video "D:\Videos\trailer.mp4" -Qualidade medio -Completo
```

O resultado revisado pelo DubExpress fica em
`resultados\<execução>\completo\dublado.pt-BR.mp4`. A prévia do Dub no diretório
acima é intermediária. A opção rápida sem `-Completo` executa apenas o Dub,
que pode tratar canto como fala. O Dub já produziu transcrições, traduções e
áudio próprios quando o DubExpress recebe o projeto. A proteção da R32 começa
antes da revisão de texto, da seleção de referências e da síntese do DubExpress.

### Como conferir a seleção

Em `conteudo.json`, cada segmento recebe uma decisão e um motivo.

- **dublar** libera o diálogo para o roteiro.
- **preservar** mantém música, efeitos e idiomas identificados como fictícios.
- **revisar** mantém o original nos casos incertos, incluindo transições de
  canto para fala, sobreposição com um trecho protegido ou idioma divergente.

A análise acústica usa notas sustentadas, estabilidade de tom e relação entre
a voz e o fundo. Uma voz infantil ou expressiva pode ser confundida com canto.
A identificação de idioma para projetos transcritos pelo áudio usa o reconhecedor
local quando disponível e agrupa falas curtas próximas. Abaixo de 1,5 s de áudio
acumulado pode faltar evidência. Sem o reconhecedor, por exemplo ao usar
`--sem-conferencia`, o programa avisa que só dispõe das marcações de idioma.
Um idioma diferente do esperado vai para revisão. Uma língua fictícia sem
marcação pode ser reconhecida como um idioma real. Confira o relatório e marque
os casos conhecidos do jogo. Não há garantia de identificação universal.

Apenas falas com voz montada substituem a região correspondente do áudio
original. Intervalos sem diálogo, recusados ou protegidos conservam o áudio
de origem. O arquivo WAV mantém as amostras estéreo originais a 44,1 kHz nas
regiões protegidas. A codificação AAC do MP4 é com perdas. Se a cena inteira
for protegida, o programa preserva o áudio, sem sintetizar falas ou embutir
uma faixa vazia de legendas.

### Rever um projeto existente

Com o ambiente do modo completo já preparado e o FFmpeg no PATH, use pastas
de saída novas. A primeira chamada apenas analisa e registra as decisões.
A segunda aplica correções locais. Ajuste os caminhos à sua instalação.

```powershell
$py = ".\.venv-onnx\Scripts\python.exe"
$projeto = "resultados\<execução>\projeto"
$modelo = ".dub-portatil\modelos\chatterbox"
& $py completo.py $projeto analise --modelo-onnx $modelo --analisar-conteudo
& $py completo.py $projeto revisado --modelo-onnx $modelo --protecao protecao.json
```

O mesmo arquivo pode ser passado a `Dublar.ps1` com `-Completo -Protecao protecao.json`.
Use os IDs e copie exatamente o `source_text` de `segments.json` para `origem`.
Uma chave desconhecida, transcrição diferente ou intervalo inválido interrompe a execução.
No exemplo abaixo, uma fala fictícia é preservada, um diálogo marcado por engano
é liberado e só a parte falada de um terceiro segmento é dublada.

```json
{
  "SEG_0001": {"origem": "Zor an veth.", "acao": "preservar"},
  "SEG_0002": {"origem": "Are you ready?", "acao": "dublar"},
  "SEG_0003": {
    "origem": "Stay here. [singing]",
    "acao": "dublar",
    "inicio": 12.1,
    "fim": 13.2,
    "fonte": "Stay here.",
    "texto": "Fica aqui."
  }
}
```

Os tempos são absolutos no arquivo de entrada em segundos. Um recorte exige
texto e tradução novos e invalida a tomada antiga. O restante fica protegido.
Quando canto e fala são simultâneos, mantenha o original se a voz cantada não
puder ser isolada. Repita `--protecao` ao retomar um roteiro com `--roteiro`.

A revisão de pronúncia diferencia “mães” de “mais”. O corte de silêncio
mantém até 100 ms adicionais de som fraco contínuo ao fim de uma tomada.
Isso ajuda a preservar consoantes finais, sem medir ou eliminar o sotaque.

## Rodada 31 • elenco e revisão técnica

O modo completo continua aceitando um vídeo novo sem direção manual. A R31
confere a diferença entre os dois melhores candidatos antes de trocar o dono
de uma fala pela voz. Uma disputa com diferença menor que 0,05 fica marcada
para revisão. Falas simultâneas, inclusive intervalos contidos em falas longas,
ficam fora das referências originais. Um locutor incerto só fornece guia de
interpretação quando revisado ou confirmado com margem pela comparação vocal.

Quando falta fala original limpa, o programa consulta o `voice_id` do Dub.
Prefere uma amostra sintética própria de pelo menos 1,2 s, seguida de uma
amostra suficiente da mesma voz cadastrada. Pode usar uma amostra sintética
curta a partir de 0,5 s, completando com silêncio até o mínimo de 1 s do
modelo. Esse recurso não se aplica à clonagem da voz original. Sem material
da voz cadastrada, a referência de emergência ainda pode ser de outra pessoa
e recebe prioridade P0 na revisão. Confira o elenco antes de publicar.

- `relatorio.md` traz cobertura por personagem, ordem de escuta, evidências e testes sugeridos.
- `resumo.json` inclui `triagem.personagens`, `triagem.fila` e `palavras_em_duvida_apos_ajustes`.
- Com conferência ativa, as tomadas com pausas compactadas são reconhecidas novamente.
  Falas aceleradas, com ajuste de timbre aplicado, de reserva ou de último recurso
  passam por nova conferência antes da mixagem, exceto quando o fim está em outra pista.
  Isso pode aumentar o tempo de execução. A nota da tomada continua separada da nota
  após os ajustes. A ausência desta segunda nota significa que a fala não foi reconferida.

Consulte o [guia de avaliação e diagnóstico](docs/avaliacao-de-dublagem.md) para comparar
rodadas e reproduzir problemas de voz, atuação, tradução e sincronização.

## Rodada 30 • escolha de tomadas e sincronia

No modo completo, a R30 compara cada tomada com a referência natural do personagem
usando o vetor de locutor do ONNX. Também mede a subida e a descida do tom em
cinco partes da fala. Entre as candidatas que passam pela mesma etapa de pronúncia,
estabilidade e encaixe, essas medidas ajudam a escolher a interpretação. Sem
medida confiável para todas as opções da etapa, o critério correspondente fica
de fora. A similaridade é uma comparação entre vetores. Ela não mede o sotaque.

- Uma pausa interna pode ceder até 220 ms, mantendo pelo menos 80 ms antes do
  próximo bloco. Se a frase precisar ser encaixada por inteiro, confira o aviso.
- Com guia isolada, a R30 procura ruídos breves seguidos de uma pausa longa e
  fala concentrada no fim da janela. Quando há atividade forte antes da pausa,
  o modo completo exige confirmação do inglês pelo reconhecedor local.
  O ajuste de entrada preserva as marcações de direção e os roteiros já revisados.
- A escolha em cache passa a considerar o conteúdo da referência e da guia da
  fala. Uma tomada antiga sem essa identificação deixa de concorrer quando a
  rodada usa uma referência identificada. O cache de síntese continua disponível.
- A conferência mede a estabilidade novamente depois do encaixe. Sem reconhecimento
  de palavras, o campo `entendimento_medio` fica nulo no resumo.

### Testar a melodia da fala

O ajuste extra é opcional. Em uma máquina Windows que já tenha o modo completo preparado,
use a opção abaixo para executar sem downloads.

~~~powershell
.\Dublar.ps1 -Video "D:\Videos\cena.mp4" -TesteSegundos 60 -Completo -SeguirMelodia -Offline
~~~

No Python, use `--seguir-melodia` com `completo.py` ou com `dub.py --guia` e as
dependências de `requirements-timbre.txt`. A opção ativa a equalização e aplica uma
inclinação gradual de até 1,5 semitom para cada lado. O deslocamento somado à
transposição não passa de dois semitons em cada extremo. O ajuste só entra se a
diferença média de contorno cair pelo menos 0,1 semitom na ressíntese, antes da
equalização. Compare de ouvido com a execução sem essa opção.

O relatório separa a medida da tomada, a mudança de melodia e os alertas da
voz final. Os avisos de tom também podem refletir uma pergunta ou um grito.
Confirme a pronúncia, a intenção e a voz em contexto.

## Rodada 29 • direção e comparação de dublagens

A R29 oferece dois caminhos. O modo completo interpreta um vídeo novo e aceita
correções de direção. A montagem reproduz gravações já escolhidas em uma sessão.
O exemplo de 47,6 segundos foi dirigido e editado manualmente com material da
V4 revisada, da R28 e de tomadas alternativas. Ele serve de referência de escuta.
O resultado automático depende das vozes e dos modelos locais.

### Reproduzir a sessão de exemplo

Extraia o pacote privado `DubExpress-Sessao-R29.zip` em `resultados`.
Use Python 3.11 ou superior com NumPy e FFmpeg no PATH ou em `DUB_FFMPEG`.
Na raiz do repositório, use uma pasta de saída nova.

~~~powershell
python montagem.py resultados/R29/cena.json resultados/escuta29 --video resultados/R29/anterior.mp4 --comparar --legenda resultados/R29/revisada.srt --auditar
~~~

- `previa.mp4` traz a montagem nova, o inglês e a dublagem anterior, nessa ordem. Para usar outro vídeo com `--comparar`, a entrada precisa ter a dublagem anterior na primeira faixa e o original na segunda, ambos compatíveis com MP4.
- `mix.wav` é a soma das pistas PCM. A montagem confere os hashes das vozes antes de misturá-las.
- `auditoria.json` mostra coincidências entre trechos ativos das tomadas. A medição considera blocos de 10 ms acima de −28 dB em relação ao bloco mais forte de cada gravação. Respirações e efeitos podem afetar a leitura. Confira a cena de ouvido.
- Para ouvir sem instalar nada, use o MP4 já montado. As mídias ficam fora do Git.

### Corrigir o diálogo antes da síntese

No modo completo, passe `-Direcao` no PowerShell ou `--direcao` em `completo.py`.
Use [exemplos/direcao.json](exemplos/direcao.json) como modelo e confira os IDs, os tempos em segundos e a transcrição em `segments.json` do seu projeto. Os tempos do exemplo pertencem ao vídeo longo. Para uma versão recortada, ajuste o início e o fim de cada parte.

~~~powershell
python completo.py resultados/projeto resultados/revisao --direcao exemplos/direcao.json --revisar
~~~

Cada ID recebe uma lista de partes. O inglês das partes, lido em ordem, deve coincidir com a transcrição do segmento. `texto` define a adaptação em português. Os campos opcionais `inicio`, `fim`, `personagem` (nome ou ID) e `estilo` controlam a interpretação. Se duas partes forem separadas pela fala de outra pessoa, inclua também a correção da fala intermediária quando necessário. As janelas dirigidas são preservadas no replanejamento. Se uma fala exceder a janela, o relatório indica o problema. Revise o roteiro e as vozes antes de renderizar.

### Mudanças no modo completo

- O modo equilibrado encaminha também convites, ameaças, ordens, perguntas em sequência e algumas decisões de diálogo ao modelo maior. Regras específicas sinalizam trocas de intenção. Um parecer ausente ou sem itens válidos em uma fala de conteúdo fica inconclusivo. Confira os casos com contexto.
- A análise de fidelidade no relatório acompanha o texto efetivamente escolhido. Uma alternativa curta pode ser usada quando empata com o rascunho sem perda detectada.
- O perfil contido é usado quando disponível. O modo completo separa tensão de urgência com pelo menos dois segundos adequados de cada registro. Se faltar material, pode compartilhar o perfil intenso do mesmo personagem.
- O último recurso respeita os tetos configurados. O padrão é 1,08× no encaixe normal e 1,15× na segunda tentativa. Uma fala ainda pode ultrapassar o tempo e exigir revisão.
- No Windows, a sondagem de dependências captura falhas de importação no próprio Python antes de decidir se precisa instalar os pacotes.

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

## Versão completa: do vídeo ao MP4 com voz interpretada

Um comando faz tudo: o Dub transcreve, traduz, separa a voz do fundo e diz quem fala; o DubExpress refaz as vozes com interpretação, mixa com o fundo do vídeo e entrega outro MP4.

~~~powershell
.\Dublar.ps1 -Video "D:\Videos\minha cena.mp4" -TesteSegundos 60 -Completo
~~~

Precisa do [Python 3.12 x64](https://www.python.org/downloads/windows/) com o Python Launcher. Na primeira vez o script cria `.venv-onnx`, instala `requirements-onnx.txt`, `requirements-conferencia.txt` e `requirements-timbre.txt` e baixa o modelo de voz (1,6 GB) e o reconhecedor que confere as palavras (0,5 GB) para `.dub-portatil\modelos`, conferindo o SHA-256 de cada arquivo. Em CPU, conte de 10 a 25 segundos por fala e por tomada. O resultado fica em `resultados\<execução>\completo\`.

- `dublado.pt-BR.mp4` — a dublagem com o fundo do vídeo, o áudio original em outra faixa e a legenda em português.
- `painel.html` — cada fala com a voz original, as tomadas e a escolhida.
- `relatorio.md` — o que a rodada fez: textos encurtados, acelerações, referências usadas e falhas para revisar.
- `resumo.json` — os mesmos números, para comparar rodadas.

O MP4 do Dub, com as vozes Kokoro e Piper, continua sendo gerado ao lado, para comparar.

### O que a versão completa junta

| De onde veio | O que faz |
|---|---|
| Dub | Transcrição, tradução, separação voz/fundo, quem fala em cada fala |
| DubExpress | Várias tomadas por fala, escolha da que cabe, limite de 1,08×, painel de escuta |
| Chatterbox ONNX | Voz com interpretação, em CPU |
| Novo aqui | Biblioteca de vozes por personagem e emoção montada sozinha, conferência das palavras de cada tomada, uso do tempo livre, voz de reserva, mixagem com o fundo |

**Vozes do próprio vídeo, como na V4.** Para cada personagem o programa monta sozinho uma biblioteca de referências com a fala original separada do fundo: uma gravação para a conversa normal e, quando há material, uma para as falas intensas e uma para as contidas. Só entram falas limpas, sem sobreposição, com o personagem confirmado. O programa também compara a voz de cada fala com a voz típica do personagem e dos outros, e descarta a que parece de outra pessoa ou mistura duas vozes: uma referência assim faz o clone falar grosso e fino na mesma frase. Pelo mesmo motivo, a tomada de tom instável perde a vez para uma de tom firme. Cada fala usa a referência que combina com ela (`referencia_estilo` no relatório). Quem tem menos de 1,2 s de fala limpa fica com a voz sintética do Dub, com aviso.

Isso clona a voz de quem fala no vídeo. Use em casa, com material seu ou autorizado; publicar a voz clonada de outra pessoa é responsabilidade de quem publica. A faixa do MP4 sai identificada como voz sintética (IA). Para não clonar, `--vozes-do-dub` usa as vozes sintéticas do Dub.

Como a referência está em outro idioma, parte da pronúncia dela passa para o português. É o preço da semelhança: a conferência de palavras descarta as tomadas que erram o texto, mas não tira o sotaque.

**Depois da síntese, o ajuste de timbre.** O modelo gera várias tomadas de cada fala a partir da referência do personagem, e `timbre.py` aproxima a escolhida da fala original: uma equalização suave por personagem e o tom movido até 1,7 semitom na direção do ator (`semitons: "auto"` em cada fala do roteiro). Desligue com `--sem-timbre`.

**Suas gravações no lugar das do vídeo.** `--vozes vozes.json` usa gravações suas ou autorizadas, em PT-BR, como em `dub.py`. Os nomes são os `character_id` do roteiro gerado por `--revisar`.

**Fala calma e fala intensa são tratadas de formas diferentes.** A intensidade de cada fala (`expressao`, de 0,3 a 1) é medida contra o normal do personagem no vídeo inteiro: volume e tom acima da mediana dele sobem o valor.

- Fala calma (abaixo de 0,68): usa a referência normal do personagem e nenhum exemplo da fala original. Assim o sotaque do idioma original entra menos.
- Fala intensa: usa a referência intensa do personagem e a própria fala do ator como guia da primeira tomada, que tem a vez quando cabe e diz o texto.
- Fala de uma ou duas palavras: pelo menos três tomadas, e fica a que o reconhecedor entendeu melhor.

A referência intensa aceita falas menos parecidas com a voz típica do personagem, porque quem grita soa diferente de si mesmo, mas a fala ainda precisa parecer mais com ele do que com os outros. `--sem-entonacao` desliga a guia do ator. A voz do Dub não entra de reserva quando as vozes são as do vídeo: trocaria de voz no meio da cena.

**Controle de qualidade das tomadas.** O sintetizador às vezes troca, engole ou inventa palavras: num teste, "Maldoso! E louco." saiu algo como "Puno pai!". Um reconhecedor de fala ouve cada tomada e mede quanto do texto entendeu. Os limites são experimentais:

| Entendido | O que acontece |
|---|---|
| 90% ou mais | Aprovada, se couber. |
| 75% a 89% | Só vale depois de comparada com as tomadas de outra configuração. Em fala de seis palavras ou mais, não vale: a exigência é 90%. |
| 50% a 74% | Gera novas tomadas. Só entra se nada melhor aparecer, e avisada. |
| Abaixo de 50% | Rejeitada. Só entra se for a única coisa que existe, e avisada. |

Quando a primeira leva não é aprovada, o programa tenta outras configurações de voz, sem repetir combinação: a outra referência do personagem (normal ou intensa), depois a fala do ator como guia com cada uma. São até quatro configurações por texto. Se a pronúncia sai aprovada e mesmo assim a fala não cabe, ele não insiste em outra voz: passa para o texto mais curto. Em fala de uma ou duas palavras o reconhecedor erra demais para reprovar: "aprovada" é ter ouvido tudo, e abaixo disso a nota só ordena. A nota não é só a fração de palavras achadas. Cada palavra a mais, que não está no roteiro, pesa contra. Se faltou uma palavra de sentido ("avó" ouvida como "árvore"), a nota não passa de 74%. Se uma negação sumiu ou apareceu ("não vou dirigir" ouvido como "vou dirigir"), não passa de 49%. Formas faladas equivalentes contam como iguais ("está" e "tá", "você" e "cê"). O relatório traz a nota e o que foi ouvido em cada tomada (`tomadas`), e a faixa da escolhida. Desligue com `--sem-conferencia`.

**Encaixe: nenhuma fala é descartada.** O programa para na primeira etapa que serve.

1. A tomada dentro da voz original, até 1,08× (`--aceleracao-maxima`). Depois de esgotados os textos, vale até 1,15× (`--aceleracao-necessaria`).
2. A mesma, usando o silêncio depois da fala (até 0,3 s, sem encostar na seguinte).
3. O texto encurtado. `encurtar.py` gera versões mais curtas por regras do português falado: contrações ("está" vira "tá"), muletas do começo ("Sim,", "Bem,"), o sujeito que o verbo já indica e o vocativo do fim. As duas mais curtas são sintetizadas e passam pelas etapas 1 e 2. O texto original fica no relatório e a legenda mostra o que foi dito.
4. Se nem assim couber, a fala entra inteira, começando com o ator e seguindo além da janela. A aceleração respeita o maior dos dois limites configurados, inclusive no último recurso. O relatório diz quanto ela passa do tempo e, se mesmo assim entrar na seguinte, marca o conflito para revisão.

Antes disso, num diálogo colado, a fala que não cabe pega o tempo que sobra na vizinha, sem começar a mais de 0,8 s de onde o ator começou. `--sem-encurtar` pula a etapa 3 e `--descartar` troca a etapa 4 pelo silêncio. As regras de encurtar não reescrevem a frase: quando elas não bastam, o conserto é revisar o texto.

### Sincronia adaptativa: segunda passada com a duração medida

A voz sintetizada fala mais devagar que muitos atores: uma frase que o ator diz em 1,4 s pode levar 1,9 s. Só depois de sintetizar se sabe quanto cada fala dura. Por isso, quando alguma fala não cabe, o programa mede a duração real das tomadas e faz uma segunda passada com as janelas refeitas. As tomadas voltam do cache, então a segunda passada é rápida.

Quem coube na primeira passada fica como estava. A fala que precisa de mais tempo ganha, nesta ordem:

1. o silêncio depois dela, até 0,5 s além do fim do ator;
2. o silêncio antes: começa até 0,2 s antes do ator, nunca por cima da voz anterior;
3. um empurrão na fala seguinte, de até 0,2 s, só se a seguinte tem tempo sobrando. A seguinte termina onde já terminaria, então o atraso não passa adiante: o atraso acumulado no fim é sempre zero.

Antes de acelerar, as tomadas também são tentadas com as pausas internas encurtadas (a pausa maior que 0,22 s cai para 0,22 s). E o som que o sintetizador inventa antes ou depois do texto é cortado, usando o horário de cada palavra reconhecida.

O programa não analisa a imagem: não sabe se a boca do personagem está visível. Os limites são os mesmos para todas as falas. O relatório separa a fala que passa da sua janela e cai no silêncio (sobreposição de janelas) da voz que ainda soa quando a seguinte começa (sobreposição de palavras), e diz por que cada versão do texto foi usada ou descartada. `--sem-replanejar` desliga a segunda passada, que também depende do cache.

### Frase partida vira uma fala só

Quando uma frase está partida em falas seguidas do mesmo personagem (a primeira termina em reticências ou sem pontuação, e a seguinte, colada, começa com minúscula), o programa junta as duas antes de traduzir e de sintetizar. O modelo de texto revisa a frase completa, e uma tomada só ocupa a janela somada, com a pausa no meio. O relatório lista as frases juntadas.

### A melhor tomada passa de uma rodada para a outra

A síntese varia, e uma rodada nova pode sair pior numa fala que estava boa. A tomada escolhida de cada fala fica guardada em `cache-de-tomadas/melhores` e volta como candidata na rodada seguinte, com a nota medida de novo. Se continua aprovada e cabe, nada é gerado para aquela fala. Uma tomada nova só toma o lugar da guardada se for melhor; empate fica com a guardada. `--anteriores PASTA` aproveita as tomadas de uma rodada feita antes deste recurso existir. A comparação é pela nota do reconhecedor: ele pode preferir uma tomada que, ao ouvido, é a pior das duas.

### Quem fala: correção pela voz

Antes de montar o roteiro, o programa compara a voz de cada fala com a voz típica de cada personagem (o vetor de locutor do próprio modelo de voz). A fala que soa claramente como outro personagem muda de dono: com pouca diferença se o Dub a marcou como incerta, só com muita se ele a confirmou. O relatório lista cada troca. Só vale com as vozes do vídeo.

### Rodada 28: fidelidade da tradução, emoção e dois modelos de texto

- **Fidelidade, separada do reconhecimento.** O modelo de texto lista o que a fala em inglês diz e
  o programa confere se cada item está mesmo no texto em português (`adaptar.fidelidade`). Pergunta
  de verdade que some ("Why? Crazy?" → "Por quê?") é recusada por regra. Versão curta que perde mais
  do que o texto do roteiro não vira alternativa. Limite conhecido: o Gemma 4B como juiz só pega a
  perda óbvia; em teste isolado achou 6 de 9, e deixou passar "Sai daqui?" para "Wanna get out of here?".
- **Referência pela emoção.** Tomada gravada com a voz que a intensidade pede (natural na fala calma,
  intensa na fala intensa) tem a vez; a outra só entra se nenhuma dessas saiu com boa pronúncia. O
  relatório traz a seção "Compatibilidade emocional", com a variação de tom da tomada e a do ator.
- **Dois modelos de texto.** `--modelo-texto pequeno.gguf --modelo-texto-maior grande.gguf`: o maior
  refaz só as falas em que o pequeno perdeu sentido e as intensas; com `--maior-em todas`, refaz
  todas. Os dois nunca ficam na memória ao mesmo tempo. No trecho de teste (24 falas, 2 núcleos):
  equilibrado 32 min com 8 falas no maior, todas no maior 64 min; pico de 6,1 GB.
- **Diálogo.** O modelo maior recebe as falas anteriores já traduzidas, para repetir o termo do outro.
- **Windows.** `.github/workflows/windows.yml` instala, dubla um vídeo de teste gerado na hora e
  monta o MP4 num Windows real, só pelo `Dublar.ps1` (`-ModeloTextoMaior` é o parâmetro novo).

### Rodada 27: modelo de texto maior, falas curtas e dono da fala

- **Dois modos de tradução.** Com um modelo grande (arquivo GGUF de 4,5 GB ou mais) o pedido é
  traduzir pela intenção da fala (ameaça, provocação, ordem, deboche); com um modelo pequeno, só
  corrigir o rascunho. `--traducao intencao|revisao` força um dos dois. Medido no trecho de teste:
  o Gemma 3 12B (Q3_K_M) com o pedido por intenção deu "Qual é? Grossa e maluca!", "Calma, tava
  brincando.", "Eu falei, chega!"; o Gemma 3 4B com o mesmo pedido inventou ("mas manja muito mal",
  "Ele é seu?"), por isso continua no modo de revisão. O 12B precisa de uns 7 GB de memória livre e
  leva cerca de 90 s por fala em 2 núcleos; as respostas ficam guardadas no cache.
- **Segunda tentativa informada.** Proposta recusada volta ao modelo com o motivo ("perdeu a
  pergunta"). Recusas novas: perder a pergunta da fala e, na versão completa, a hesitação do meio.
  Ponto que vira exclamação passa ("Eu disse que chega!").
- **Fala de uma ou duas palavras.** O rascunho fica; a proposta do modelo só entra como alternativa
  mais curta. Se alguma tomada foi entendida por inteiro, só as entendidas concorrem, mesmo que
  precisem de um pouco mais de velocidade.
- **Palavra que a voz não diz.** "tô" sai errado em qualquer posição da frase; a voz recebe
  "estou" e a legenda continua com "tô" (`GRAFIAS` em `dub.py`). Gerar uma frase maior e recortar
  foi testado e não resolve esse caso.
- **Dono da fala pelo diálogo.** "Chega." … "Eu disse que chega.": quem repete a própria ordem é
  quem a deu. Vale para fala curta ou marcada como incerta, onde a voz sozinha não decide.
- `--antecipar S`: até quanto a fala pode começar antes do ator na segunda passada (padrão 0,2).

### Tradução revisada com o contexto da cena (opcional)

A tradução do Dub é feita fala por fala e erra o que depende do contexto: a frase partida em duas falas, o gênero de quem ouve, a parte que ficou de fora. Com `--modelo-texto ARQUIVO.gguf` (ou `.\Dublar.ps1 ... -Completo -ModeloTexto ARQUIVO.gguf`), um modelo de linguagem local revisa cada fala recebendo as três falas antes e depois, quem fala e com quem, o tempo disponível, se a fala é intensa e o rascunho do Dub. Ele devolve o rascunho corrigido e uma versão curta, que é tentada quando a fala não cabe. Para a fala cujo texto mais curto ainda tem mais sílabas do que cabem na janela, ele é chamado de novo com o número máximo de sílabas. Esse número vem da velocidade real da voz de cada personagem, medida nas tomadas guardadas (4,5 sílabas por segundo enquanto não há medida), descontando 0,3 s por pausa no meio da fala. A versão mínima corta mais e por isso é a que mais arrisca mudar o sentido: confira no relatório as falas encurtadas.

~~~powershell
& $py -m pip install -r requirements-texto.txt
& $py completo.py "resultados\<execução>\projeto" final --modelo-onnx .dub-portatil\modelos\chatterbox --modelo-texto modelos\gemma-3-4b-it-Q4_K_M.gguf
~~~

Testado com o Gemma 3 4B em GGUF (2,5 GB, cerca de 10 s por fala em 2 núcleos). O Gemma tem termos de uso próprios, que não são uma licença livre: por isso o modelo não vem com o projeto nem é baixado sozinho. Os dois modelos de licença Apache testados (Qwen3 4B e Qwen2.5 7B) erraram mais, com palavras em inglês, termos ofensivos fora de lugar e até texto em chinês.

A frase partida em falas seguidas do mesmo personagem é traduzida inteira e devolvida em pedaços. Depois, o adjetivo solto dirigido a quem ouve é concordado com o gênero dele por regra ("E também louco.", dito a uma mulher, vira "E também louca."), porque o modelo pequeno erra isso.

Modelo pequeno erra, então nada do que ele escreve entra sem passar por checagens: não pode ser muito mais longo que a fala em inglês, ter mais frases, mudar a pontuação final (pergunta, grito, reticências), deixar palavra em inglês, nem trazer a fala vizinha. Reprovou três vezes, vale o rascunho. Em fala de uma ou duas palavras o rascunho fica sempre. O relatório mostra o que mudou e o que foi recusado. As checagens não pegam uma palavra errada dentro de uma frase bem formada: leia a tabela de traduções revisadas.

### Rodadas seguintes mais rápidas

Cada tomada sintetizada fica guardada em `cache-de-tomadas`, ao lado da pasta de saída (`--cache` muda o lugar, `--sem-cache` desliga). Na rodada seguinte só são geradas de novo as falas em que mudou o texto, a referência, a intensidade ou a guia. As respostas do modelo de texto ficam no mesmo lugar. O fim de cada rodada diz quantas tomadas foram geradas e quantas reaproveitadas.

### Relatório da rodada

`relatorio.md` resume o que foi feito, sem precisar abrir o painel: falas encurtadas (texto do roteiro e texto dublado), acelerações, referências de voz por personagem, a referência e a guia de cada fala, e as falhas para revisar (falas que passaram do tempo, conflitos com a fala seguinte, palavras em dúvida, tom instável). `resumo.json` traz os mesmos números para comparar rodadas.

### Revisar o roteiro antes de gastar tempo com voz

A tradução é a do Dub, fala por fala. É o ponto mais fraco do fluxo automático, e o que mais melhora com uma revisão.

~~~powershell
$py = ".\.venv-onnx\Scripts\python.exe"
& $py completo.py "resultados\<execução>\projeto" revisao --revisar
# edite revisao\roteiro.json: target_text, character_id, estilo
& $py completo.py "resultados\<execução>\projeto" final --roteiro revisao\roteiro.json --modelo-onnx .dub-portatil\modelos\chatterbox
~~~

Use `--de` e `--ate` (em segundos) para refazer só um trecho. `--tomadas 3` gera mais opções por fala.

### Limites da versão completa

- A tradução automática erra registro, gênero e expressões. Revise o roteiro quando o resultado importar.
- Quem fala vem do Dub. Uma fala atribuída ao personagem errado sai com a voz errada; corrija `character_id` no roteiro.
- O sotaque depende da referência. Com as vozes do vídeo, sobra um traço do idioma original. Uma gravação limpa de um brasileiro, passada com `--vozes`, não tem esse traço, mas também não se parece com o personagem.
- A conferência das palavras é um filtro, não uma aprovação: o reconhecedor também erra, e frases de uma ou duas palavras passam sem julgamento. Ouça no painel.
- A legenda de tela dos jogos, que dá o texto e o personagem exatos, depende de uma versão do Dub ainda não publicada (branch `legenda-do-jogo` do Dub_Aud_Vid). Com o Dub 0.6.3 o fluxo funciona sem ela.
- `Dublar.ps1 -Completo` não foi executado em Windows nesta entrega: só o fluxo em Python foi testado, em Linux.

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

Fora do Windows, use Python 3.11 em um venv, FFmpeg e NumPy. Instale requirements-neural.txt e rode `python dub.py --baixar-modelo` apenas se quiser o modo neural. Após a preparação, o adaptador solicita operação offline ao Hugging Face. Para a interface, use `python estudio.py` com Tk instalado. **Códigos de saída** — 0 para leitura ou montagem completa, 2 para montagem parcial, 1 para erro de execução. Erros de uso do argparse também retornam 2.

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

Por padrão, o ajuste mantém a altura e o número de amostras. Para aproximar também o tom de uma fala, acrescente `"semitons": "auto"` ao objeto dessa fala no roteiro. A correção automática limita a mudança a 1,7 semitom para cima ou para baixo. Para controlar manualmente, use um número de -2 a 2, como `"semitons": -0.85`. Não há alteração de altura sem medição válida de voz. O relatório registra a correção e as frequências medianas estimadas antes do ajuste. Compare a escuta de cada versão. Proximidade de frequência não mede identidade vocal.

O programa exclui sobreposições e janelas sem guia completa do cálculo. As alterações afetam a prévia e os trechos finais. As gravações originais permanecem intactas. O comando portátil `Dublar.ps1` continua independente deste modo experimental.

## O que o motor faz

1. Lê segmentos planos e o WAV audio_cache/<audio_hash>.wav de projetos Dub. Ignora cache com pending_audio. Também aceita gravações ID.wav ou ID_t1.wav, ID_t2.wav etc. O modo neural gera de uma a três opções por fala com sementes diferentes.
2. Detecta atividade por energia em quadros de 10 ms. Preserva uma margem e só reposiciona blocos quando a quantidade de blocos detectados coincide. A guia pode indicar um início posterior ao início da legenda. A guia e a tomada usam o mesmo limiar de pausa interna de 240 ms. Quando a contagem de blocos diverge, a tomada recebe um aviso e perde prioridade na seleção.
3. Mantém o ritmo se couber. Se necessário, tenta FFmpeg atempo até 1,08× a partir do original, confere a duração produzida e rejeita o excesso. A variação lenta de energia segue a guia até ±3 dB. Não corrige pitch artificialmente. A escolha automática favorece tempo e pausas, sem reconhecer se as palavras foram pronunciadas corretamente. Na síntese neural, o relatório guarda a intensidade inicial em `expressao_solicitada` e a da opção selecionada em `expressao`. A intensidade é um parâmetro do gerador, não uma medição da emoção ouvida.
4. Posiciona cada fala por amostra absoluta a 24 kHz mono. Não empurra as seguintes. A janela posterior em conflito vai para revisão. O WAV contém apenas voz. O MP4 opcional mantém uma trilha separada para comparar. Não inclui mixagem de fundo nem sincronização labial por imagem.

**Limites.** O piloto não analisa lábios, não corrige uma marcação original errada e não garante equivalência emocional. Trechos curtos, respirações e áudio com ruído podem enganar a detecção de energia. Se faltar uma palavra, revise o corte ou a síntese. Canto e sobreposições não são resolvidos automaticamente. A trilha e a guia são carregadas em RAM. Priorize cenas curtas. O limite de 8% e os avisos de caracteres/s são escolhas experimentais.

## Verificação e origem

Em Linux, a suíte automatizada cobriu o encaixe, preservação aproximada de frequência, sobreposição, pausas, referências por personagem com sintetizador simulado, isolamento da origem e saídas. No vídeo de teste, a importação recuperou 19 legendas. Com sinais técnicos nas 19 janelas, a duração da imagem permaneceu em 98,110833 s. Os sinais não demonstram naturalidade. Não foi possível ouvir o modelo nesta máquina, validar a instalação no Windows ou testar a janela gráfica em execução.

Na revisão de [Dub_Aud_Vid](https://github.com/LJCGJ/Dub_Aud_Vid), confira crates/dub-core/src/pipeline.rs nas linhas 776–803, 916–921 e 1133–1137, crates/dub-core/src/timing.rs nas linhas 27–78 e crates/dub-runtime/src/voices.rs nas linhas 14–15 e 311–313. A velocidade inicial pode depender da proporção de caracteres e depois há um ajuste de duração. São hipóteses de escuta. A arquitetura deste experimento usa Python para validar a proposta separadamente do núcleo Rust/C++. O motor opcional segue a [API do Chatterbox Multilingual](https://pypi.org/project/chatterbox-tts/0.1.7/). Pesos e ferramentas externas têm licenças próprias.

## Montar uma cena com vozes já escolhidas

Use `montagem.py` quando quiser manter as interpretações aprovadas e ajustar apenas a posição de cada tomada. Este comando roda separado do fluxo automático de `Dublar.ps1`. A versão restaurada mantém o modo portátil anterior, que usa as vozes do Dub. A montagem dirigida usa apenas as gravações fornecidas, sem sintetizar ou substituir falas.

Com Python 3.11 ou superior e NumPy, extraia a sessão na pasta local `resultados` e use uma saída nova. O vídeo exige também FFmpeg, disponível no PATH, pelo caminho em `DUB_FFMPEG` ou como `ffmpeg.exe` ao lado de motor.py.

~~~powershell
$py = ".\.venv\Scripts\python.exe"
& $py montagem.py resultados\sessao\cena.json resultados\escuta --video resultados\sessao\original.mp4
~~~

A saída inclui `mix.wav` e `previa.mp4`. Sem `--video`, gera somente o WAV. Guarde os arquivos pessoais em `resultados`, que está fora do controle de versão.

### Preparar outra cena

Crie um JSON em UTF-8 com caminhos relativos dentro da mesma pasta. Todos os WAVs devem usar PCM de 16 bits, um ou dois canais e a mesma frequência. O fundo sem diálogos define a duração da mixagem. O vídeo deve ter o mesmo início e duração do fundo.

~~~json
{
  "fundo": "ambiente.wav",
  "falas": [
    {
      "id": "F01",
      "personagem": "Ana",
      "inicio": 1.25,
      "wav": "tomadas/01.wav"
    }
  ]
}
~~~

O campo `inicio` posiciona o começo do WAV em segundos, inclusive o silêncio que houver nele. Prepare cada gravação já com a interpretação, a velocidade e o volume desejados. As sobreposições são somadas. A mixagem não muda o tom, a duração ou o ganho das pistas. Ela interrompe a execução em caso de arquivo ausente, tomada muda, pico acima do limite ou áudio além da duração do fundo.

Para conferir a integridade de uma tomada, inclua na fala a chave opcional `sha256` com o resumo do WAV em hexadecimal minúsculo. A sessão da amostra usa essa conferência em todas as falas. Para substituir uma tomada de propósito, atualize seu resumo com `(Get-FileHash .\tomadas\01.wav -Algorithm SHA256).Hash.ToLowerInvariant()` na pasta da cena.

### Reproduzir a revisão de pronúncia em PT-BR

A revisão da cena de 50 segundos preserva o ambiente, as posições e 19 das 24 tomadas da V4.
Ela troca apenas F08 e F15 da Lucia e F10, F16 e F17 do Jason. Os cortes valem para
essa cena. A dublagem automática de outros vídeos continua igual.

Guarde o pacote privado `DubExpress-Pronuncia-PTBR.zip` em `resultados`, sem descompactar.
Use o mesmo Python e FFmpeg da montagem acima. No PowerShell do VS Code, execute

~~~powershell
& .\.venv\Scripts\python.exe pronuncia.py .\resultados\DubExpress-Pronuncia-PTBR.zip .\resultados\revisao-ptbr
~~~

Escolha uma pasta de saída nova. O comando verifica os arquivos do pacote, usa as cinco
gravações finais e gera `mix.wav`, a pasta editável `sessao` e `previa.mp4` com três
faixas de áudio, na ordem PT-BR revisado, inglês original e PT-BR anterior.
As gravações e o vídeo ficam fora do Git.

Para estudar os ajustes, veja `recortes` em `edicao_ptbr.py`. Com as dependências
de `requirements-timbre.txt` disponíveis, acrescente `--recalcular` ao comando em
uma saída nova para refazer os cortes das gravações brutas. A reconstrução da
entoação pode variar ligeiramente. Use o modo padrão para recuperar o áudio exato.
