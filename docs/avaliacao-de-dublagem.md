# Como avaliar uma dublagem de jogo

**Critério de escuta** — O personagem deve continuar reconhecível em português brasileiro, mesmo passando de uma conversa tranquila para um grito. Uma palavra transcrita corretamente pode soar artificial. Uma interjeição natural pode enganar o reconhecedor.

## 1. Identificar a rodada

Registrar jogo, trecho, projeto, commit, motor de cada etapa, configuração, vozes, cache e intervenção manual. Indicar quais faixas foram ouvidas e se existe original isolado. Se houver apenas legendas em inglês, avaliar o sentido do texto e deixar a semelhança com a voz original como **não avaliada**.

Comparar as versões no mesmo recorte, com volume de reprodução equivalente. Separar o resultado automático da montagem com direção manual. Se o recorte começar em 01:02 do vídeo inteiro, uma ocorrência em 01:29,62 no relatório fica em 00:27,62 no recorte. Confirmar a correspondência em dois pontos antes de aplicar o deslocamento. Se houver cortes internos, alinhar por cena.

## 2. Ouvir em três passagens

1. Assistir sem legendas. Anotar onde a atenção sai da história e registrar o que foi entendido antes de ler a transcrição.
2. Alternar original e dublagem. Marcar entradas e finais, vozes que se confundem, dicção, respirações, pausas, sotaque, intenção, presença do inglês residual e equilíbrio entre fala e efeitos. Distinguir desvio de áudio medido de sincronismo labial observado.
3. Ouvir falas consecutivas do mesmo personagem, inclusive em emoções diferentes. Voltar ao diálogo para verificar reações, interrupções, ironia, continuidade dos termos e coerência de quem fala com quem.

### Quadro da rodada

| Critério | Peso | Evidência esperada |
|---|---:|---|
| Fidelidade à voz original | 25% | Comparação auditiva com o original em trechos equivalentes |
| Naturalidade do português | 20% | Vogais, acentos, ritmo, sílabas engolidas ou repetidas |
| Interpretação | 20% | Intenção, intensidade, pausas e reação à fala anterior |
| Consistência vocal | 15% | Mesmo personagem em diferentes cenas e registros |
| Sincronização | 10% | Início e fim por fala, cortes, deriva e sobreposição audível |
| Tradução | 10% | Sentido, negação, gênero, humor, ação e termos recorrentes |

Dar notas perceptivas de 0 a 10 e justificar com tempos. Se faltar um critério, informar a cobertura e deixar a nota global em aberto. A meta proposta é 9,5. Uma troca de personagem confirmada, uma fala essencial perdida ou um corte que mude o sentido impede a aprovação, mesmo com média alta.

## 3. Ficha de correção para o Claude

Para cada achado, registrar os seguintes dados.

| Campo | Conteúdo |
|---|---|
| Prioridade e localização | P0, P1 ou P2, tempo no vídeo, tempo no relatório, ID e personagem |
| Evidência | Original, texto adaptado, o que se ouve, resultado do reconhecedor e duração disponível |
| Resultado esperado | Como deve soar e qual intenção precisa sobreviver ao encaixe |
| Diagnóstico | Fato medido, hipótese principal, hipótese alternativa e confiança |
| Onde investigar | Projeto, commit, etapa, arquivo e função somente se conferidos no código correspondente |
| Experimento mínimo | Uma variável por vez, mesma entrada e semente, cache correspondente à configuração |
| Aceite e regressão | Condição objetiva, escuta A/B e outro trecho inédito que precisa continuar bom |

**P0** pede escuta antes de publicar. **P1** afeta a qualidade percebida. **P2** pede conferência de elenco ou acabamento. Os alertas de máquina são candidatos à revisão. Registrar também o que melhorou e quais falas devem permanecer intactas.

### Como isolar a causa

| Sintoma | Teste técnico | Critério de aceite |
|---|---|---|
| Voz troca ao gritar | Fixar texto, semente e referência natural. Variar só a guia emocional. Comparar com duas falas limpas do mesmo personagem e com o candidato mais parecido. | A emoção muda e a pessoa permanece reconhecível sem troca no meio da frase. |
| Figurante soa como protagonista | Conferir o vínculo entre segmento, ID de personagem, voz cadastrada e arquivo realmente usado. Repetir com três personagens e uma fala curta. | A referência usa a voz prevista ou há aviso de emergência identificável. |
| Pronúncia parece estrangeira | Comparar a mesma síntese com e sem guia em inglês. Ouvir as vogais tônicas e o fim da palavra antes de alterar a velocidade. | Dois ouvintes entendem a fala sem legenda e a voz continua reconhecível. |
| Frase curta ficou embolada | Comparar tomada bruta, voz encaixada e mixagem. Medir tempo de fala ativa, pausas e espaço até a réplica. Verificar se o original contém uma interrupção. | Perguntas e palavras essenciais continuam audíveis, sem invadir a resposta nem ultrapassar o teto configurado. |
| Troca de sentido | Rever as duas falas anteriores e posteriores, intenção e sujeito. Testar alternativas de duração parecida antes da síntese. | A decisão, ameaça, piada ou pergunta continua tendo o efeito esperado. |
| Rádio, combate ou vozes simultâneas | Ouvir voz isolada e fundo separadamente. Comparar a identificação com outra fala limpa fora do combate. | A fala segue compreensível, sem inglês residual perceptível, preservando o ambiente. |

## 4. Exemplo de devolutiva técnica

**P0 · 00:27,62 do recorte · SEG_0034 · Jason · rodada 29 integrada**

- **Observação.** A primeira pergunta de “Por quê? Louca?” sai embolada. É possível distinguir “louca”. O reconhecedor registrou “Ok. Louque.”. O relatório indica janela de 0,70 s, aceleração de 1,15× e excesso de 76 ms.
- **Hipóteses.** A pressão de tempo pode prejudicar a articulação. A referência intensa e a segmentação da interrupção do policial também merecem teste. O relatório sozinho não separa as causas.
- **Experimento.** Ouvir o inglês isolado e marcar as duas perguntas e a intervenção. Comparar a tomada sem ajuste e a encaixada. Se a tomada bruta já estiver ruim, variar só a referência. Se piorar no encaixe, testar nova distribuição das pausas. Preservar a ordem audível do original.
- **Aceite.** As duas perguntas são compreensíveis sem legenda, a provocação continua perceptível, a voz é a mesma e a fala seguinte permanece inteligível. Repetir em outro diálogo curto com interrupção para evitar uma regra específica da cena.

## 5. Separar os projetos

No DubExpress, a investigação pode começar em `completo.py` para elenco e referências, `dub.py` para escolha de tomada e conferência, `timbre.py` para ajustes e `triagem.py` para a ordem de escuta. No Dub, conferir os componentes efetivamente usados na rodada antes de recomendar uma alteração. Uma execução integrada pode ter tradução de um projeto e síntese de outro.

Fechar cada análise com até três correções prioritárias, o que preservar e um trecho novo para testar. Registrar regressões por personagem mesmo quando a média geral melhora.
