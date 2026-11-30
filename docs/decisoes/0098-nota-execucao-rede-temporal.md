# 0098 — Nota de execução: resolução de nomes e prova temporal (rodada 8)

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
