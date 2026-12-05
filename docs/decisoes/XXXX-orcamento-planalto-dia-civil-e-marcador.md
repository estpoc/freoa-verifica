# XXXX - Orçamento do Planalto: dia civil e marcador de disjuntor

Status: proposta (o supervisor numera).

Decisor: Fable (por delegação do titular).

## Problema

A Task 3.3 (D12) manda aplicar os tetos pelo dia civil de America/Sao_Paulo. A rodada
1 agrupava o teto noturno por noite iniciada na véspera: 00h-7h de D+1 contava com
20h-24h de D, e 00h-7h e 20h-24h do mesmo dia civil somavam até 30.000 permissões
noturnas. Além disso, uma falha de gravação ao registrar 403, 429, desafio ou erro
acima de 5% deixava em disco um estado que ainda autorizava requisições.

## Decisão

1. Todos os tetos usam o dia civil. O teto noturno (15.000) soma os dois trechos
   noturnos do mesmo dia civil; o diurno (4.000) tem contador próprio; ambos, e os
   tetos de renovação e demanda, zeram à meia-noite. Versão do estado: 2.
2. Resposta que abre o disjuntor e cuja gravação falha deixa um marcador
   `<estado>.disjuntor` (escrita direta, sem `os.replace`) e trava o objeto na
   memória. `permitir` incorpora o marcador e o remove na próxima gravação bem
   sucedida. Marcador truncado ou ilegível nega (`estado_ilegivel`). Se o disco
   recusar também o marcador, vale só a trava do processo.
3. O carregador valida todos os campos consumidos (prazo com fuso, janela de até
   100 elementos 0/1, contadores inteiros não negativos, dia ISO); estado inválido
   vira `estado_ilegivel`.

## Consequências

Estado de versão 1 (nunca usado em produção) passa a negar como ilegível. Ao fim de
um dia civil, o teto noturno do dia seguinte volta a 15.000 à meia-noite.
