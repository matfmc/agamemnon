# Agamemnon

Agente que lê os processos do SEI do ICMBio e extrai informações com regras próprias, no mesmo
modelo do [Patroclos](https://github.com/matfmc/patroclos). A coleta e o download dos documentos
ficam com o [Omnius](https://github.com/matfmc/omnius); o Agamemnon monta os pacotes, extrai com o
Claude (`claude -p`), valida no schema e grava o resultado.

```
Omnius (coleta SEI) ──> pacotes .txt ──> Agamemnon: extração (claude -p) ──> JSON verificado ──> destino
```

Os processos não são só de autos de infração. A navegação e a coleta no SEI ficam no
Omnius; os processamentos, com ou sem modelo, ficam aqui. As regras de extração e o destino
dos dados ainda serão definidos.

## Caixa em uso (regra dura)

Toda ida ao SEI passa a caixa (unidade) ao Omnius e a mostra na tela. A caixa padrão é a
caixa de trabalho de quem usa, `AGAMEMNON_CAIXA` no `.env` (sem ela, **Auto de Infração**),
igual ao `SEI_UNIDADE` do Omnius; `AGAMEMNON_CAIXAS` lista todas as caixas da pessoa. Outra
caixa só quando quem roda pede, e aí o Omnius avisa e o painel a destaca como fora da padrão.
Nos exemplos abaixo, a caixa de trabalho é a Auto de Infração.

## Lista de uma caixa

```powershell
.\scripts\listar-caixa.ps1 -Caixa 'EI CT Itaituba' -Esperado 1983 -NovaJanela
```

Abre uma janela de comando, pede a pasta de salvamento, lê o Controle de
Processos da caixa pelo Omnius, sem abrir processo nenhum, confere o total com o que o SEI
declara e grava `<pasta>\agamemnon\caixas\<caixa>\processos-<data>.csv`, com as colunas
`processo` (com máscara) e `processo_numeros` (só dígitos), separadas por `;` e as duas como
texto (aspas em todos os campos). O log da rodada fica em `logs/`.

Se já havia uma lista da caixa, a rodada diz quantos processos entraram e quantos saíram.
Para abrir no Excel sem perder o zero da frente dos 17 dígitos, importe o CSV como texto.

## Árvores de uma caixa

```powershell
.\scripts\arvores-caixa.ps1 -Origem 'EI CT Itaituba' -Limite 20 -NovaJanela   # piloto
.\scripts\arvores-caixa.ps1 -Origem 'EI CT Itaituba' -NovaJanela              # todos
```

Lê a lista já gravada da caixa de origem e pede ao Omnius a árvore de cada processo (a lista de
documentos; o conteúdo não é baixado). A navegação é pela caixa padrão, Auto de Infração, para
não mexer na fila da caixa de origem; `-Caixa` muda isso. A rodada é retomável: o que já tem
árvore não volta ao SEI, então rodar de novo só busca o que faltou.

Saída: uma pasta por processo em `<pasta>\agamemnon\<processo>\` (`arvore.json` e
`documentos.csv`) e um CSV único, `<pasta>\agamemnon\caixas\<origem>\documentos-<data>.csv`,
com todos os documentos de todos os processos. O documento que aparece na árvore mas a caixa da
consulta não pôde abrir sai com a coluna `acesso` marcada "NÃO OBTEVE ACESSO". Para regerar os
CSVs sem ir ao SEI: `uv run python -m agamemnon.arvores "EI CT Itaituba" --sem-baixar`.

Com `-NovaJanela`, cada rodada abre como uma aba do Windows Terminal (ou uma janela comum, se ele
não estiver instalado) e fecha sozinha 5 segundos depois de terminar bem. Se
a rodada parar com erro, a janela fica aberta até alguém ler e apertar Enter.

## Histórico dos processos de uma caixa

```powershell
.\scripts\historicos-caixa.ps1 -Origem 'EI CT Itaituba' -Limite 20 -NovaJanela   # piloto
.\scripts\historicos-caixa.ps1 -Origem 'EI CT Itaituba' -NovaJanela              # todos
```

Funciona como as árvores: lê a lista da caixa de origem, navega pela Auto de Infração e é
retomável. O Omnius guarda o histórico completo de cada processo ("Consultar Andamento").
Saída: `historico.csv` na pasta de cada processo e o CSV único
`<pasta>\agamemnon\caixas\<origem>\historico-<data>.csv`, com data e hora, unidade, CPF e
nome do servidor e a descrição de cada andamento, do mais antigo para o mais novo.

O histórico é o dado mais sensível da coleta: tem CPF e nome de servidores e, nas descrições,
nomes e e-mails de pessoas de fora. Fica só na pasta de salvamento.

## Documentos dos maiores processos

```powershell
.\scripts\documentos-caixa.ps1 -Origem 'EI CT Itaituba' -Top 2 -NovaJanela    # piloto
.\scripts\documentos-caixa.ps1 -Origem 'EI CT Itaituba' -Top 50 -NovaJanela   # os 50 maiores
```

Escolhe os processos com mais documentos (pelo CSV das árvores) e pede ao Omnius TODOS os
documentos de cada um, pela caixa Auto de Infração, com 8 sessões (`-Paralelo` muda). Documento
sem acesso não é tentado em outras caixas: fica "NÃO OBTEVE ACESSO". A rodada é retomável por
processo: o que já terminou não volta ao SEI; o processo interrompido no meio recomeça.

Os arquivos ficam em `<pasta>\omnius\documentos\<processo>\`, cada documento com o original
(`.html`, `.pdf` ou a extensão do arquivo) e o texto extraído ao lado (`.txt`). No fim sai
`catalogo-documentos-<data-hora>.csv`, ao lado dos CSVs da caixa, com uma linha por documento:
situação, tipo de arquivo, tamanho, páginas, se tem texto e se precisa de OCR.

Todo catálogo grava ao lado `inacessiveis-documentos-<data-hora>.csv` (um por documento que não
veio, com o motivo: sem acesso pela caixa, cancelado, movido) e `inacessiveis-processos-...csv`.
Com `-Inacessiveis <csv>` e `-Caixa`, a rodada tenta de novo, por outra caixa, só os processos
desse CSV que valem a tentativa; o que já veio não volta ao SEI. Usar outra caixa é exceção à
regra da Auto de Infração: só a pedido de quem supervisiona.

Na janela aparece a barra dos processos e, embaixo, uma linha por sessão com o documento que
ela está baixando. O cartão do Corrin mostra o mesmo, mais documentos/s e MB/s.

## Tabela de processos

```powershell
uv run python -m agamemnon.tabela "EI CT Itaituba"
```

Não vai ao SEI. Junta os CSVs mais recentes da caixa (lista, árvores, histórico e catálogo) em
`tabela-processos-<data-hora>.csv`, com uma linha por processo. As colunas simples trazem
identificação, tipo do processo, totais, datas do primeiro e do último documento e andamento,
acesso, tamanho, páginas e OCR. O que num banco seria outra tabela vai em JSON na célula:

| Coluna | JSON |
|---|---|
| `documentos` | Um objeto por documento: SEI, título, tipo, formato, data, unidade, assinaturas, situação, arquivo, páginas, OCR |
| `andamentos` | Um objeto por andamento, do mais antigo para o mais novo, com CPF e nome do servidor |
| `formatos`, `tipos_arquivo`, `situacoes`, `tipos_documento`, `unidades_geradoras` | Contagem de documentos por valor |

A data de um documento é a do primeiro andamento que cita o número SEI dele: quando ele entrou
no processo, e não a data escrita nele. O acesso vem do catálogo, e não da coluna `acesso` das
árvores. Antes de gravar, o programa confere os totais com os CSVs de origem e para se não
baterem. As células JSON passam do limite de 32 mil caracteres do Excel: leia com Python,
DuckDB ou banco. Por repetir o histórico, a tabela tem dado pessoal e fica só na pasta de salvamento.

### Ver a tabela no navegador

```powershell
uv run python -m agamemnon.visualizador "EI CT Itaituba" --abrir
```

Lê a tabela mais recente e grava a pasta `visualizador\` ao lado dela: `index.html` (a página),
`processos.js` (as colunas simples) e `p\<processo>.js` (um arquivo por processo, lido ao
clicar). Abre com dois cliques no `index.html`, sem servidor. Em cima fica a tabela de
processos, com busca, filtro por ano e tipo e ordenação pelo cabeçalho; clicar numa linha abre
o processo, com os documentos (e o link para o arquivo baixado e o texto), os andamentos e o
resumo. É só leitura, e tem os mesmos dados pessoais da tabela. Depois de gerar uma tabela
nova, rode de novo para a página acompanhar.

O catálogo grava o caminho absoluto de cada arquivo na máquina da coleta. Ao gerar a página, o
caminho até `omnius\documentos\` é trocado pela pasta de salvamento atual, então os links
continuam abrindo depois de mover a pasta para outro disco ou outra máquina.

Se a caixa tiver `respostas-*.csv` (abaixo), a página lê o mais recente: a lista ganha, logo
depois do processo, uma coluna por pergunta já respondida, na ordem do formulário, com `≠` onde
GAIJUL e SEI não batem; a coluna do processo fica parada ao rolar para o lado. As perguntas que
esperam o modelo só entram na lista quando tiverem resposta. O processo ganha a aba "Respostas",
uma seção por pergunta, com a fonte e a divergência destacadas.

Se houver respostas do modelo (`modelo\<rodada>\modelo-respostas-*.csv`, de `agamemnon.lote`,
mais abaixo), a página também lê a mais recente: rodadas da caixa inteira (`caixa-*`) vêm antes
dos pilotos (`piloto-*`) e, entre iguais, vale o arquivo mais novo. Na lista, o processo que o
modelo já leu mostra o valor do modelo, com `≠ ref.` onde ele não concorda com a referência e
`✎ GAIJUL` onde a revisão corrigiu o GAIJUL; o que ele ainda não leu mostra o valor sem modelo,
em itálico apagado. Um filtro novo separa "com/sem resposta do modelo", "diverge da referência"
e "GAIJUL corrigido". Na aba "Respostas", cada pergunta mostra o valor e o detalhe do modelo, a
evidência (com o link para o documento citado, pelo número SEI), fonte, confiança, referência e
sua origem, a decisão e o motivo da revisão; embaixo fica a resposta sem modelo. Como o lote
regrava o CSV a cada bloco, basta rodar o visualizador de novo para a página pegar os blocos
novos.

Sinais de confiabilidade (o botão "Legenda" no cabeçalho explica todos):

- **Fundo da célula:** confiança do modelo. Sem cor quando é alta, amarelo para média, laranja
  para baixa ou sem evidência, vermelho quando a revisão ficou indeterminada.
- **Bolinha antes do valor:** de onde veio a resposta. Verde é o consenso das leituras A e B,
  azul a revisão (Sonnet), roxo a revisão reforçada (Opus), e um círculo vazio indica uma
  leitura só.
- **Marcas:** `∅` para sem evidência e `?` para indeterminada. Sem modelo, um selo pequeno diz
  de onde veio o valor (GAIJUL, título, árvore, andamentos).
- **Coluna "Confiab.":** nota de 0 a 100 do processo, com uma barra da proporção de respostas
  por nível. É a média com pesos 1 · 0,6 · 0,25 · 0, e a resposta que discorda da referência
  vale metade. Dá para ordenar por ela e começar pelos processos mais duvidosos. Vazio
  vai sempre para o fim da ordenação.
- **Filtros:** também "diverge do GAIJUL", "diverge do cruzamento", "baixa confiança ou sem
  evidência", "revisão indeterminada" e "decidido por revisão".
- **Aba Respostas:** uma faixa no topo conta as perguntas por sinal, e clicar filtra as
  perguntas. Cada pergunta tem a borda da cor do pior sinal e selos de origem, confiança,
  referência (GAIJUL ou cruzamento), evidência e SEI citado achado ou não entre os documentos.
  O valor do modelo e o sem modelo ficam lado a lado, destacados quando diferem.

Tabela, filtros e segmentação (tudo na própria página, sem servidor):

- **Filtro por coluna:** o `▾` de cada cabeçalho abre um menu para ordenar, agrupar, segmentar,
  ocultar e filtrar. Texto e ano filtram por lista de valores com contagem, procura e "só este",
  como no Excel. Números e datas filtram por intervalo de/até. As contagens do menu e dos
  segmentadores consideram todos os outros filtros, menos o da própria coluna.
- **Busca por campo:** `p11:homologado` (contém), `tipo="auto de infração"` (igual; aspas para
  espaços), `conf<50`, `parado>=1095`, `ultdoc>2026-01-01`, e `-` na frente nega. Os campos são
  `p01` a `p21`, `conf`, `ano`, `tipo`, `unidade`, `docs`, `parado`, `andamentos`, `ultdoc`,
  `ultand`, `sinais`, `faixa` ou o começo do título da coluna. Texto solto procura no processo,
  no tipo, na unidade e no nº do AI.
- **Etiquetas:** cada filtro ativo vira uma etiqueta com `✕` abaixo do cabeçalho. Busca,
  filtros, agrupamento e ordem ficam no endereço da página (`#v=…&p=<processo>`), então um
  favorito volta ao mesmo recorte.
- **Segmentar:** painel à esquerda com barras clicáveis. O padrão traz situação do modelo,
  faixa de confiabilidade, sinais do modelo, ano, tipo e unidade; "＋ segmentar por…" junta
  qualquer outra coluna.
- **Origem das respostas:** de onde veio cada resposta.
  - Da rodada de agentes: consenso das leituras A e B, revisão Sonnet, revisão Opus ou uma
    leitura só.
  - Das regras determinísticas (sem modelo).
  
  Por processo, use o segmentador "Origem das respostas" (o processo entra se tem pelo menos
  uma resposta daquela origem). Por pergunta, use o bloco "Origem desta resposta" no `▾` da
  coluna. Na busca: `origem:opus` ou `p11o:opus`.
- **Agrupar** por uma coluna: grupos que abrem e fecham, com processos, nota média e
  divergências.
- **Tabela cruzada:** contagem de linhas × colunas sobre o que está filtrado; o clique numa
  célula filtra a lista.
- **Colunas:** mostrar, ocultar e arrastar para reordenar. A escolha fica guardada neste
  navegador. Shift+clique no cabeçalho ordena por mais de uma coluna.
- **Exportar CSV:** baixa o que está na lista, com as colunas visíveis, em UTF-8 e separado por
  `;`.
- **Rodapé:** totais do recorte (processos, documentos, nota média, divergências, GAIJUL
  corrigido, baixa confiança).

Sem conferência humana: as respostas levantadas valem como estão, e a página só lê. Não há
marcar como conferido, observação nem correção de valor. Para pesar cada resposta, use o
índice de confiabilidade e os sinais acima. A pasta `<caixa>\revisao\`, de uma versão antiga
da página, não é mais lida.

## Respostas do formulário sem modelo

```powershell
uv run python -m agamemnon.respostas "EI CT Itaituba"
uv run python -m agamemnon.respostas "EI CT Itaituba" --gaijul 'C:\outro\autos.csv'
```

Não vai ao SEI nem usa modelo de linguagem. Cruza a tabela de processos mais recente da caixa
com o CSV do GAIJUL (o banco de autos de infração) mais recente de `<pasta>\gaijul\` e grava,
ao lado da tabela, `respostas-<data-hora>.csv` (`;`, aspas em tudo), uma linha por processo, na
ordem da tabela. O CSV do GAIJUL baixado do sistema vai para `<pasta>\gaijul\` à mão (cópia).
O cruzamento é pela coluna `processo` do GAIJUL reduzida a dígitos igual a `processo_numeros`.

Cada pergunta tem colunas `pNN_...` e uma `pNN_fonte`: `gaijul`, `titulo` (número ou instância
lidos no título), `tipo_documento` (presença do tipo na árvore), `arvore` (outro campo da
árvore, como a unidade geradora), `andamentos`, `tipo_processo`, combinações com `+`,
`pendente: modelo` ou vazio. Quando GAIJUL e SEI respondem a mesma coisa, o principal é o
GAIJUL; o SEI vai em `pNN_sei_...` (contraprova) e `pNN_diverge` marca "sim" quando não batem.
Sem linha no GAIJUL, o principal vem do SEI.

| Pergunta | Como se responde |
|---|---|
| 1 É auto de infração? | Sim com evidência: linha no GAIJUL, documento "Auto de Infração", tipo do processo (auto ou apuração de infrações); diz quais de auto, relatório de fiscalização e anexos faltam. Sem evidência, o tipo pelo resumo fica para o modelo |
| 2 Nº do auto | GAIJUL `numero_ai`-`serie`; contraprova no título do "Auto de Infração" (código alfanumérico do GAIJUL é procurado inteiro no título) |
| 3, 4 Embargo e apreensão | GAIJUL (`embargo`/`termos_emb`, `apreensao`/`termos_apr`); contraprova: quantos "Termo de Embargo"/"Termo de Apreensão" há na árvore |
| 5, 6, 7 Último documento | O de maior `ordem` entre os de tipo DOCUMENTO. Data: a da última assinatura nos andamentos ("Assinado Documento <SEI>"), porque o campo `assinaturas` não traz data; sem ela, a de entrada no processo, e a fonte diz qual |
| 11, 12 Julgamentos | GAIJUL; contraprova: títulos "Decisão de Julgamento"/"Julgamento" com a instância (1ª ou 2ª), e para a 2ª também "Decisão de Recurso" e "Decisão da Presidência". Diverge quando um lado tem decisão e o outro não |
| 13 Data da decisão | GAIJUL; contraprova: data de assinatura dessas decisões. Diverge quando passa de 30 dias |
| 16, 18 Ciência e alegações finais | Só indícios, pelos tipos (AR, notificação, certidões, editais); `pNN_confirmacao` fica para o modelo |
| 17 Relatório circunstanciado | Presença e quantidade pelo tipo |
| 19 Histórico | Intervalos entre andamentos consecutivos: quantos passam de 3 anos (1.095 dias), o maior e, em JSON, cada um deles (início, fim, dias, unidade e servidor do andamento que encerrou) |
| 20 Lavratura | GAIJUL `data_lavratura` |
| 21 PFE | Título com PFE, documento gerado em unidade da PFE ou andamento nela; diz qual evidência. "Indício" quando só há andamento |
| 8, 9, 10, 14, 15 | Pendentes para o modelo. 10, 14 e 15 levam o GAIJUL como apoio (`pNN_apoio_gaijul_...`) |

Processo com mais de um auto no GAIJUL: cada coluna que vem do auto traz um valor por auto, na
ordem de `p02_numero_ai`, separados por ` | ` (e `-` para vazio). Antes de gravar, o programa
confere que há uma resposta por linha da tabela e para se não bater. No fim mostra, na janela e
no painel, a cobertura: por pergunta, quantos processos têm resposta, por fonte, e quantas
divergências. O arquivo tem nome de servidor (pergunta 19) e fica só na pasta de salvamento.

## Autuações de flora (Excel)

```powershell
uv run python -m agamemnon.flora "EI CT Itaituba"
```

Não vai ao SEI nem usa modelo. Grava `flora-autuacoes-<data-hora>.xlsx` ao lado da tabela, com
uma linha por auto de infração do GAIJUL e o que já existe do processo (último documento,
andamentos, julgamento, respostas do modelo). Precisa da tabela e das respostas sem modelo.

| Aba | O que tem |
|---|---|
| Resumo | Totais dos recortes e dos indícios de incêndio, por artigo, ano de lavratura e UC |
| Recorte geral | Autos com algum artigo de flora do Decreto 6.514/2008 (43 a 60) |
| Recorte específico | Autos com algum dos artigos de `ESPECIFICO` (43, 49, 50, 51, 52, 58, 58-A, 58-B, 60) |
| Incêndios | Autos e processos com indício de fogo, com o trecho e o SEI do documento |
| A conferir | Processos de auto sem linha no GAIJUL, com o artigo lido no texto, e autos sem artigo |
| Notas | Como cada coisa foi contada |

O auto entra num recorte quando qualquer um dos seus artigos (1, 2 e os vigentes depois do
julgamento) está nele. O indício de incêndio tem quatro níveis:

1. artigo de fogo (58, 58-A, 58-B);
2. fogo, incêndio ou queimada na descrição do auto no GAIJUL;
3. as mesmas palavras no auto, no relatório de fiscalização ou nos termos, em frase que só
   aquele processo tem;
4. idem, em frase que aparece em outros processos.

Não contam "arma de fogo", o fogo usado pela fiscalização para destruir bens apreendidos, nem a
frase repetida em 12 processos ou mais (`PADRAO`): é contexto copiado de relatório em relatório.
Os níveis 3 e 4 são indício para leitura humana, e não contagem fechada. A maioria dos autos é
PDF só com imagem, sem OCR, então quem responde no texto é o relatório de fiscalização.

O processo sem linha no GAIJUL fica fora dos totais: os artigos citados junto do Decreto 6.514
são procurados no auto e no relatório de fiscalização e, sem nada neles, nos demais documentos
(aí só o artigo citado mais de uma vez). A planilha tem nome de autuado e trechos de documentos
e fica só na pasta de salvamento.

## Respostas do formulário pelo modelo

```powershell
.\scripts\lote-caixa.ps1 -Origem 'EI CT Itaituba' -Piloto 20 -Desde 2022               # piloto
.\scripts\lote-caixa.ps1 -Origem 'EI CT Itaituba' -Todos -Desde 2022 -Orcamento 90     # escopo, com teto de gasto
.\scripts\lote-caixa.ps1 -Origem 'EI CT Itaituba' -Rodada <nome>                       # retoma
```

Não vai ao SEI. Responde as 21 perguntas do formulário com o modelo, pela Message Batches API
(metade do preço, resposta em minutos ou horas), e usa as respostas sem modelo e o GAIJUL só
como referência. A chave vem de `scripts\chave-claude.ps1`: `ANTHROPIC_API_KEY` já no ambiente, o
1Password (item `chave api Claude`, workspace no item `omnius`) ou digitada na janela, sem aparecer;
nada é gravado. O andamento aparece na janela e no Corrin, se estiver aberto.

`-Desde` deixa só os processos desse ano de protocolo em diante. A ordem é a de prioridade:
autos de infração primeiro, do ano mais antigo do escopo ao mais novo, depois os demais. A
rodada anda em blocos de 200 processos e, com `-Orcamento` (US$), para antes do bloco que
passaria do teto, pela média gasta até ali; o resto sai retomando com um teto maior.

1. **Pacote** (`agamemnon/pacotes.py`): índice dos documentos, andamentos e texto. Vão inteiros,
   até 40 mil caracteres, os documentos que decidem as perguntas (auto, termos, relatórios,
   decisões, pareceres, notificações, AR, certidões, editais, alegações, ofícios, recursos,
   resumos, informações) e o último documento; dos demais, trechos em volta de palavras-chave.
   Documento cancelado, sem acesso, movido ou anexado não entra.
2. **Leituras A e B** (Haiku 5.5, esforço médio), às cegas, enviadas juntas: A recebe os
   documentos do mais recente para o mais antigo; B, primeiro os que reúnem o processo
   (decisões, julgamentos, resumos, relatórios, informações), também do mais recente. Cada
   resposta traz valor, detalhe, SEI, trecho literal e confiança, num schema fechado. As regras
   estão em `agente/leitura.md`.
3. **Conferência** sem modelo: o SEI citado existe no processo e o trecho está no pacote,
   aceitando pequenas diferenças (85% das sequências de 4 palavras precisam aparecer).
4. **Revisão** do que A e B discordam, do que tem evidência que não confere ou confiança baixa, e
   do que diverge da referência, com um pacote menor: índice e andamentos completos, texto só dos
   documentos ligados aos itens. A reforçada (referência do GAIJUL, ou divergência GAIJUL × SEI
   já marcada no cruzamento) vai ao Opus 5.5 com esforço alto e só corrige o GAIJUL com evidência
   literal e conclusiva, salvo nos julgamentos (p11 a p13): o GAIJUL pode estar desatualizado, e
   a decisão assinada no SEI prevalece. A comum vai ao Sonnet 5.5 (`agente/revisao.md`).
5. **Consolidação**: `modelo-respostas-<rodada>.csv` (por pergunta: valor, detalhe, fonte,
   confiança, SEI, evidência, referência, se concorda com ela, decisão e motivo da revisão) e
   `resumo.json` (concordância e custo).

Tudo fica em `<pasta>\agamemnon\caixas\<caixa>\modelo\<rodada>\`, com os pacotes, o resultado
bruto de cada lote e o `estado.json`. A rodada é retomável: lote enviado não é reenviado, e o
que falhou vai num lote novo, até 3 vezes.

## Atualizar e ver o que mudou

Para atualizar os processos de uma caixa noutro dia, na ordem:

```powershell
..\corrin\scripts\abrir-painel.ps1
.\scripts\listar-caixa.ps1 -Caixa 'EI CT Itaituba' -NovaJanela
.\scripts\arvores-caixa.ps1 -Origem 'EI CT Itaituba' -Atualizar -NovaJanela
.\scripts\historicos-caixa.ps1 -Origem 'EI CT Itaituba' -Atualizar -Paralelo 16 -NovaJanela
```

Sem `-Atualizar`, árvores e históricos só buscam os processos que ainda não têm arquivo (os
que entraram na caixa). Com ele, tudo é baixado de novo: é o único jeito seguro de saber se
um processo ganhou documento ou andamento, porque a tela da caixa não avisa.

Antes de regravar o CSV de cada processo, a rodada o compara com o que acabou de vir e grava,
ao lado dos CSVs da caixa, `mudancas-arvores-<data-hora>.csv` e
`mudancas-historicos-<data-hora>.csv`: uma linha por documento novo, que saiu da árvore ou que
mudou (título, formato, acesso) e por andamento novo, com a hora da coleta anterior e da atual.
O resumo aparece na janela e no painel ("3 processos mudaram: ..."). Sem mudança, nenhum
arquivo é criado.

Todo CSV tem a coluna `coletado_em`, com a hora em que aquele dado veio do SEI. A comparação
só enxerga o que mudou entre duas coletas.

## Acompanhamento ao vivo

A janela de comando fica curta: a abertura com a arte, a caixa, uma linha de andamento que
se atualiza no lugar e o resultado. O detalhe, página por página, vai para o diário
(`logs/eventos-<data>.jsonl`, pelo `agamemnon/diario.py`), que o painel web
[Corrin](https://github.com/matfmc/corrin) lê: uma página, só de leitura, com a caixa em uso,
o andamento, as etapas e um terminal embutido. Para abrir o painel:

```powershell
..\corrin\scripts\abrir-painel.ps1
```

Processamento novo: use `Diario(...).diga(...)` no lugar de `print` e ele aparece no painel
sem mudar a página.

## Pasta de salvamento

Tudo o que vem do SEI tem dado pessoal e fica fora de qualquer repositório git. As rodadas que
baixam do SEI (lista da caixa, árvores, históricos e documentos) começam abrindo a janela do
Windows de escolher pasta, já na última usada; dá para criar uma pasta nova nela. Cancelar
encerra sem baixar nada, e uma pasta dentro de repositório git é recusada com aviso. Os demais
programas perguntam no terminal (Enter mantém a última). `--pasta` (ou `-Pasta` no script)
responde sem perguntar, e `AGAMEMNON_SELETOR=0` no `.env` troca a janela pela pergunta no terminal.

| Dentro da pasta | O que é |
|---|---|
| `omnius\` | O que o Omnius baixa: banco, HTML bruto, documentos |
| `agamemnon\` | O que o Agamemnon produz: listas das caixas, árvores exportadas, pacotes |
| `gaijul\` | CSVs exportados do GAIJUL (autos de infração), lidos por `agamemnon.respostas` |

A sugestão da primeira vez é `Desktop\Agamemnon-dados` (ou `AGAMEMNON_DADOS` no `.env`).

## Estrutura

| Caminho | O que é |
|---|---|
| `agente/prompt.md` | Prompt de cada volta do loop |
| `agente/registro.schema.json` | Schema do registro extraído de um processo |
| `agamemnon/config.py` | Caminhos e configuração lidos do `.env` |
| `agamemnon/omnius.py` | Monta a chamada do Omnius, sempre com a caixa |
| `agamemnon/caixa.py` | Lista os processos de uma caixa e grava o CSV |
| `agamemnon/painel.py` | Abertura da janela: a arte do Agamemnon e o letreiro |
| `agamemnon/diario.py` | Linha na janela e no log que o painel web lê (cópia do contrato do Corrin) |
| `scripts/listar-caixa.ps1` | Abre a janela `NAO FECHAR` e roda a lista da caixa |
| `agamemnon/arvores.py` | Árvores de todos os processos de uma caixa e o CSV único de documentos |
| `scripts/arvores-caixa.ps1` | Abre a janela `NAO FECHAR` e roda as árvores da caixa |
| `agamemnon/historicos.py` | Histórico de todos os processos de uma caixa e o CSV único de andamentos |
| `scripts/historicos-caixa.ps1` | Abre a janela `NAO FECHAR` e roda os históricos da caixa |
| `agamemnon/documentos.py` | Baixa todos os documentos dos maiores processos e monta o catálogo |
| `scripts/documentos-caixa.ps1` | Abre a aba `NAO FECHAR` e roda o download de documentos |
| `agamemnon/tabela.py` | Junta tudo numa tabela de uma linha por processo, com documentos e andamentos em JSON |
| `agamemnon/respostas.py` | Responde o formulário sem modelo, cruzando a tabela com o GAIJUL, e grava `respostas-*.csv` |
| `agamemnon/flora.py` | Autuações de flora em Excel: recortes por artigo e indícios de incêndio, a partir do GAIJUL e do texto |
| `agamemnon/pacotes.py` | Monta o pacote de texto de um processo para o modelo |
| `agamemnon/lote.py` | Respostas pelo modelo em lote: leituras A e B, conferência, revisão e consolidação |
| `agente/leitura.md`, `agente/revisao.md` | Regras e perguntas da leitura e da revisão |
| `scripts/lote-caixa.ps1` | Lê a chave no 1Password e roda o lote |
| `agamemnon/visualizador.py` | Gera a página local da tabela: lista de processos e, ao clicar, documentos, andamentos e respostas |
| `agamemnon/visualizador.html` | A página em si, sem dado nenhum; o gerador a copia para a pasta de salvamento |
| `agamemnon/mudancas.py` | Compara uma coleta com a anterior e grava o relatório do que mudou |
| `agamemnon/arvore.py` | Baixa a árvore no SEI pelo Omnius e exporta tudo dela (`arvore.json` e `documentos.csv`): unidade geradora, assinaturas, formato, acesso, pastas |
| `agamemnon/decisao.py` | Regras da Decisão de 1ª instância: do rascunho à minuta marcada que o Omnius grava no SEI |
| `scripts/` | Scripts PowerShell (janelas de acompanhamento e, depois, o loop) |

## Ambiente

Requer Python 3.12+, [uv](https://docs.astral.sh/uv/), o Claude Code (`claude.exe` do app desktop, logado)
e o Omnius clonado ao lado, com `uv sync`. O caminho dele vai em `OMNIUS_DIR` no `.env` (sem ele, o
padrão é a pasta `omnius` ao lado deste repositório).

```powershell
copy .env.example .env   # ou montar-env.ps1, quando houver item no 1Password
uv sync
uv run python -m agamemnon.config   # confere os caminhos
```

O estado e os logs (`estado/`, `logs/`) ficam na pasta do projeto, fora do git. Os dados
coletados ficam na pasta de salvamento.

## Revisão da prescrição pelo Sonnet

Revê a prescrição processo a processo, com o processo inteiro (texto dos documentos já baixados), pelo
`claude -p` em Sonnet e **pela assinatura do Claude** (o script tira `ANTHROPIC_API_KEY` do ambiente).
Prompt em `agente/prescricao-revisao.md` (quadro de interrupção, quadro de prazos sem o texto riscado,
OJN PFE/ICMBio nº 32/2021, dívida ativa e decisões não condenatórias) e schema em
`agente/prescricao-revisao.schema.json`. O lote 1 sai da planilha consolidada: processos com auto ou
embargo em branco, sem conclusão, com confiança baixa, com divergência entre colunas, já prescritos,
com anulação, físicos digitalizados ou vencendo em menos de um ano.

```powershell
.\scripts\prescricao-revisao.ps1 -Planilha <consolidado.xlsx> -Rodada <nome> -Piloto 20   # piloto
.\scripts\prescricao-revisao.ps1 -Planilha <consolidado.xlsx> -Rodada <nome> -Paralelo 12 # todos; retoma
uv run python -m agamemnon.prescricao_revisao_saida "EI CT Itaituba" --planilha <consolidado.xlsx> --rodada <nome>
```

Guarda tudo em `<caixa>/prescricao/revisao-<rodada>/` (lista, pacotes, um JSON por processo, erros).
No limite de uso da assinatura, pausa 10 min e tenta de novo, até 6 vezes. A saída é uma planilha nova
(`...-revisao-prescricao.xlsx`) com as colunas antigas intactas e as "Nova –" ao lado, mais as abas
"Revisão prescrição", "Divergências", "Marcos (revisão)" e "Revisão – Fontes", e minutas .docx do
Relatório de Análise de Prescrição dos prescritos, em `relatorios/`.

## Processos de autoria desconhecida (minuta de edital e pontos de atenção)

```powershell
.\scripts\autoria-caixa.ps1 -Etapa transcrever -Origem 'EI CT Itaituba' -Rodada <nome> -Piloto 20 -Pasta <pasta> -NovaJanela
.\scripts\autoria-caixa.ps1 -Etapa analisar    -Origem 'EI CT Itaituba' -Rodada <nome> -Piloto 20 -Pasta <pasta> -NovaJanela
.\scripts\autoria-caixa.ps1 -Etapa docx        -Origem 'EI CT Itaituba' -Rodada <nome> -Pasta <pasta> -NovaJanela
```

Não vai ao SEI. Usa o `claude -p` pela assinatura do Claude, em três etapas (`agamemnon/autoria.py`):

1. **transcrever** (Sonnet, 6 em paralelo): PDF sem texto ou com menos de 500 caracteres por página
   e imagem viram PNG por página (`pypdfium2`), e o modelo transcreve pela ferramenta Read, com
   `[ilegível]` e `[incerto: ...]` (`agente/autoria-transcricao.md`).
2. **analisar** (Opus, um por vez): pacote com índice (cancelados e sem acesso marcados), andamentos
   sem CPF, texto dos documentos, transcrições e coordenadas dos KML (soltos ou em ZIP). O modelo pode
   abrir as imagens para confirmar dado duvidoso. Saída no schema `agente/autoria-analise.schema.json`:
   termos, infração, área, UC, coordenadas, bens e destino, conferências, decisão e perdimento, minuta
   do trecho variável do edital, pontos de atenção por gravidade e necessidade de saneamento.
3. **docx**: um documento único com uma seção por processo.

Tudo fica em `<caixa>\autoria\<rodada>\` (`imagens\`, `transcricoes\`, `pacotes\`, `respostas\`,
`erros.jsonl` e o `.docx`). As etapas são retomáveis com a mesma `-Rodada`.

## Decisões de 1ª instância (minutas para o Omnius)

```powershell
uv run python -m agamemnon.decisao 'C:\Users\matfm\Desktop\ICMBio\Agamemnon-dados\agamemnon\decisoes\rascunhos'
ascunhos'
```

Não vai ao SEI. Lê um rascunho por processo (TXT UTF-8 nomeado pelos 17 dígitos, sem
marcação), aplica as regras da decisão, confere o conteúdo e grava a minuta marcada em
`rascunhos\marcadas\` (ou em `--saida`). Quem grava no SEI é o Omnius, com
`incluir-documento --gravar --minutas <marcadas>` (guia em `docs/inclusao-decisoes-sei.md`
do Omnius). A divisão: **as regras ficam aqui; o Omnius só executa as marcas e confere que o
SEI gravou exatamente o que a minuta pede.**

Rascunho:

```text
PROCESSO 99999.000001/2026-00
INTERESSADO: AUTOR NÃO IDENTIFICADO
TERMO DE EMBARGO: ABCD1234
UNIDADE DE CONSERVAÇÃO: PARQUE NACIONAL FICTÍCIO

Trata-se de processo [...] a partir do Termo de Embargo ABCD1234 [...]:

“Descrição copiada do termo.”

Considerando que o julgamento [...] é de competência da Equipe de Julgamento Unificada de Primeira Instância – EJUNI [...];

Decide-se pela homologação do Termo de Embargo ABCD1234. [...]

Equipe de Julgamento Unificada de Primeira Instância
EJUNI/CGPRO/ICMBio
```

Regras (`agamemnon/decisao.py`):

- **Tabela:** sem CPF, vai `-------`. As linhas que começam com `TERMO` vão juntas para a
  linha AUTO DE INFRAÇÃO do modelo do SEI, com o rótulo trocado.
- **Itálico:** o parágrafo que começa com aspas (a descrição citada do termo).
- **Negrito:** a assinatura; cada menção `Termo de <tipo> <código>` aos termos da tabela; o
  nome da Equipe de Julgamento Unificada de Primeira Instância onde aparecer.
- **Conferência de conteúdo:** o rascunho é do processo do nome do arquivo; tem interessado,
  unidade de conservação e termo; cada termo da tabela é citado no corpo; há a descrição
  entre aspas. Rascunho com problema não gera minuta, e a rodada sai com código 1.

Os rascunhos têm dados dos processos: ficam na pasta de salvamento, fora do git.
