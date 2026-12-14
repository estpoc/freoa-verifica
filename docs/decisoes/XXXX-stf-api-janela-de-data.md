# XXXX — STF: coleta pela API de jurisprudência, por janela de data (Task J3.1)

Numeração reservada ao supervisor. Roteiro de captura e de operação em [`docs/operacao/stf-api-janela.md`](../operacao/stf-api-janela.md).

**Problema.** O conector do STF declarava a busca textual "sob WAF" e só obtinha súmulas, repercussão geral e a aba de decisões por
processo. Segundo a leitura do contribuinte, `POST jurisprudencia.stf.jus.br/api/search/search` responde JSON com o inteiro teor no próprio corpo, e o
desafio (AWS WAF) estaria só em `redir.stf.jus.br`, onde ficaria o PDF. Nada disso está provado no repositório: a qualificação da rota
(decisão 0107) e a sonda do projeto ainda não existem, e por isso a coleta nasce DESLIGADA (item 2).

**Decisão.**
1. **Só janela de data.** `StfConnector.coletar_janela(inicio, fim)` (e a função `coletar_janela` do módulo) devolve, base a base
   (`acordaos`, `decisoes`, `sumulas`), os documentos cujo `julgamento_data` (ou `publicacao_data`) cai na janela. Nenhuma função do
   cliente da API nova aceita termo de pesquisa e o corpo da consulta nunca leva cláusula de texto. A garantia vale para a API nova:
   `search` segue recusando texto livre (`stf_busca_textual_sob_waf`), mas uma busca por texto que contenha uma referência a processo
   continua indo ao portal, pelo caminho que já existia (`resolve`), fora desta decisão.  Uma porta única (`conferir_corpo`) recusa, antes do envio, qualquer corpo fora da lista fechada de chaves.
2. **Rota desligada, com teto diário, intervalo e bloqueio persistentes.** A rota ainda não foi qualificada (a decisão 0107, futura, é a que a liga; o conector também não
   consulta `robots.txt` desta API, e o robots de `jurisprudencia.stf.jus.br` hoje serve o HTML da aplicação: ligar a rota exige antes decisão sobre robots e um portão
   conectado em `stf_portao.PORTAO_ROBOTS`, hoje `None` (conectado, é consultado em `PortaoApi.pedido`, sob a trava, depois de reler bloqueio e teto e antes do débito, para a coleta e a captura por consulta; permite SÓ devolvendo `True` (identidade), veta levantando `Unavailable`, e qualquer outro retorno, inclusive `None` de uma função sem `return`, também veta antes da rede e do débito, sem bloquear o host; a decisão 0107 precisa de teste do portão real); ligada sem ele, a rota recusa antes da rede (`stf_api_robots_sem_portao`) e um teste estrutural reprova `ROTA_QUALIFICADA` verdadeira sem o portão): `stf_portao.ROTA_QUALIFICADA` é `False` e só muda com a decisão de qualificação gravada, no mesmo commit; não há variável
   de ambiente nem argumento que a ligue (os testes a ligam por `monkeypatch`). A coleta e a captura por consulta passam pelo mesmo portão
   (`stf.ritmo_api`). `StfConnector.fetch` e a captura por URL RECUSAM o host da API diretamente (`stf_api_fora_do_fetch`; `ValueError` na captura), sem
   portão, débito nem espera; os demais pedidos do conector e da captura por URL não admitem o host da API como destino de redirecionamento. Desligada
   ou com o host bloqueado, nenhuma chamada chega ao transporte (`stf_api_coleta_desligada`, `stf_api_host_bloqueado`). A sonda anterior `stf_acordaos`
   (`/pages/search`, mesmo host) não é do PR e não foi alterada. A trava de arquivo do estado
   (`<home>/stf/api.json`, gravação atômica) fica tomada durante o PEDIDO INTEIRO (`PortaoApi.pedido`): sob ela o portão relê o estado, recusa se
   bloqueado, aplica o teto de 10.000 pedidos por dia UTC (`stf_api_teto_diario`), espera o intervalo de 5 s contado do FIM do último pedido
   (também entre processos), debita no dia em que o envio COMEÇA (gravado sob a trava, imediatamente antes de entregar ao transporte), deixa o pedido sair e, ao terminar, grava o fim do pedido e, se houve desafio, o bloqueio.
   Dois processos nunca enviam juntos, e o bloqueio gravado por um vale para o próximo, que o relê sob a trava. **Pedido pendente:** junto do débito, antes do envio, grava-se um bloqueio de categoria `pendente`; ele só sai quando o resultado do pedido (o fim
   e, se houve desafio ou resposta ilegível, o bloqueio real, que o substitui) está gravado. Processo que morre, ou gravação que falha, deixa a marca: o
   próximo pedido recusa sem rede (`stf_api_host_bloqueado`) até o operador reabrir (`PortaoApi().liberar_bloqueio()`, que tira só o bloqueio e não toca no contador).
   **Único risco residual declarado:** se a meia-noite UTC passar dentro do transporte (espera interna, DNS), o envio fica debitado no dia em que começou
   e o dia seguinte pode ter até 1 pedido a mais que o teto. Se a gravação do fim falhar, o pedido bem-sucedido recusa com `stf_api_estado_indisponivel`. Relógio que volta (dia gravado posterior ao de hoje, ou
   último envio no futuro além do intervalo) e `dia` inválido são `stf_api_estado_invalido`: nunca reabrem o teto. Estado ilegível, fora do
   esquema ou que não se grava recusa (`stf_api_estado_invalido`, `stf_api_estado_indisponivel`). **Limite declarado:** o estado é por `FV_HOME`;
   processos com homes distintos têm cotas e intervalos independentes. Desbloquear o host é `PortaoApi().liberar_bloqueio()` (zera só a chave
   `bloqueio`; contador do dia e último envio ficam), depois de nova decisão.
