# 0098 — Encerramento ativo e diagnóstico CDP (rodadas 3 e 9)

30/11/2026. Registro do Desenvolvedor, por instrução expressa do supervisor
sobre `5588753`. Não constitui aprovação do marco nem altera o observador passivo,
a porta do transporte ou o critério de `verified`.

## Encerramento

O texto desta seção descreve a rodada 3. A atualização da rodada 9 abaixo
substitui a sequência e os prazos do caminho ativo.

O caminho ativo conserva o lançamento suspenso, a associação ao Job antes da
retomada, `KILL_ON_JOB_CLOSE` e a ausência de permissões de breakaway da 0089.
Termina o Job, confere o retorno e mantém seu handle aberto enquanto consulta
`JobObjectBasicAccountingInformation`. Só confirma saída se `ActiveProcesses=0`
e o principal terminou, no prazo de 15 segundos. Isso inclui filhos sem
`--user-data-dir` e independe da consulta CIM de toda a máquina. Falta do Job,
falha de término/consulta ou processo ainda ativo recusam o resultado; o handle
é fechado também no erro, conservando a contenção de emergência.

Essa é a aplicação ao headless da garantia de encerramento da 0089. O caminho
visível e a nota do sexto ensaio da 0089 continuam usando sua confirmação CIM.
O log fornecido comprova o vencimento da confirmação anterior, mas não distingue
processo remanescente de demora da enumeração. A substituição fornece uma prova
direta da árvore contida, sem presumir qual dessas causas ocorreu no ensaio.

## Limpeza pendente

A §2.7(2) da 0089 prevê isolamento da sobra e recuperação na próxima inicialização.
Por autorização expressa desta rodada, só no modo ativo, uma falha de remoção
depois da prova de Job vazio não invalida bytes já admitidos. O diretório permanece
sob staging protegido; mantêm-se confinamento, 20 tentativas, intervalos de 100 ms
e marca `.limpeza-pendente`. O recibo recebe `avisos=["LIMPEZA_ASSISTIDA_PENDENTE"]`
e o terminal informa a sobra. A recuperação prévia continua obrigatória e bloqueia
nova sessão se não conseguir limpá-la. Sem prova de saída não se apaga o perfil
nem se entrega captura. Uma captura recusada continua recusada mesmo com falha
de remoção. Não há exceção para processo vivo.

## Cabeçalhos e diagnóstico

Não se mesclam metadados Fetch e ExtraInfo. Mantêm-se confronto de hash dos
pares, ExtraInfo obrigatório, gramática estrita e recusa de Content-Type ausente
ou duplicado. Um único `text/html` sem charset é admitido quando há prova da
interpretação pelo mecanismo existente. A rodada acrescenta regressões de
caixa, cookies repetidos, texto bruto divergente do mapa, evento ExtraInfo
repetido e ExtraInfo ausente; elas não demonstram a causa do ensaio real.

`FV_0098_DIAGNOSTICO_CDP=1` habilita JSONL por sessão no home declarado, portanto
sob o basetemp quando o teste real passa `home=tmp_path`. O arquivo fica fora do
perfil descartado, com nome `sessao-0089-<id>-cdp.jsonl`. Sem a variável não há
arquivo. O diagnóstico registra até 10.000 eventos do documento principal,
incluindo o robots, com etapa `robots`/`documento`, nome de evento, IDs
pseudonimizados pelo mesmo SHA-256 truncado, status/protocolo admitidos e
contagens por nome em `headers`, `responseHeaders`, `response.headers`,
`headersText` e `headersInterpretados`. Este último é o resultado da gramática
estrita do texto bruto, permitindo conferir a contagem que chega à porta.
O campo `sequencia` conserva a ordem de chegada. Até 128 projeções sanitizadas
de eventos ainda não correlacionados ficam reservadas no orçamento da sessão;
as do pedido principal são emitidas quando seu requestId aparece, inclusive
ExtraInfo anterior ao pedido. As de subrecursos são descartadas ao encerrar.
Nomes desconhecidos viram `outros`; não há valores, URLs, corpo, query,
Authorization, cookies, linha de comando ou perfil pessoal no arquivo.

Fontes técnicas primárias consultadas em 30/11/2026:

- [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects):
  associação de filhos e limites de breakaway.
- [TerminateJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject):
  término dos processos e Jobs filhos, retorno da chamada.
- [JOBOBJECT_BASIC_ACCOUNTING_INFORMATION](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_accounting_information):
  estrutura e `ActiveProcesses`.
