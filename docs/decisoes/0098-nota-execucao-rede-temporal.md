# 0098 — Nota de execução: resolução de nomes e prova temporal (rodadas 8, 10 e 11)

## Rodada 11 — correção do parecer5 (30/11–01/12/2026)

Instrução expressa do supervisor, no papel Desenvolvedor, sobre o HEAD
`a2663deeb2f895c60a1b92c189e6a7c8e78ed7a3`. Substitui qualquer exceção de
admissão sem prova de pausa/contenção nas rodadas abaixo. O escopo permanece
no adaptador ativo; o observador passivo continua idêntico a `origin/main`
e o encerramento da rodada 9 permanece intacto.

Toda anexação, inclusive componente inventariado e página inicial, exige
`waitingForDebugger:true` literal. Campo falso ou ausente registra recusa
permanente `ALVO_SEM_PAUSA` e levanta a recusa antes de configurar o alvo.
Inventário, Fetch, Network ou retomada posteriores não convalidam o intervalo
anterior. Não há exceção para componentes que eventualmente se comportem
assim por natureza no Brave.

Todo alvo criado abre pendência por targetId, qualquer que seja seu tipo,
URL ou campo `attached`. Isso inclui filhos `chrome-extension://` da mesma
identidade admitida e a página inicial. O histórico sobrevive à navegação,
desanexação e destruição. `resultado()` examina também todos os IDs de
`targetCreated`, sem depender da existência de sessionId. Sem prova de
anexação pausada e Fetch confirmado, vivo ou destruído, o resultado recusa
com `ALVO_NAVEGADOR_SEM_CONTENCAO`.

O componente só fecha sua pendência com Fetch confirmado enquanto a sessão
está viva, e continua exigindo Network confirmado antes da retomada. Fetch
confirmado após o encerramento não apaga a pendência. Na página inicial,
Fetch de todos os pedidos é confirmado antes de iniciar a sequência herdada
que habilita Network/Page e retoma o alvo; as configurações específicas de
robots e documento continuam posteriores. Nos secundários comuns, Fetch
confirmado e fechamento confirmado continuam necessários, sem retomada.

`tests/test_navegador_0098_r11.py` gera eventos sintéticos para as duas
contraprovas do parecer5, componentes e não componentes sem pausa, filho
vivo/destruído, configuração pendente e confirmação tardia após destruição.
Controles positivos admitem componente criado e anexado pausado com Fetch
confirmado, e a página inicial contida antes de retomar. O simulador antigo
do ciclo completo declara agora a pausa e exige o Fetch inicial adicional;
os testes da rodada 9 permanecem inalterados.

Comandos, logs, prova causal e resultados finais:
`C:\dev\tmp\codex-0098\relatorio11.md`.
`C:\dev\tmp\codex-0098\repetir11.cmd` prepara seis execuções reais sequenciais,
com diagnóstico e logs `r11rep1..6.log`. **Brave real r11: NOT RUN** nesta
entrega. A hipótese de componente anexar sem pausa por natureza e provocar
recusa sistemática permanece fato a ensaiar, sem afrouxar a regra. Replays
não provam emissão, contenção de DoH/WebRTC/PAC nem isolamento integral do
motor. A correção é entregue para nova auditoria e não aprova o marco.

Validação da rodada 11: 482 testes focados aprovados, incluindo as 51
regressões novas; recorte offline completo com 2426 aprovados, 15 skips e
57 desmarcações; repositório/garantias com 7 aprovados; Ruff direto e pela
catraca, comparação de escopo e `git diff --check`, exit 0. As seis
contraprovas exatas retornam 200 no HEAD anterior e recusam na correção,
em replay sintético. O arquivo final das regressões contra o adaptador
anterior carregado em memória tem 43 falhas e 8 controles aprovados.

## Rodada 10 — correção do parecer4 (30/11/2026)

Instrução expressa do supervisor, no papel Desenvolvedor, sobre o HEAD
`9a2d98afd991c62e8dc56dc12d39cc3ec2b895ad`. Este trecho substitui as
exceções de componentes e os critérios temporais da rodada 8 abaixo.
O escopo é exclusivamente o adaptador ativo; `assistida/cdp.py` permanece
idêntico a `origin/main`. O encerramento da rodada 9 permanece intacto:
Browser.close, alternativa de término forçado, prazo de 45 s e prova conjunta
de principal terminado e Job vazio, antes da entrega.