3. **Transporte comum.** O POST sai por `httputil.connector_fetch` / `transport.fetch`: host e prefixo `/api/` da lista do conector, IP
   fixado, guarda de execução, recibo, User-Agent identificado do projeto (`UA_POR_CONECTOR["stf"]`). Sem disfarce de navegador. 5 s entre
   pedidos ao host, contados do fim de um pedido ao início do seguinte, uma página por vez, SEM repetição automática no host da
   API (`repeticao=0`: um débito, um envio). O intervalo vale
   também entre coletas concorrentes do mesmo processo (uma trava cobre espera, pedido e marca do fim) e vale também para a captura do plano `stf`, que usa a mesma trava e o mesmo ritmo. O pedido pede ao transporte
   zero redirecionamentos (`max_redirects=0`): um 3xx não é seguido, nem para outro caminho `/api/` do mesmo host nem para o portal
   (`/processos` é vedado ali); só `application/json` é aceito.
4. **Paginação.** `sort: id`, `search_after`, 250 por página, `track_total_hits` só na primeira. A base só termina em página vazia (página
   curta pode ser resposta parcial). Ids estritamente crescentes; cursor que não avança, filtro de data ignorado pela API e total `eq` que
   não fecha com os documentos vistos param a coleta (`resposta_inesperada`); a primeira página tem de trazer o total exato. Cada página tem de trazer exatamente o que o total da primeira
   ainda deixa por vir (no máximo `size`; a captura do plano `stf` aplica a MESMA conferência à primeira página, para o mesmo pedido, e não grava o que a
   coleta recusaria; com `size` menor valida só os hits que pediu): página com total menor que os hits, com mais hits que o `size`, curta ou vazia com o que
   falta é recusada ANTES de entregar qualquer documento dela. Teto de 400 páginas por base e janela, recusado antes de entregar
   qualquer documento quando o total já o excede; o teto vale também para a captura (a conferência da primeira página é a mesma função: total exato
   acima do teto, `stf_api_limite_de_paginas`, não grava). Página seguinte que traga `total` tem de trazê-lo como objeto `eq` e igual ao da
   primeira: qualquer outra coisa (`gte`, texto, valor diferente) é recusada nela (`stf_api_total_mudou` ou `stf_api_envelope`); `total` ausente
   continua permitido. `bases` com nome repetido é recusado na validação.
