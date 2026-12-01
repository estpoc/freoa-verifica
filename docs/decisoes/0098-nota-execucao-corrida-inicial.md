# 0098 — Nota de execução: corrida da aba inicial (rodada 14)

01/12/2026. Complementa `0098-nota-execucao-principal-inicial.md` (rodada 13).

## Causa

O `ALVO_SEM_PAUSA` intermitente do ensaio real (r11 a r13) tinha duas origens,
ambas da corrida entre a criação da aba inicial `about:blank` e o
`Target.setAutoAttach`, apuradas com pilha no Brave real:

1. Aba presente no snapshot (caminho da r13): o `Network.enable` da sequência
   herdada faz o navegador emitir `Network.policyUpdated`, sem parâmetros, na
   sessão principal. A guarda da r13 tratava qualquer `Network.*` como tráfego
   anterior aos controles.
2. Aba criada entre a resposta do `Target.getTargets` (snapshot sem página) e
   o efeito do `Target.setAutoAttach`: anexada sem pausa e sem prova de
   preexistência.

## Correção

- A guarda da principal sem pausa ignora só `Network.policyUpdated` com
  `params == {}`: notificação do próprio comando, que não identifica pedido
  nem resposta. Com qualquer parâmetro, continua recusando.
- Sem página no snapshot anterior ao autoattach, o adaptador não envia o
  `Target.setAutoAttach`: aguarda `Target.targetCreated` de página, refaz o
  snapshot e só então segue. A principal passa a ser sempre a aba inicial
  provada no snapshot (caminho único da r13). O prazo de `navegar` limita a
  espera.

Nada muda fora de `AdaptadorNavegador`. As recusas das rodadas 11 a 13
permanecem.

## Ensaio real

Brave, seis repetições de `tests/test_navegador_0098_real.py`: 12/12
(`r14rep1..6.log`), mais dez capturas seguidas do robots do NPL: 10/10.