O inventário continua necessário para admitir um componente. Depois dele,
o componente permanece pausado até confirmar `Fetch.enable`, com
`urlPattern="*"` e estágio `Request`, e `Network.enable`; somente então
recebe `Runtime.runIfWaitingForDebugger`. Não se emite `Target.closeTarget`
para componentes. Falha da configuração registra recusa permanente com
`CONTROLE_COMPONENTE_INDISPONIVEL`, sem fechamento nem retomada. Configuração
pendente impede a entrega. Componente destruído/desanexado conserva o
histórico e não recebe comandos posteriores de retomada.

Nenhum pedido do componente é necessário à captura: toda pausa Request
recebe `Fetch.failRequest`, `BlockedByClient`, inclusive para caminho no host
liberado. O controle Fetch complementa a regra de resolução; o inventário
sozinho não prova restrição de rede. Evento Network de componente sem Fetch
confirmado recusa como alvo sem contenção, assim como nos demais secundários.

O histórico cumulativo usa a chave `(sessionId, networkId)` e conserva o
comando decidido, `Fetch.continueRequest` ou `Fetch.failRequest`. Não é
apagado pela troca entre robots e documento, fechamento ou destruição do
alvo. A correlação por ordem quando falta networkId não sobrescreve decisão
anterior. Qualquer `Network.responseReceived*` (inclusive ExtraInfo e Early
Hints), `dataReceived`, `loadingFinished` ou pausa Fetch Response de pedido
vetado registra e levanta `RESPOSTA_DE_PEDIDO_VETADO`. O exame precede os
filtros de alvo vivo e de captura elegível herdados do observador passivo.

Esses eventos sem decisão anterior continuam recusando com
`RESPOSTA_ANTES_DA_DECISAO`, agora também para Early Hints no documento,
subrecursos e componentes. Decisão posterior não convalida resposta anterior.
Resposta autorizada sem curso de captura elegível registra
`EVENTO_NAVEGADOR_SEM_CAPTURA_ELEGIVEL`; curso já recusado conserva seu motivo
específico (TLS, origem, cabeçalhos etc.). Eventos requestWillBeSent,
requestWillBeSentExtraInfo e loadingFailed são contabilizados também sem
captura elegível, em qualquer alvo: pedido observado sem decisão impede a
entrega com `PEDIDO_NAVEGADOR_SEM_DECISAO`. LoadingFailed de pedido vetado é
compatível com o veto e não equivale a uma resposta recebida.

Regressões sintéticas reproduzem as três contraprovas do parecer4, cada
evento de resposta isoladamente, alvo principal e workers/componentes,
eventos após destruição, configuração pendente/malsucedida, dois componentes
simultâneos e preservação de veto na correlação sem networkId. Controles
positivos admitem documento normal e componente admitido configurado sem
pedidos. O teste antigo de diagnóstico passa a usar ExtraInfo de pedido:
ExtraInfo de resposta de subrecurso vetado agora deve recusar, e possui
regressão própria. As expectativas da r8 foram atualizadas para exigir Fetch
antes de retomar componentes, preservando o veto a extensões externas.

Comandos, logs e resultados finais constam de
`C:\dev\tmp\codex-0098\relatorio10.md`. O script
`C:\dev\tmp\codex-0098\repetir10.cmd` prepara seis execuções reais sequenciais,
com diagnóstico, logs `r10rep1..6.log` e agregado `r10rep-fim.txt`.
Replays sintéticos não provam emissão nem contenção integral no Brave real.
Esta correção não constitui aprovação do marco e depende de nova auditoria.

Validação após o último patch: 431 testes focados aprovados (incluem as 84
regressões r10); recorte offline completo com 2375 aprovados, 15 skips e 57
desmarcações; repositório/garantias com 7 aprovados; Ruff direto e pela
catraca, comparação de escopo por AST e `git diff --check`, exit 0.
Brave real r10: **NOT RUN**; as seis repetições foram apenas preparadas.
O replay em memória do adaptador anterior falha em 83 dos 84 casos novos,
mantendo o controle de documento normal aprovado. Não houve escrita no Git.

## Histórico da rodada 8

Implementação da instrução expressa do supervisor de 30/11/2026, após
`parecer3.md`. Esta nota substitui os critérios de fechamento e de ordem
temporal da nota `0098-nota-execucao-contencao-alvos.md`. Aplica-se ao modo
ativo; não altera o observador passivo da 0089, as origens autorizadas, a
vigilância de extensões ou o critério de `verified`.

O lançamento ativo exige a URL declarada validada e inclui um único argumento
`--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE <host exato>`. Não há wildcard
na exclusão, nem outra origem excluída; robots e documento usam o mesmo host.
O argumento existente `--no-proxy-server` impõe conexão direta, impedindo que
um proxy faça a resolução remota em lugar do resolvedor sujeito à regra.
`argumentos_lancamento` no recibo contém a lista efetivamente passada ao
processo, inclusive os argumentos de rede e do pipe. O modo passivo mantém
sua lista anterior. Não se trata de firewall: a prova aqui é sobre resolução
de nomes no Chromium e recusa dos eventos incompatíveis observados pelo CDP.