5. **Identidade.** `_id`, `_source.id` e `sort` iguais em todo hit; esquema fechado do `_source` (campo fora do tipo é erro, não texto); a
   base do hit é a pedida; súmula só vale se título, `sumula_numero` (até 9 dígitos) e `is_vinculante` concordam, e a vinculante sai com
   `kind="sumula_vinculante"`, como no conector do portal; `processo_numero` e a sigla da classe têm de concordar com o título e o
   código completo (divergência recusa). Título e código completo passam, os dois, por `fullmatch` numa gramática fechada: `SIGLA`, um
   espaço, o número (dígitos ASCII sem zero à esquerda) e, opcionalmente, sufixos de incidente, cada palavra
   separada por um espaço, só com letras do português (com acento), dígitos e hífen (`MC-Ref`, `RG`, `AgR-sétimo`); qualquer outra forma (`ADO 9000077-78`, `ADO 9000077.`, `ADO 7 7`, `ADO 9000077ª`, dígito de outro sistema) é
   `stf_api_processo_nao_conferido` e nada é arrumado. Título e código completo entram CRUS (`str`, sem aparar nem normalizar: espaço nas pontas, `\n`, NBSP e lista recusam) e, nas fixtures, são IGUAIS byte a byte;
   por isso os dois têm de ser iguais, sufixos inclusive (`stf_api_processo_divergente`: título e código divergentes recusam; o texto do ato não é conferido, ver "O que esta coleta não confere"). `processo_numero` não é aparado e só aceita dígitos ASCII sem zero à esquerda (`stf_api_processo_nao_canonico`). Sigla
   sai em maiúsculas. Dois documentos da janela, DENTRO DE UMA MESMA BASE (o dicionário de resumos reinicia na troca de base), com o mesmo `official_id` e `_source` diferente em QUALQUER campo
   (sha256 do `_source` SEM a chave `id`, que numa súmula pode diferir) são recusados (`stf_api_identificador_repetido`, com o `official_id` no diagnóstico; vale para identificadores da API DISTINTOS E CRESCENTES que apontam para o mesmo `official_id` com conteúdo diferente; o MESMO identificador da API duas vezes na MESMA página é `stf_api_id_repetido` (envelope), e em página seguinte cai antes em `stf_api_sem_progresso`, sem dizer qual documento); por identificador só se
   retém o sha256 do `_source` em forma canônica (chaves ordenadas), nunca o conteúdo. Chave no `_source` fora da lista pedida para a base
   recusa o hit (`stf_api_hit`), na coleta e na captura: nada que não foi pedido entra em fixture. Texto com substituto UTF-16 isolado em qualquer campo do hit recusa o hit (`stf_api_hit`). Campo de texto só com espaço ou caractere de largura zero (U+200B, U+200C, U+200D, U+2060, U+FEFF) é AUSENTE: na súmula e no acórdão sem ementa nem íntegra com conteúdo o hit é recusado (`stf_api_hit`); ementa sem conteúdo não conta como ementa; íntegra ou texto de decisão sem conteúdo não promovem `documento="inteiro_teor"` nem `inteiro_teor_na_api`. `inteiro_teor_na_api` quer dizer apenas que a API entregou texto no campo de inteiro teor (ver "O que esta coleta não confere"). `is_decisao_presidencia` ausente na fonte omite
   `presidencia` (nunca vira `false`); `is_repercussao_geral` segue o mesmo critério e é o único outro booleano opcional do esquema.
   Uma página é lida inteira antes de entregar qualquer documento dela.
   **Datas.** O campo de data vale só inteiro como `AAAA-MM-DD` (texto com prefixo de data não vale) e `desde`/`ate` só nessa forma
   estrita. A data publicada é a do ÍNDICE (`julgamento_data`): quando o cabeçalho do inteiro teor traz outra data (a fixture sintética de
   repercussão geral reproduz o caso: o índice e o cabeçalho divergem em um dia), o código não reconcilia as duas, publica a do índice e o texto vai na
   íntegra.
   **Repercussão geral.** `metadata["stf"]["is_repercussao_geral"]` é o valor BRUTO do campo `is_repercussao_geral` da fonte, ausente
   quando a fonte não o traz. NÃO é a leitura do resultado: o campo indica que houve julgamento de repercussão geral, não que ela foi reconhecida.
