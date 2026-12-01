# 0098 — Nota de execução: preexistentes sem pausa e barreira (r12)

01/12/2026, por instrução expressa do supervisor. Regra limitada ao modo
ativo; complementa a nota de rede temporal da r11. Não altera `verified`,
o observador passivo da 0089, o transporte, a identidade ou o encerramento.

A anexação sem `waitingForDebugger:true` continua recusada, com exceção
provisória para alvo observado antes do envio efetivo de `Page.navigate`:
componente do inventário 0089 ou serviço do navegador com tipo `browser`
ou `other` e URL vazia. A lista de serviços é fechada; worker vazio, tipo
desconhecido e página `about:blank` não provam serviço do navegador.
Identidade de extensão precisa ter o formato `[a-p]{32}` e pertencer ao
inventário antes de configurar Fetch. A anexação anterior ao envio já é
prova de preexistência; `targetCreated` e `Target.getTargets` também deixam
pendência por alvo. Preparar URL em `abrir_navegacao` não equivale a navegar.

A exceção exige `Fetch.enable` confirmado com `urlPattern:*`, estágio
`Request`, e veto de todos os pedidos. Qualquer evento `Network.*` entre
anexação e confirmação torna a recusa `ALVO_SEM_PAUSA` permanente; ACK
posterior, destruição ou nova navegação não apagam a falha. Falha do
controle também recusa. A configuração mantém observação Network; alvo
que já corria não recebe `Runtime.runIfWaitingForDebugger`.

O adaptador ativo faz snapshot `Target.getTargets` antes de enviar
`Target.setAutoAttach` e novamente antes de cada navegação, depois da
espera de taxa. Não envia `Page.navigate` enquanto houver alvo observado
sem contenção ou configuração de componente pendente. Essa barreira é
reconferida no ponto de envio. Falta de anexação continua impedindo
entrega mesmo se o alvo desaparecer. Alvo sem pausa anexado depois do
primeiro envio recusa, inclusive se havia sido criado antes dele: Fetch
posterior não satisfaz a exigência de confirmação anterior ao envio.

O diagnóstico opt-in registra criação, snapshot e anexação, inclusive a
anexação recusada: tipo em lista fechada, esquema, identidade de extensão
válida e origem projetada, targetId em hash, pausa, tempo desde início,
antes/depois do último envio de navegação e tempo relativo quando já
houve envio. Antes do envio, o delta relativo ao envio futuro é nulo.
`existia_antes_autoattach:true` exige observação/snapshot anterior ao envio;
nulo indica ausência dessa prova, nunca prova de inexistência. Caminhos,
query, fragmento, credenciais e hosts livres não são publicados. Tipos e
esquemas fora da lista são projetados em `outro`.

Os testes geram eventos CDP sintéticos no próprio código. Cobrem a
exceção, a barreira e suas recusas; não demonstram emissão de rede do Brave.
O tipo do alvo recusado na r11 é indeterminado nos traços disponíveis:
aquele diagnóstico não registrava `Target.*`, e os traços das capturas
recusadas começam no encerramento. Componentes de inicialização permanecem
hipótese, a conferir no ensaio r12. `repetir12.cmd`, fora do repositório,
prepara seis execuções reais com diagnóstico, logs e marcadores de saída.
Este registro de desenvolvimento não substitui auditoria independente.
Ausência de confirmação Fetch até o prazo e tentativa de entrega enquanto
essa confirmação falta também conservam `ALVO_SEM_PAUSA`, inclusive se o
alvo já foi destruído; o timeout genérico não substitui esse motivo.

A exceção para serviços de URL vazia aplica-se apenas à anexação sem
pausa. Serviços já pausados conservam o caminho anterior dos secundários:
Fetch e fechamento confirmado, sem retomada. Dois controles de regressão
preservam esse limite de escopo.
