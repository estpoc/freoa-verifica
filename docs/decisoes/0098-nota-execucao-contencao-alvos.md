# 0098 — Nota de execução: contenção de alvos e prova de Request

Correção da segunda auditoria, por instrução expressa do supervisor em
30/11/2026. Aplica-se exclusivamente ao adaptador ativo. Não altera o
observador passivo da 0089, origens autorizadas ou o critério de `verified`.

Antes de cada `Page.navigate`, inclusive para robots, o adaptador envia
`Emulation.setScriptExecutionDisabled({value:true})` à sessão principal e
exige a confirmação do comando. A captura continua usando os bytes de rede,
sem DOM ou execução de scripts. O desafio do WAF continua sendo classificado
pelo corpo: a cauda conhecida em documento válido não o transforma em
desafio, enquanto CAPTCHA continua produzindo `DESAFIO_NAVEGADOR`.

Todo alvo secundário auto-anexado recebe `Fetch.enable` para todos os URLs
no estágio Request. Qualquer pausa nessa sessão recebe `Fetch.failRequest`
com `BlockedByClient`. Esses alvos **nunca recebem retomada**, mesmo quando
Fetch está disponível: o adaptador solicita `Target.closeTarget` e exige
confirmação de sucesso. Assim não depende de suporte uniforme de Fetch ou
de autoanexação recursiva em workers/OOPIFs para autorizar execução secundária.
Se Fetch for recusado, fecha sem retomar e registra
`FETCH_ALVO_INDISPONIVEL`; no caminho suportado registra
`ALVO_SECUNDARIO_FECHADO`. Falta de pausa do depurador recusa a captura.

Criação e anexação do mesmo alvo contam uma vez por captura. O recibo contém
`alvos_novos` (contagens por tipo) e `contencoes_alvos` (contagens por motivo),
sem IDs ou URLs secundárias. Tipo não reconhecido é agregado como `outro`.
Alvo criado sem confirmação de fechamento/destruição impede a admissão;
qualquer nova aba `page` recusa a captura, mesmo sem pedido de documento.

`Network.webSocketCreated` e eventos de handshake recusam imediatamente a
captura com `WEBSOCKET_NAVEGADOR`, em qualquer sessão ou origem. Isso é uma
recusa de segurança, não alegação de interceptação do handshake pelo Fetch.
A prevenção de WebSocket iniciado por script é a desativação prévia de scripts.

A admissão exige uma única decisão `continueRequest` do GET declarado no
quadro raiz, confirmada pelo protocolo, e sua correlação com o documento
capturado. A decisão deve preceder a observação do pedido; quando CDP entrega
`requestWillBeSent` antes da pausa, exige-se o mesmo `networkId`. Sem
`networkId`, apenas a ordem anterior ao pedido é admitida. Uma pausa Request
posterior à Response, inclusive à pausa Fetch Response, não serve de prova.
Todo pedido Network observado na sessão principal deve ter decisão Request;
replay sem pausa e pedido sem decisão produzem
`PEDIDO_NAVEGADOR_SEM_DECISAO`. As demais pausas continuam bloqueadas.

Regressões sintéticas exercitam service_worker, worker, shared_worker,
iframe/OOPIF, nova aba, Fetch disponível/indisponível, fechamento pendente ou
recusado, WebSocket, ordens de eventos, correlação divergente, replay sem
pausa, comando de scripts e corpos do WAF. A confirmação no motor instalado
e nas fontes oficiais é responsabilidade do ensaio real; testes sintéticos
não comprovam comportamento de rede do Brave real.