6. **Desafio e resposta ilegível (regra única).** O host da API para, por estado persistente (decisão 0097), quando acontece UMA destas coisas: (a) chega o
   cabeçalho `x-amzn-waf-action` em QUALQUER resposta (qualquer status, corpo vazio ou ilegível), conferido pelo transporte antes de ler o corpo
   (parâmetro `waf_estrito`, desligado por padrão: só as entradas do host da API o passam); (b) 401, 403 ou 429; (c) 2xx que não seja 200 com envelope
   válido (202 com ou sem prova da AWS, 204, 206): só 200 com envelope válido é sucesso; (d) resposta ilegível: tipo, charset ou compressão recusados,
   corpo truncado ou que não decodifica, JSON inválido ou envelope fora do esquema; (e) erro com marcador de desafio; (f) pedido pendente sem resultado
   gravado (abaixo). A leitura é feita no ponto único de interpretação (`stf.ler_envelope_da_resposta`) e no tratamento da falha do pedido. Um envelope
   válido NUNCA bloqueia por palavras do conteúdo: a ementa pode citar "captcha", o nome do cabeçalho ou qualquer outro marcador, e a detecção por
   marcador de corpo está desligada nesta API. PROVA POSITIVA DE RESPOSTA (falha fechada): o host só fica livre quando, NESTE pedido, a função de transporte de baixo nível devolveu uma resposta HTTP (ou levantou a falha de status de uma), avisada pelo parâmetro `ao_responder=` de `connector_fetch` (o status é informado ao devolver a resposta, antes da verificação de desafio, e ao capturar a falha de status do próprio transporte, antes de virar `unavailable`; resposta ou falha reaproveitada da guarda não avisa e, portanto, continua bloqueando o host como `sem_resposta`; sem o parâmetro, o comportamento é o de sempre). Com o registro valem as regras pelo STATUS, nunca pelo texto da exceção: 200 com envelope válido é sucesso; 401, 403, 429, 2xx diferente de 200, resposta ilegível e marcador de desafio bloqueiam (bloqueio real); os demais 4xx e o 5xx comum encerram SÓ a janela. Sem o registro, qualquer desfecho BLOQUEIA o host com categoria `sem_resposta` (significa que o transporte não devolveu resposta aceita nesta chamada (queda, prazo, ou resposta recusada pelo próprio transporte: tipo, charset ou corpo cortado; ou resposta registrada, mas o tratamento interno falhou com exceção que não é `Unavailable`, por exemplo erro no leitor do envelope); conferir a rede E a resposta da fonte antes de reabrir), gravada antes de propagar: falha de rede, DNS ou prazo (antes não bloqueava), fila vazia da thread do transporte, erro interno (qualquer `Exception`), recusa de política antes do envio, `Unavailable` de qualquer texto (um `http_503` levantado sem resposta não prova nada), falha copiada do cache da guarda (inclusive a recusa do identificador copiada: sem resposta registrada nesta chamada a categoria gravada é SEMPRE `sem_resposta`, nunca a da fonte) e o 3xx comum (grava `sem_resposta`; o 302 com `x-amzn-waf-action` é desafio provado e grava `ambiental_desafio`; o destino do redirecionamento não é consultado em nenhum dos casos). Um pedido sem resposta registrada NUNCA termina normalmente: mesmo que o chamador receba um sucesso (devolvido do cache da guarda), o portão grava `sem_resposta` e levanta `stf_api_sem_resposta`, de modo que a captura não grava corpo nem recibo de sucesso de um envio que não houve. O 3xx comum (com `max_redirects=0` o transporte levanta `BlockedHost` sem devolver resposta) PASSA A BLOQUEAR (`sem_resposta`; o 3xx com o cabeçalho da AWS é desafio provado, `ambiental_desafio`): antes encerrava só a janela; numa API JSON um redirecionamento é anômalo e muitas vezes desafio. O transporte não distingue falha de rede de erro interno, e classificar a exceção depois do fato é forjável e perde a origem na cópia da guarda: por isso a prova é positiva. Reentrada na mesma thread (ex.: um portão de robots que chame `ritmo_api`) é recusada de imediato (`stf_api_reentrada`), sem esperar a trava; o estado do pedido é por thread. `fork` com pedido em andamento não é suportado; cada processo coletor deve ser iniciado novo (como nos testes entre processos). Falha ao gravar o bloqueio, inclusive a feita pelo leitor do envelope, não mascara o motivo original (403, envelope fora do esquema, rede etc.): a falha fica em nota da exceção que sobe. Se o portão do pedido recebe `Unavailable`, preserva o motivo. Se recebe outra `Exception` durante o pedido já debitado, levanta `Unavailable("stf_api_excecao_inesperada")` com a original encadeada. A falha de gravação fica em nota. A marca `pendente`, já gravada, mantém o host parado. Depois da gravação da marca `pendente`, `KeyboardInterrupt` e `SystemExit` na thread chamadora: a marca `pendente` fica e mantém o host parado. O host bloqueado por `sem_resposta` ou `pendente` responde `stf_api_host_bloqueado` SEM categoria pública de desafio (a gravada vai na evidência). O bloqueio vale entre janelas, chamadas e Exceção inesperada (leitor do envelope ou qualquer ponto depois do débito) bloqueia o host (`sem_resposta`) e sobe como `unavailable` de motivo `stf_api_excecao_inesperada`, com o tipo da exceção nos detalhes (nunca o texto livre) e a original encadeada; exceção inesperada do portão de robots bloqueia o host sem débito e sobe como `stf_api_robots_excecao` (o veto por `Unavailable` do próprio portão segue sem bloquear).
   processos até alguém zerar SÓ a chave `bloqueio` (`PortaoApi().liberar_bloqueio()`, que preserva o contador do dia e o último envio), depois de
   nova decisão. Corpo que não é o envelope (HTML da SPA, `{"detail": ...}`, vazio, `timed_out` que não seja `false`) é `resposta_inesperada`, nunca zero
   resultados. ASSINATURA FECHADA: o JSON é lido sem chave
   duplicada, e só valem os conjuntos de chaves e os tipos do esquema fechado: `search_id` e `took` inteiros
   não negativos, `timed_out` exatamente `false`, `max_score` `null` em `hits`, e em cada hit `_index` (texto) e `_score` (`null`) OBRIGATÓRIOS,
   `_ignored` (lista de textos) e `total` podem faltar (`total`: página que não pediu a contagem) e, se `total` vier, é o objeto
   `{value, relation}`. `_shards` só vale na forma fechada do esquema (`total` > 0, `successful == total`, `skipped == 0`, `failed == 0`,
   nenhuma outra chave). `NaN` e `Infinity` são recusados pelo tipo de cada campo (inteiro, `null`, texto), não na leitura. JSON profundo demais é recusado como envelope, nunca como exceção bruta. A coleta também exige `application/json`. A coleta para; não há nova
   tentativa.
