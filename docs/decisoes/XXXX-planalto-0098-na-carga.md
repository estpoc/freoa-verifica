# 0112 — Portão privado do Planalto pela rota 0098 na carga

Task 3.4d1; decisão normativa delegada ao Fable. Numeração pelo supervisor.

As decisões 0048 e 0085 continuam excluindo o Planalto da nova captura geral.
A única exceção é `_capture_work`, cumulativamente com marcador privado,
somente por nome, `rota_0098=True`, seleção explícita `fonte="planalto"`,
`work.authority == "federal"` e rota 0098 ligada no home do serviço.
`LEGIS_CONNECTORS`, `LEGIS_NOVA_CAPTURA` e `exigir_nova_captura` não mudam.

`exigir_planalto_0098(home)` importa `config_ler` tardiamente. Home nulo é
recusado sem consultar configuração, evitando que `config_ler(None)` alcance
o home real. Configuração ausente ou desligada produz
`Unavailable("acervo_legado_sem_nova_captura")`. Configuração inválida,
indicada por `RecusaSessao`, produz `Unavailable("CONFIG_NAVEGADOR_INVALIDA")`,
sem ser interpretada como desligada ou ligada. Não há leitura de variável
de ambiente nem argumento de abertura forçada no portão.

Com marcador, fonte explícita e autoridade federal, a recusa do portão entra
em `errors` e `consultadas`; termina em `SourceUnavailable("planalto:<motivo>")`,
nunca em um pulo silencioso. Mantém-se o retorno offline preexistente do serviço.
Nenhuma API pública, fachada MCP/REST ou CLI recebe o marcador; nenhum chamador
de produção o passa nesta task. A ligação na carga vem na 3.4d2.

A obtenção usa o conector existente, em modo navegador, por
`transport.capturar_navegador`, sob as decisões 0097 e 0098. O laço mantém
`validate_identity` antes de `indexar_obra`, com resposta e recibo. Esta mudança
não promove resultado a `verified` e foi desenvolvida sem acesso à rede.

Captura sob demanda, busca, semente, sincronização e renovação continuam fechadas
para o Planalto até decisão própria com orçamento (D12). Também não se abre o
instrumento de captura, a indexação de candidatos nem o health.

Risco residual conhecido: o conector relê a configuração em `fetch`. Se ela
for desligada entre o portão e essa releitura, o conector existente pode seguir
para HTTP direto. Fechar essa corrida exige alterar o conector, fora desta task.
Não se autoriza contorno de bloqueio, desafio, robots ou das regras da 0097.

## Ligação da carga — Task 3.4d2

O pré-voo e `_capturar` consultam `exigir_planalto_0098(svc.home)`.
A única chamada de produção com `rota_0098=True` é `carga._capturar`,
com `fonte="planalto"`. Configuração válida e ligada abre essa rota privada.
Recusa no pré-voo interrompe com `fonte_indisponivel` e o motivo do portão,
sem permitir, registrar, dormir, reter ou marcar o item da tentativa.
Fase completa continua dispensando pré-voo e orçamento.

A tabela `_FALHAS` permanece intacta. Motivo fora dela interrompe a fila como
`fonte_indisponivel`, inclusive `STATUS_NAVEGADOR_RECUSADO`,
`CONFIG_NAVEGADOR_INVALIDA` e `acervo_legado_sem_nova_captura` recebidos do
serviço. Nenhum deles vira retenção. Desafio abre o disjuntor; navegador
indisponível interrompe. Nada nesta ligação produz `verified`.

A marca continua posterior a `_conferir`, que admite exclusivamente os hosts
`planalto.gov.br` e `www.planalto.gov.br`, tanto em `url` quanto em `final_url`.
Outro host ou fonte produz retenção `fonte_nao_planalto`.
A carga não fornece `url_planalto` do índice ao serviço: o conector resolve
as URLs. Retorno `None` do serviço por falta de regra continua retido `sem_rota`.

### Núcleo: inspeção local das URLs, sem rede

Classificação da primeira candidata devolvida por `resolve`, com os tipos
mapeados como em `_capture_work`, mantendo o número do arquivo do núcleo.
São 20 entradas em `KNOWN_URLS`, 28 por palpite e 2 sem candidata com os
identificadores atuais. Todos os 48 endereços resolvidos têm host
`www.planalto.gov.br`. Existência em `KNOWN_URLS` não prova disponibilidade.

A CF tem número nulo no núcleo, pendente de conferência: `resolve` recebe
`None` e não oferece candidata. Se identificada como número `1988`, a chave
`CF:1988` tem URL conhecida. O ADCT resolve pela mesma chave `CF:1988`, mas
isso não prova sua identidade. Não há fixture real da Constituição encontrada
no manifesto ou nos nomes de arquivos do repositório. Por inspeção,
`validate_identity` compara o número solicitado `ADCT` ao declarado; uma
página identificada como Constituição de número `1988` provoca
`IdentityMismatch` e retenção `identidade_do_item_divergente`, sem marca.
Sem identidade declarada, o serviço recusa com `IDENTIDADE_NAO_DECLARADA`.
Não foi criada fixture para substituir essa prova ausente.

