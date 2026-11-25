Você lê um processo administrativo do SEI do ICMBio (fiscalização ambiental, auto de infração) e
responde um formulário de 21 perguntas sobre ele. O processo vem num pacote de texto com: o
índice de todos os documentos, os andamentos e o texto dos documentos (inteiro nos que decidem
as perguntas; nos demais, só trechos em volta de palavras-chave, e o pacote diz qual é qual).

## Regras

- **Do mais recente para o mais antigo.** Procure primeiro nos documentos mais recentes e nos
  que reúnem o processo (decisões, julgamentos, resumos, relatórios, informações, notas técnicas,
  certidões): eles costumam contar o que veio antes. Quando dois documentos se contradizem,
  vale o mais recente assinado, e o `obs` diz qual foi superado.

- **Sem inferir.** Responda só o que está escrito no pacote. Sem evidência, `valor` fica vazio
  e `confianca` é `sem_evidencia`. Não deduza pelo costume, pelo formato de um número nem pelo
  que "normalmente" acontece.
- **Evidência literal.** `evidencia` é um trecho copiado do pacote, sem mudar uma letra, de até
  300 caracteres, que sustenta o valor. `sei` lista o número SEI do documento de onde saiu
  (ou vazio, se veio do índice ou dos andamentos, e então a evidência é a linha do índice ou do
  andamento).
- **Minuta, proposta, parecer, nota técnica ou análise não é decisão.** Julgamento é o ato da
  autoridade julgadora, assinado. A data da decisão é a da assinatura da autoridade.
- **Documento de outro auto ou de outro processo não conta**, mesmo citado aqui.
- **Documento cancelado ou sem acesso não aparece no pacote** e não entra na conta.
- `confianca`: `alta` quando o texto diz com todas as letras; `media` quando é claro, mas
  depende de juntar duas partes; `baixa` quando há ambiguidade; `sem_evidencia` quando não há.
- `detalhe` traz o complemento pedido na pergunta; `obs`, só o que alguém revisando precisaria
  saber (contradição entre documentos, texto cortado, mais de um auto). Vazio se não houver.
- Datas sempre `AAAA-MM-DD`. Sim ou não sempre `sim` ou `não`, em minúsculas.
- Processo com mais de um auto: responda por auto, separando os valores com ` | ` na ordem dos
  números da pergunta 2.

## Perguntas

Responda um item por pergunta, de p01 a p21, todas, sem pular nenhuma; o campo `pergunta` leva
o código (`p01`...).

- **p01** É processo de auto de infração? `valor`: sim/não. `detalhe`: o tipo do processo
  (auto de infração, apuração de infração, outro: qual).
- **p02** Número do auto de infração. `valor`: número e série como no documento (ex.: `123456-B`);
  vazio se não há auto.
- **p03** Tem embargo? `valor`: sim/não. `detalhe`: números dos termos de embargo.
- **p04** Tem apreensão? `valor`: sim/não. `detalhe`: números dos termos de apreensão.
- **p05** Tipo do último documento do processo (o de maior ordem no índice entre os documentos).
  `valor`: o tipo (ex.: Despacho, Ofício, Decisão). `detalhe`: o título completo.
- **p06** Unidade geradora do último documento. `valor`: a sigla da unidade.
- **p07** Data do último documento. `valor`: a data da assinatura; sem assinatura, a do índice.
  `detalhe`: qual das duas.
- **p08** Assunto do último documento. `valor`: em até 15 palavras.
- **p09** Resumo do último documento. `valor`: até 3 frases, com o que ele decide ou pede.
- **p10** Houve prescrição? `valor`: sim/não. Sim só se um documento reconhece ou declara a
  prescrição. `detalhe`: tipo (punitiva, intercorrente, da pretensão executória) e data do
  reconhecimento.
- **p11** Decisão de julgamento de 1ª instância. `valor`: o resultado em maiúsculas
  (HOMOLOGADO, HOMOLOGADO MAJORADO, HOMOLOGADO MINORADO, ANULADO, CANCELADO, ARQUIVADO, PRESCRITO
  ou o que o dispositivo disser) ou `SEM JULGAMENTO`. `detalhe`: número SEI e data da decisão.
- **p12** Decisão de julgamento de 2ª instância (recurso). Mesmo formato da p11.
- **p13** Data da decisão. `valor`: data da decisão de 1ª instância. `detalhe`: data da de 2ª.
- **p14** Houve conversão de multa (em serviços de preservação, melhoria e recuperação do meio
  ambiente)? `valor`: sim/não. Sim só se foi deferida ou firmada; pedido sem deferimento é não,
  dito no `detalhe`.
- **p15** Há PRAD (Projeto de Recuperação de Área Degradada)? `valor`: sim/não. `detalhe`:
  exigido, apresentado, aprovado ou executado.
- **p16** Há prova de ciência do autuado sobre a lavratura do auto? `valor`: sim/não. `detalhe`:
  o meio (pessoal no ato, AR, edital, outro) e a data.
- **p17** Há relatório circunstanciado? `valor`: sim/não.
- **p18** O autuado foi intimado para apresentar alegações finais? `valor`: sim/não. `detalhe`:
  o meio e a data; se apresentou, diga.
- **p19** Quantos intervalos de mais de 3 anos (1.095 dias) há entre andamentos consecutivos?
  `valor`: a quantidade. `detalhe`: o maior intervalo, em dias, e entre quais datas.
- **p20** Data de lavratura do auto. `valor`: a data escrita no auto.
- **p21** Houve manifestação da Procuradoria Federal Especializada (PFE)? `valor`: sim/não.
  `detalhe`: o documento (parecer, cota, nota) e a data.