7. **Situação da súmula.** `situacao_sumula` vira `{"valor", "texto_oficial"}` por igualdade com lista fechada que hoje tem só
   `cancelada`, o único valor de perda de vigor tratado; "Aprovada" e qualquer outro texto (inclusive "Superada" e
   "Revista") ficam `desconhecida`, com o texto oficial preservado: nunca vigente por silêncio e nunca traduzido por palpite.
8. **Captura.** `captura.py` ganha o plano `stf` (uma página por janela, `desde` e `ate` obrigatórios, sem termo) e repassa
   `ignore_challenge_kinds`, `reclassificar` e `max_redirects=0` ao transporte. O plano só grava como captura o que tem tipo
   `application/json` e o envelope que o conector aceita; HTML, desafio ou JSON de outra forma viram indisponibilidade com motivo.
   A captura copia a consulta (cópia profunda) ao planejar e só usa a cópia para o pedido, o recibo e a validação, e pede ao transporte o mesmo limite de bytes da coleta.
   Passa pelo mesmo portão da coleta (item 2): desligada por padrão, no teto diário e sob o bloqueio do host. O roteiro `scripts/capturar_stf_janela.py` é o que o projeto
   roda, depois da decisão, para fazer as capturas oficiais (chaves `stf_api_captura_*`).
9. **Fixtures sintéticas.** As seis páginas de `tests/fixtures/stf/stf_api_janela_*.json` são INVENTADAS: identificadores, números de processo, rótulos
   neutros no lugar de relator, textos e datas fictícios, no formato de envelope que o conector lê. No manifesto são `sintetica`, sem recibo e sem
   entrada de captura; nenhum byte nem sha256 vem de captura. Dado de colaborador não entra como captura: as capturas oficiais são do projeto.

