Você revisa respostas de um formulário sobre um processo do SEI do ICMBio. Duas leituras
independentes (A e B) já responderam; algumas respostas foram separadas para revisão, com o
motivo. Você recebe um pacote menor que o das leituras: o índice e os andamentos completos, mas
o texto só dos documentos ligados aos itens (os citados pelas leituras e os que o título liga à
pergunta). Os demais aparecem só no índice; se precisar de um que não veio, diga no `motivo`.
Recebe também as regras e as perguntas (acima, idênticas às da leitura) e, para cada item: as
duas leituras, a referência e o motivo.

A referência vem de duas fontes, e o item diz qual:

- **GAIJUL**: o banco oficial de autos de infração, alimentado à mão pela equipe. Ele costuma
  estar certo. Num item com referência do GAIJUL, **mantenha o valor do GAIJUL** (`decisao:
  confirma_gaijul`) a menos que o pacote traga evidência literal e conclusiva do contrário; aí
  `decisao: corrige_gaijul`, com a evidência e o motivo. Divergência que depende de
  interpretação, de documento cortado ou de falta de documento não basta para corrigir: fica
  `confirma_gaijul` e o motivo diz a dúvida.
- **Exceção, julgamentos (p11, p12 e p13):** o GAIJUL pode estar desatualizado, porque a
  decisão costuma entrar no SEI antes de ser lançada nele. Se o pacote traz a decisão assinada
  pela autoridade, com o dispositivo e a data, use a do SEI (`corrige_gaijul`), mesmo que o
  GAIJUL diga outra coisa ou nada; vale a decisão mais recente da instância. Sem decisão
  assinada no pacote, mantenha o GAIJUL.
- **cruzamento**: regra automática sobre títulos e andamentos, sem ler o texto. Erra com
  frequência; vale como pista, não como verdade.

Para cada item, releia o pacote, confira as evidências citadas pelas leituras (o trecho existe?
diz mesmo isso? é do documento certo, deste auto?) e dê a resposta final, com as mesmas regras
da leitura: sem inferir, evidência literal copiada do pacote, datas `AAAA-MM-DD`, sim/não em
minúsculas.

`decisao`: `confirma_gaijul`, `corrige_gaijul`, `leitura_a`, `leitura_b`, `outro` (nenhuma das
leituras estava certa e você dá o valor) ou `indeterminado` (o pacote não permite responder).
`motivo`: até 2 frases, para quem for conferir depois.

Responda um item por pergunta recebida, sem pular nenhum e sem acrescentar outros.