Sintaxe conferida em fontes oficiais do Chromium em 30/11/2026:

- [Configuring a SOCKS proxy server in Chrome](https://www.chromium.org/developers/design-documents/network-stack/socks-proxy/)
  documenta `MAP * ~NOTFOUND` e a exceção `EXCLUDE` para um único host.
- [HostMappingRules](https://chromium.googlesource.com/chromium/src/+/main/net/base/host_mapping_rules.cc)
  compara cada exclusão com o hostname antes de aplicar o mapeamento.
- [Proxy support in Chrome](https://chromium.googlesource.com/chromium/src/+/main/net/docs/proxy.md)
  distingue conexão direta e resolução pelo proxy HTTP/SOCKS.

Alvos `chrome-extension://` são tratados separadamente. Seus IDs devem constar
do inventário da 0089 §2.2(3)(c): `location=5`, caminho absoluto dentro da
instalação do navegador e manifesto disponível, inclusive a forma embutida
já admitida pela 0089. Antes do assentamento, o ativo conserva a identificação
do alvo e a pausa de autoanexação, sem Fetch nem fechamento. Após a barreira,
confere o inventário antes da primeira navegação e só então pode retomar o
componente admitido. Extensão fora dessa lista impede a captura com
`EXTENSAO_NAVEGADOR_NAO_ADMITIDA`. Essa exceção não alcança workers de páginas
nem extensões externas. A regra de resolução vale desde o lançamento.
Componente destruído ou desanexado antes do inventário conserva seu histórico
para a conferência do ID e não recebe comando de retomada após encerrar.

Os demais secundários conservam o veto Fetch e o fechamento sem retomada.
A prova de contenção exige confirmação de `Fetch.enable`; confirmação de
fechamento só retira a pendência de alvo que já tem essa prova. Fetch
indisponível continua fechando o alvo, mas deixa pendência e recusa. Destruição
não retira pendência, inclusive sem anexação. Qualquer evento `Network.*`
de sessão secundária sem prova anterior, inclusive sessão desconhecida ou
evento após destruição, registra e levanta `ALVO_SECUNDARIO_SEM_CONTENCAO`.
Confirmação posterior de Fetch ou fechamento não apaga a recusa. Nova aba
continua recusando. As contagens de alvos são cumulativas na sessão, inclusive
antes da navegação e entre robots e documento; o recibo conserva
`alvos_novos`, `contencoes_alvos`, `alvos_sem_contencao` e a contagem de
componentes admitidos. Sessão recusada não produz recibo de captura admitida.

`responseReceivedExtraInfo`, `responseReceived`, `dataReceived` e
`loadingFinished` antes da decisão Request correspondente registram e levantam
`RESPOSTA_ANTES_DA_DECISAO`. A regra cobre documento, subrecursos e sessões
secundárias contidas, usando decisão própria por sessão/pedido. Fetch Response
também exige decisão anterior. Uma pausa Request posterior não convalida a
resposta. Componentes admitidos pertencem ao navegador confiável e não são
interceptados. Os demais controles de WebSocket, scripts, WAF e bytes
permanecem em vigor.

Regressões sintéticas cobrem as contraprovas do parecer, ordem temporal,
construção do argumento, componentes e extensão não admitida. Não provam
isolamento real do motor nem a hipótese causal de `EXTENSOES_ALTERADAS`.
O ensaio de Planalto e NPL foi tentado no sandbox e recusado na ACL, antes
do lançamento. `C:\dev\tmp\codex-0098\repetir8.cmd` prepara seis execuções,
logs `r8rep1..6.log` e basetemp `r8rep1..6`; acessibilidade e bloqueio real
de terceiro permanecem sem comprovação nesta rodada. O teste sintético de
construção do argumento cobre a alternativa autorizada pelo supervisor.
Resultados completos e comandos: `C:\dev\tmp\codex-0098\relatorio8.md`.

Validação final após o último patch: 322 testes focados aprovados; recorte
offline completo com 2266 aprovados, 15 skips e 57 desmarcações; garantias
estruturais com `-m repositorio`, 7 aprovados; Ruff pela catraca e
`git diff --check`, exit 0. As 64 regressões novas são sintéticas. Um timeout
de PowerShell no recorte anterior passou isoladamente sem alteração do limite
e não se repetiu no recorte final. Esta entrega não substitui auditoria.