**Risco residual (travessia sem ponto de congelamento).** A API não oferece PIT: a paginação por `search_after` lê o índice vivo, que
pode mudar entre uma página e outra. Se o índice muda entre as páginas (exemplo: índice `{B, D}` na primeira página e
`{A, C}` na seguinte, com `B` já entregue), cada página pode fechar com a conta de uma leitura própria e a coleta entregar `{B, C}` sem
perceber que `A` e `D` mudaram. As conferências (total exato da primeira página, total exato declarado numa página seguinte, página
com o que falta, ids crescentes, cursor, filtro de data) pegam as derivas que mudam a conta e que a resposta deixa ver (a página
seguinte só declara total se a API o fizer; a coleta lê, de cada janela, uma página por vez); não pegam uma troca que a mantém. Por isso uma coleta não prova, sozinha, que o
índice não mudou durante a travessia: a renovação (janela desde a última coleta, com sobreposição, etapa futura) REDUZ esse
risco, sem fechá-lo (documento que entre tarde no índice com data anterior ao início da sobreposição seguiria omitido). Nenhuma fixture prova travessia estável da fonte; a paginação e o filtro de publicação são provados contra servidor falso.

**O que esta coleta não confere.**
- Que o texto do campo de inteiro teor (ou de decisão) esteja COMPLETO: a coleta publica o que a API entrega e só confere que há texto. Nenhuma conferência de completude foi implementada: uma regra assim não estaria provada por fixture real.
- Que o texto PERTENCE ao processo dos metadados: uma associação errada no índice do tribunal (texto de um processo no registro de outro) passaria. Nenhuma conferência de cabeçalho de processo no texto foi implementada.
- Que o índice não mudou durante a travessia (ver "Risco residual (travessia sem ponto de congelamento)").
- Documento recusado por forma não prevista (processo fora da gramática, chave nova, tipo diferente) interrompe a janela com o motivo registrado: abstenção ruidosa, por desenho. Conteúdo jurídico que cite o marcador da AWS (`AwsWafIntegration`, `x-amzn-waf-action`) dentro de um envelope válido NÃO interrompe a janela: o host só para pelo cabeçalho de borda ou por resposta que não seja envelope legível.

**Regra de relatoria da decisão monocrática (`rapporteur`).** Indicador de Presidência verdadeiro: quem decidiu (`relator_decisao_nome`) ou o presidente, senão ausente. Falso: quem decidiu, senão o relator do processo (é o caso da fixture da decisão). Indicador ausente: só quem decidiu, senão ausente. `metadata.stf.relator_processo` sempre acompanha.

**Famílias ignoradas e respostas de erro.** A lista de famílias ignoradas vale para o corpo das respostas 200 da API. Em resposta de ERRO (4xx/5xx) o transporte examina a amostra antes de aplicar a lista e pode classificá-la como desafio (ex.: `captcha`); erro com marcador de desafio bloqueia o host, e os demais 4xx e o 5xx comum só encerram a janela.

**Mudança no transporte.** Parâmetro explícito `waf_estrito` em `transport.fetch` e `httputil.connector_fetch` (padrão `False`; só a coleta e a captura por consulta do host da API do STF o passam, e ele entra na política do cache). Ligado, o cabeçalho `x-amzn-waf-action` de QUALQUER resposta é desafio (`aws_waf`), conferido antes de ler o corpo. Desligado, nada muda para os outros conectores; `Response` não ganha campo.

**Fora desta decisão** (próximas etapas): a qualificação da rota (decisão 0107, que liga a rota), o disjuntor da D12 da 1.4.0 (plano 1.5.0) (403, 429, desafio ou erro acima de 5% em 100 requisições), obtenção de documento por número ("documento cujo número não é o pedido → ambiguous", passo da J3.1), gravação em acervo, carga em massa e checkpoint, renovação (janela desde a última coleta mais
sobreposição), varredura de ids, banco próprio, portão de robots, recorte de Turmas e `Situacao` do portal. `PortaoRobots`, `AcervoJuris` e
`Situacao` da J3.1 ainda não existem na `main`.

**Testes.** `tests/test_stf_janela.py`, com servidor falso sobre fixtures sintéticas; a página vazia e as variações (acórdão sem texto, decisão da presidência) são montadas no teste. Cobrem o portão (desligada sem nenhuma chamada ao transporte, teto de 10.000 pedidos com relógio simulado, soma entre instâncias, virada do dia) e o bloqueio (cabeçalho da AWS, 202, resposta que não é envelope legível; envelope válido nunca bloqueia), com servidor local e o transporte comum.
