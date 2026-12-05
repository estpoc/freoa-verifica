# XXXX - Orçamento do Planalto: dia civil e marcador de disjuntor

Status: implementada na task t33r3; aguarda auditoria e numeração pelo supervisor.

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
   tetos de renovação e demanda, zeram à meia-noite. Versão do estado: 3.
2. Antes de autorizar uma requisição, `permitir` grava uma reserva pendente no
   JSON, junto com os contadores, via temporário, fsync e replace. Não autoriza
   outra enquanto houver pendência. Somente o objeto que reservou pode registrar
   o resultado; a tentativa consome essa capacidade antes de qualquer leitura.
   Falha de leitura ou escrita, interrupção abrupta ou indisponibilidade total
   durante o registro deixa a reserva bloqueando inclusive após reinício e 24 h.
   Isto protege todos os resultados, inclusive erros anteriores ao sexto erro.
3. Resposta que abre o disjuntor escreve o marcador `<estado>.disjuntor` antes do
   replace final, com prazo, motivo e identificador da reserva. O marcador
   correspondente resolve a pendência conservadoramente como disjuntor de 24 h;
   marcador de outra reserva não a resolve. Marcador truncado nega como ilegível.
   A gravação final consolida a resposta e retira a pendência; somente depois
   remove o marcador. Falha na remoção pode causar recusa conservadora.
4. `registrar` sem reserva continua disponível, com marcador preventivo antes
   da gravação final (sem prazo quando a resposta não abre disjuntor, negando
   como ilegível se não consolidar). Não há proteção possível contra disco
   totalmente indisponível antes da primeira escrita sem reserva anterior.
   O contrato operacional exige `permitir` antes de toda requisição.
5. O carregador valida todos os campos consumidos (pendência obrigatória, prazo com fuso, janela de até
   100 elementos 0/1, contadores inteiros não negativos, dia ISO); estado inválido
   vira `estado_ilegivel`.

## Consequências

Estados de versões 1 e 2 passam a negar como ilegíveis, sem migração automática
que presuma ausência de resposta perdida. Pendência desconhecida não expira:
reconciliação depende do supervisor/Fable, sem API de descarte automático.
Uma reserva sem resultado também bloqueia, mesmo que a chamada não tenha ocorrido.
Os testes de cotas concluem suas reservas antes de simular reinício; os limites
e suas asserções permanecem. Ao fim de
um dia civil, o teto noturno do dia seguinte volta a 15.000 à meia-noite.

Escopo de durabilidade: término do processo e falhas de I/O, preservados os arquivos
confirmados. Não se afirma tolerância a corrupção do volume ou perda física do disco.
Não há suporte a escritores concorrentes. CHANGELOG e número definitivo ficam
para consolidação do orquestrador, conforme instruções da rodada 3.
