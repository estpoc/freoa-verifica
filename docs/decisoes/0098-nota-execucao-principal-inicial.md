# 0098 — Nota de execução: página principal inicial sem pausa (r13)

01/12/2026, por instrução expressa do supervisor. Complementa a r12
somente no adaptador ativo. Não altera `verified`, o observador passivo,
os argumentos do navegador, o transporte ou o encerramento.

No traço r12rep1, sessão `6a33702bced24c81bff66d780c1c131a`, a única
página inicial é observada em `targetCreated` (1,316706 s), no snapshot
`getTargets` (1,331942 s) e em `attachedToTarget` (1,346058 s), sem pausa,
antes da navegação. O snapshot já reservava `alvo_page_inicial`, mas
`_anexar` aplicava o veto genérico sem pausa antes de escolher a principal.
Como `about:blank` não é serviço nem extensão, a execução nunca alcançava
o ramo da principal. Não era prova de um alvo secundário: faltava levar
a identidade reservada para a classificação anterior ao veto.

Agora o snapshot anterior ao envio de autoattach reserva como candidata
sem pausa somente a única página cuja URL é exatamente `about:blank`.
Duas páginas recusam. A anexação calcula primeiro se o alvo será a
principal; a exceção exige essa escolha, identidade igual à do snapshot,
URL ainda `about:blank` e ausência de navegação/pedido principal emitido.
Não basta ser a primeira anexação nem ter sido observado em targetCreated.
Uma página não escolhida, sem snapshot comprobatório ou anexada sem pausa
depois da navegação continua recusada. As exceções de componentes da r12
permanecem separadas da principal.

A principal recebe Fetch Request `*` antes da sequência herdada de
Network/Page/árvore. Antes do primeiro `Page.navigate`, precisam estar
confirmados todos esses comandos, a conclusão da sequência herdada,
UA identificado, Accept-Language, Fetch da navegação e
`Emulation.setScriptExecutionDisabled(value:true)`. A conferência no envio
exige os ACKs e nenhuma pendência dessa sessão. O comando herdado
`Runtime.runIfWaitingForDebugger` permanece na sequência e exige ACK;
como a página já corria, ele não constitui prova de pausa.

Qualquer evento `Network.*` ou `Fetch.*` da principal antes dessas
confirmações deixa `ALVO_SEM_PAUSA` persistente, inclusive ExtraInfo,
loadingFailed, WebSocket, pausa de pedido e desafio de autenticação.
ACK tardio não convalida a execução. Falha de comando também recusa, assim
como prazo esgotado durante a configuração. Fetch inicial confirmado
sozinho não libera rede nem navegação. Resultado continua sujeito à
contenção completa e a todas as provas de captura anteriores.

As regressões sintéticas são geradas em código em
`tests/test_navegador_0098_r13.py`; o ciclo completo em
`tests/test_navegador_0098.py` inclui principal sem pausa, robots 404 e
documento 200, com e sem componente preexistente. As contraprovas dos
pareceres 4 e 5 permanecem nos testes r10/r11, sem alteração.

`C:\dev\tmp\codex-0098\repetir13.cmd` prepara seis execuções reais
sequenciais com diagnóstico ligado e logs `r13rep1..6.log`. Ensaios,
limites e resultados constam de `relatorio13.md` no mesmo diretório.
Esta implementação e sua validação não substituem auditoria adversarial
independente nem autorizam avanço do marco.
