# XXXX — Sinais baratos e rodízio de recoleta (Task 4.1)

Implementação da Task 4.1 do plano 1.4.0 final. Numeração reservada ao supervisor.

Sinais do Senado (vides), relações diretas e inversas do normas.leg.br e hash dos
bytes da ficha CVM apenas enfileiram recoleta. A primeira observação é conservadora:
também marca pendência. Igualdade não confirma texto, dispositivo ou vigência e
nunca remove pendência. Ausência, formato inválido ou recusa propagam indisponibilidade;
não se confundem com lista vazia explícita. A coleta interrompe na primeira falha,
preservando observações anteriores e marcando a obra afetada como pendente.

Estado operacional usa a tabela migrada existente `sync_state`, com namespaces
`sinais:<fonte>` e `rodizio`. Pendências usam a constante canônica `FONTE_PENDENTE`
da revalidação, com instante UTC e microssegundos para compatibilidade com remoção
condicional após captura. Não há alteração de registros, capturas ou estado jurídico.
Não é necessária nova migração nem mudança do contrato MCP.

O rodízio percorre IDs ordenados, com cursor persistente, e enfileira ceil(N*f)
obras por execução diária, incluindo obras sem sinais. Para acervo estável, cobre
todas em no máximo ceil(1/f) execuções, de qualquer posição inicial. Chamadas extras
avançam o cursor; o chamador controla periodicidade. Pendências sobrevivem a falha
de recoleta e não são consumidas pela seleção. Mudanças no universo durante o ciclo
não têm prazo fixo, mas novos IDs entram na próxima seleção que os alcançar.

As funções não são conectadas ao serviço nesta task (`service.py` preservado).
Detecção de texto exige que o consumidor execute e confronte a recoleta dos IDs
selecionados; indisponibilidade da fonte impede garantia de detecção em dias corridos.
O teste de um ciclo usa recoleta controlada com bytes distintos, sem acesso à rede.
