# XXXX — Estados operacionais de sinais e rodízio na bateria

Data: 2026-12-05. Correção D5 da Task 4.1, rodada 2; numeração pelo supervisor.

A bateria exclui da contagem de sincronização de carga e de suas pendências os
namespaces operacionais `sinais:senado`, `sinais:normas_leg`, `sinais:cvm_normas`
e `rodizio`, assim como já exclui `renovacao_pendente` e os demais estados de
manutenção. A exclusão usa nomes exatos: não libera fontes desconhecidas nem
trata o status `observado` como conclusão de carga.

Essas linhas registram observações e cursor de recoleta, não carga incompleta
do snapshot. Sua presença após instalação não deve reprovar a bateria. As
pendências reais de carga continuam reprovando o modo estrito e a presença de
seu estado continua reprovando o modo pós-instalação.

Nenhum registro é apagado ou promovido por essa classificação. Sinais continuam
sem poder confirmar texto ou vigência; a fila de renovação continua devida.
As regressões com estado jurídico preenchido comparam todas as colunas antes
e depois de primeira observação, repetição, mudança e falha de sinal.
