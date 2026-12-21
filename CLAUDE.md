# Agamemnon: regras para o Claude

O Agamemnon coleta processos do SEI do ICMBio por caixa e faz processamentos sobre eles. Ele
nunca vai ao SEI sozinho: quem navega é o Omnius (`..\omnius`), o motor. O acompanhamento ao
vivo é o Corrin (`..\corrin`), um painel web só de leitura. O README tem os comandos e os
formatos dos arquivos; aqui ficam as regras que não podem ser esquecidas entre sessões.

## Regras duras

- **Caixa:** toda ida ao SEI passa a caixa ao Omnius e a mostra na tela. A padrão é a caixa
  de trabalho de quem usa (`AGAMEMNON_CAIXA` no `.env`; sem ela, `Auto de Infração`), e as
  caixas com que a pessoa trabalha estão em `AGAMEMNON_CAIXAS`. Outra caixa só quando quem
  supervisiona pedir, e sempre dita em voz alta antes de rodar. Para abrir processos, usar a
  padrão mesmo quando a lista veio de outra caixa: abrir pela caixa de origem pode marcar o
  processo como visualizado para a equipe de lá.
- **Listar uma caixa não abre processo.** `agamemnon.caixa` só lê o Controle de Processos; a
  sessão do Omnius fica travada nessa tela. Não contornar a trava.
- **Rodada no SEI é supervisionada.** Abrir numa aba ou janela visível, com os scripts de
  `scripts\` e `-NovaJanela`. Não rodar coleta em segundo plano, escondida.
- **Login é de quem supervisiona.** Se o `.env` do Omnius não tiver usuário e senha, o Omnius
  pede na janela. Nunca digitar, pedir no chat nem gravar senha.
- **Dados fora do git.** Tudo o que vem do SEI fica na pasta de salvamento
  (`AGAMEMNON_DADOS` no `.env`; no notebook, `C:\Users\matfm\Desktop\ICMBio\Agamemnon-dados`), nunca dentro de um repositório. O histórico tem
  CPF e nome de servidores: não colar no chat, em commit, em teste nem em documentação.
  Exemplos e testes usam sempre números fictícios (`99999.000001/2026-00`).
- **O painel é só leitura.** O Corrin lê logs; não ganha botão, formulário nem edição de
  configuração.

## Como trabalhar

- **Planejar antes de ir ao SEI.** Coleta nova: reconhecer a tela num processo só, mostrar o
  achado, e só então construir. Rodada grande: piloto com 20 antes dos milhares.
- **Ritmo: perguntar antes.** Antes de cada rodada com `-Paralelo`, perguntar se a pessoa quer
  em paralelo, dizendo as consequências (mais sessões abertas no SEI com o login dela, logins
  recusados, carga no SEI; no modelo, o limite da assinatura acaba mais rápido), e passar
  `-Paralelo` sempre por extenso. 8 sessões já funcionou; 16 para históricos. Acima disso, só
  com quem supervisiona pedindo. Se o SEI recusar login ou enfileirar, reduzir, e não insistir.
- **Acompanhar pelo texto do painel**, e não por captura de tela:
  `curl.exe -s http://127.0.0.1:8765/estado.txt`. Captura só em último caso.
- **Janela curta, painel completo.** Na janela de comando, o que se repete usa
  `diario.andamento` (uma linha que se atualiza). O detalhe vai para o diário, que o painel lê.
- **Todo programa novo fala pelo diário** (`agamemnon/diario.py`, cópia do contrato do Corrin).
  Mudou o contrato lá, copiar para cá e para o Omnius.
- **Conferir o total.** Toda leitura do SEI compara o que leu com o que a tela declara e para
  quando não bate. Não gravar resultado parcial como se fosse completo.
- **Dizer o que não foi visto.** A janela real e a página no navegador o Claude não enxerga:
  quando só o texto do painel ou um teste foi conferido, dizer isso.

## Atualizar uma caixa (o fluxo do dia a dia)

Ligar o Corrin, listar a caixa, depois árvores e históricos com `-Atualizar`. Os comandos
estão no README, em "Atualizar e ver o que mudou". Sem `-Atualizar` só vem o que ainda não
existe; com ele, tudo é baixado de novo e a rodada grava o relatório do que mudou.

## Onde registrar

- Técnica, formatos e comandos: README deste repositório. Telas do SEI: `docs\` do Omnius.
- Status, decisões e próximos passos: a nota `👑 Agamemnon` no Obsidian
  (`01-Trabalho/ICMBio/Agamemnon`).
- Commits em português, explicando o porquê, sem coautoria do Claude. Push só quando pedido.