- [NetworkHandler Chromium](https://raw.githubusercontent.com/chromium/chromium/main/content/browser/devtools/protocol/network_handler.cc):
  `OnResponseReceivedExtraInfo` publica mapa e texto bruto recebidos da rede.

Essas fontes descrevem contratos técnicos. Não substituem o ensaio da versão
Brave instalada. Resultados e pendências: `C:\dev\tmp\codex-0098\relatorio3.md`.

## Atualização — rodada 9 (30/11/2026)

Implementação determinada pelo supervisor sobre `1536475`, no papel de
Desenvolvedor. Os seis logs `r8rep1..6.log` confirmam seis recusas de saída
entre 12 capturas. Os 12 traços CDP terminam em `Network.loadingFinished`,
com as mesmas contagens de eventos por alvo, tanto nos verdes quanto nas
recusas. Não registravam contabilidade do Job, tipos de processos ou código
de saída; não permitem atribuir causalidade a utility, componentes ou DNS.

O ativo tenta `Browser.close` antes de matar o Job. A última escrita passa a
não bloqueante para um pipe cheio/perdido não impedir o término forçado.
Falha do envio segue imediatamente para `TerminateJobObject`; sem falha,
consulta o Job durante até 5 s. Nem ACK, EOF, ausência de alvos CDP, saída
isolada do principal ou inventário de componentes confirma encerramento.
Se faltar prova, chama `TerminateJobObject`, exige retorno de sucesso e
espera até mais 45 s. Os dois caminhos só confirmam com
`ActiveProcesses=0` **e** código de saída disponível do principal, mantendo
o handle aberto durante toda a prova. Consulta/término malsucedido ou prazo
sem prova recusam a captura; `KILL_ON_JOB_CLOSE` permanece como contenção
de emergência. Perfil sem prova de saída não é apagado nem libera bytes.
O inventário e o tratamento de componentes da rodada 8 permanecem intactos.
O caminho passivo da 0089 conserva o prazo de 15 s e seus argumentos.

Só no lançamento ativo foram acrescentados `--disable-component-update`,
`--disable-background-networking`, `--no-pings` e
`--disable-domain-reliability`, existentes na fonte do Chromium. São redução
de atividade de fundo, sem substituir a restrição de DNS, interceptação,
vigilância ou a prova do Job. Não se afirma que desliguem todo serviço Brave.
Não foram incluídas flags Brave sem eficácia demonstrada no Windows:
`disable-brave-update` é documentada para Sparkle; a feature `BraveRewards`
consultada está condicionada ao Android. P3A usa a preferência local
`brave.p3a.enabled`; os switches P3A consultados não oferecem um desligamento
geral. Não se alteraram preferências pessoais, políticas ou instalação.

Com `FV_0098_DIAGNOSTICO_CDP=1`, o mesmo JSONL recebe eventos
`encerramento.*`, independentes do limite de 10.000 eventos CDP: início,
tentativa de `Browser.close`, entrada/retorno/falha de `TerminateJobObject`,
amostras, prazo vencido, prova confirmada e fechamento do handle.
`monotonic_s` situa cada evento; amostras a cada 100 ms contêm fase,
`ActiveProcesses` e `codigo_principal` (null enquanto vivo). Durante a espera,
até uma vez por segundo por fase, há snapshot dos PIDs **do próprio Job**,
inclusive Jobs filhos, e projeção de `--type=` para contagens numa lista
fechada: principal, renderer, utility, gpu-process, crashpad-handler, zygote,
outro ou indisponivel. Não há enumeração CIM global, PID, linha de comando,
subtipo de utility, URL, valor de cabeçalho ou segredo no diagnóstico.
Processo já inacessível/término concorrente pode tornar o tipo indisponível;
o snapshot não integra a decisão de saída. Falha de escrita do diagnóstico
não impede a contenção e deve ser tratada como evidência incompleta.

Regressões sintéticas cobrem saída graciosa, queda no término forçado,
canal perdido/pipe cheio, esvaziamento após 20 s, filho remanescente,
principal ainda vivo, falhas de consulta/término e sanitização do diagnóstico.
Um ensaio Windows com processo Python sintético, sem rede e fora do
repositório, confirmou projeção `utility`, término do Job e prova zero.
O ensaio Brave foi bloqueado antes do lançamento por
`ACL_ASSISTIDA_SetFileSecurityW_WINERROR_5`. A estabilidade real e a
comparação causal entre as hipóteses permanecem pendentes das repetições.
Script: `C:\dev\tmp\codex-0098\repetir9.cmd`; evidências e resultados finais:
`C:\dev\tmp\codex-0098\relatorio9.md`. Não constitui aprovação do marco.

Fontes técnicas primárias consultadas em 30/11/2026:

- [CDP Browser.close](https://chromedevtools.github.io/devtools-protocol/tot/Browser/#method-close):
  comando de fechamento do navegador; não substitui a prova de processos.
- [Chromium chrome_switches.h](https://raw.githubusercontent.com/chromium/chromium/main/chrome/common/chrome_switches.h):
  definição das quatro flags adotadas.
- [Brave browser main parts](https://raw.githubusercontent.com/brave/brave-core/master/browser/brave_browser_main_parts.cc):
  encaminha `kDisableComponentUpdate` ao atualizador sob demanda.
- [Brave switches](https://raw.githubusercontent.com/brave/brave-core/master/components/constants/brave_switches.h),
  [Rewards features](https://raw.githubusercontent.com/brave/brave-core/master/components/brave_rewards/core/features.cc),
  [P3A switches](https://raw.githubusercontent.com/brave/brave-core/master/components/p3a/switches.h),
  [P3A prefs](https://raw.githubusercontent.com/brave/brave-core/master/components/p3a/pref_names.h)
  e [P3A service](https://raw.githubusercontent.com/brave/brave-core/master/components/p3a/p3a_service.cc):
  limites das alternativas Brave examinadas.
- [Job accounting](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_accounting_information)
  e [TerminateJobObject](https://learn.microsoft.com/en-us/windows/win32/api/jobapi2/nf-jobapi2-terminatejobobject):
  contagem e término dos processos associados. Processo não pode adiar ou
  tratar esse término; a contagem pode depender da saída e liberação de
  referências, portanto espera de rede não é causa comprovada do atraso.
- [Job process list](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_process_id_list):
  snapshot inclui a hierarquia do Job.
- [Python os.set_blocking](https://docs.python.org/3.14/library/os.html#os.set_blocking):
  pipes Windows suportam alteração de bloqueio desde Python 3.12; falha em
  runtime segue para o término forçado.
