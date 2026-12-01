# 0098 — Nota de execução: bloqueio de subrecursos

Correção da auditoria adversarial, por instrução expressa do supervisor em
30/11/2026. Complementa a execução da 0098; não amplia origens, não altera
`verified` nem o observador passivo da 0089.

Só o adaptador ativo habilita `Fetch` no estágio `Request` para todos os
pedidos da página. Admite uma única solicitação GET do documento principal
declarado, no quadro raiz, sem redirecionamento. O mesmo vale para a navegação
administrativa ao robots, que precede a navegação ao documento e sua consulta
ao robots da origem. Qualquer outro pedido recebe `Fetch.failRequest` com
`BlockedByClient` antes da emissão: imagens, scripts, folhas, Fetch/XHR,
documentos secundários e qualquer outro tipo, em qualquer origem.

Bloquear todos os subrecursos dispensa inferir autorização de robots de
terceiros ou consultar novas origens: a captura usa o corpo integral da
resposta de rede do documento, nunca o DOM. Nenhum subrecurso é necessário
para a prova de origem, que continua confrontando os eventos reais do
documento, ExtraInfo, TLS/IP, status, bytes e término. Os comandos de Request
não modificam parâmetros de pedidos admitidos. A interceptação em Response
continua restrita ao documento declarado.

O script externo do WAF também é bloqueado. Isso não muda a classificação
do corpo recebido: documento válido com a cauda conhecida continua documento;
corpo de desafio continua recusado. Não se executa o script para obter outro
documento ou superar barreira. A regressão sintética conserva integralmente
os bytes da cauda conhecida da 0089; a confirmação em navegador real permanece
no ensaio do supervisor.