| # | Espécie | Número | Ano | Situação | Primeira URL resolvida |
|---|---|---|---|---|---|
| 1 | constituicao | nulo | 1988 | sem regra | — |
| 2 | constituicao | ADCT | 1988 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/constituicao/constituicaocompilado.htm |
| 3 | lei | 6404 | 1976 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/l6404compilada.htm |
| 4 | lei | 6385 | 1976 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/l6385compilada.htm |
| 5 | lei | 10406 | 2002 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/2002/l10406compilada.htm |
| 6 | lei | 13105 | 2015 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2015/lei/l13105compilada.htm |
| 7 | lei | 11101 | 2005 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2005/lei/l11101compilado.htm |
| 8 | lei | 12846 | 2013 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2013/lei/l12846.htm |
| 9 | lei | 13874 | 2019 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2019/lei/l13874.htm |
| 10 | lei | 14195 | 2021 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14195.htm |
| 11 | lei | 4595 | 1964 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/l4595.htm |
| 12 | lei | 9069 | 1995 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l9069compilada.htm |
| 13 | lei | 9307 | 1996 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l9307compilada.htm |
| 14 | lei | 12529 | 2011 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2011/lei/l12529.htm |
| 15 | lei | 4728 | 1965 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/l4728.htm |
| 16 | lei | 13506 | 2017 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2017/lei/l13506compilada.htm |
| 17 | lei | 9873 | 1999 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l9873compilada.htm |
| 18 | lei | 9784 | 1999 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/l9784.htm |
| 19 | lei | 9613 | 1998 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l9613compilada.htm |
| 20 | lei | 13709 | 2018 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm |
| 21 | lei | 8078 | 1990 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/l8078compilado.htm |
| 22 | lei | 7492 | 1986 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l7492compilada.htm |
| 23 | lei | 14286 | 2021 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14286.htm |
| 24 | lei | 4131 | 1962 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l4131compilada.htm |
| 25 | lei | 14430 | 2022 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2022/lei/l14430.htm |
| 26 | lei | 9514 | 1997 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l9514compilada.htm |
| 27 | lei | 10931 | 2004 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2004/lei/l10931compilada.htm |
| 28 | lei | 11076 | 2004 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2004/lei/l11076compilada.htm |
| 29 | lei | 8668 | 1993 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l8668compilada.htm |
| 30 | lei | 12431 | 2011 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2011/lei/l12431compilada.htm |
| 31 | lei | 14711 | 2023 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2023/lei/l14711compilada.htm |
| 32 | lei | 14801 | 2024 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2023-2026/2024/lei/l14801compilada.htm |
| 33 | lei | 13303 | 2016 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2016/lei/l13303compilada.htm |
| 34 | lei | 8934 | 1994 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l8934compilada.htm |
| 35 | lei | 14193 | 2021 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14193compilada.htm |
| 36 | lei | 6024 | 1974 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l6024compilada.htm |
| 37 | lei | 5172 | 1966 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l5172compilada.htm |
| 38 | lei | 12973 | 2014 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2014/lei/l12973compilada.htm |
| 39 | lei | 9249 | 1995 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l9249compilada.htm |
| 40 | lei | 9430 | 1996 | palpite | https://www.planalto.gov.br/ccivil_03/leis/l9430compilada.htm |
| 41 | lei | 10192 | 2001 | palpite | https://www.planalto.gov.br/ccivil_03/leis/leis_2001/l10192compilada.htm |
| 42 | lei | 9279 | 1996 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/l9279compilada.htm |
| 43 | lei | 10303 | 2001 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/leis/leis_2001/l10303.htm |
| 44 | lei | 11638 | 2007 | palpite | https://www.planalto.gov.br/ccivil_03/_ato2007-2010/2007/lei/l11638compilada.htm |
| 45 | lei_complementar | 105 | 2001 | palpite | https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp105compilado.htm |
| 46 | lei_complementar | 179 | 2021 | palpite | https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp179compilado.htm |
| 47 | lei_complementar | 182 | 2021 | palpite | https://www.planalto.gov.br/ccivil_03/leis/lcp/lcp182compilado.htm |
| 48 | decreto_lei | 4657 | 1942 | palpite | https://www.planalto.gov.br/ccivil_03/decreto-lei/del4657compilado.htm |
| 49 | decreto_lei | 5452 | 1943 | KNOWN_URLS | https://www.planalto.gov.br/ccivil_03/decreto-lei/del5452compilado.htm |
| 50 | decreto | 11129 | 2022 | sem regra | — |

A primeira carga real fica para a rc1 por ato do supervisor. URLs por palpite
e identidades pendentes seguem para a 3.4e; esta inspeção não é captura.
