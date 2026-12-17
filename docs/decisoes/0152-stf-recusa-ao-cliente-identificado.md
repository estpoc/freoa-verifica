# 0152 — Recusa do STF ao cliente identificado

Data: 17/12/2026 · Versão: 1.4.0 · Emenda aditiva à 0045, item 1 (chaves de `evidencia`); aplica a 0097

## Contexto

- 15/12/2026, no CI: `portal.stf.jus.br` respondeu HTTP 403 ao cliente identificado em `/processos/`.
- 16/12/2026, execução local: mesma resposta.
- 17/12/2026, 11h12 (Brasília), V2 diurna, uma requisição, máquina habitual: recusa também em horário comercial, o que enfraquece a hipótese de janela noturna. Resultado: `{"ok": false, "reason": "http_403", "categoria": "recusa_identificado", "evidencia": {"status": 403, "url": "https://portal.stf.jus.br/processos/listarProcessos.asp?classe=ADI&numeroProcesso=7000"}}`.
  Alcance: uma só rota (`/processos/listarProcessos.asp`). Não prova recusa nas súmulas nem em `sistemas.stf.jus.br`, nem barreira permanente.

Pela 0097, a ferramenta não contorna a recusa.

## Decisão

1. Quando `portal.stf.jus.br` ou `sistemas.stf.jus.br` responde 403 sem marcador de desafio, a `Unavailable` do
   `StfConnector` mantém `reason == "http_403"`, a categoria `recusa_identificado` e toda a evidência recebida, e
   acrescenta `evidencia["orientacao"]`: texto fixo de até 240 caracteres ("STF recusou o cliente identificado
   (HTTP 403). A ferramenta não contorna a recusa e não há sessão assistida para o STF nesta versão. Nada foi
   confirmado nem negado: confira diretamente no portal do STF."). Vale para `resolve`, `fetch`, `list_decisoes`,
   `list_sumulas` e `resolve_tema`; a rota da API (`_pagina_api`) não muda.
2. O estado continua indisponível: nunca `None`, lista vazia, "não encontrado" ou `verified`. Nenhuma requisição nova:
   sem nova tentativa, outro host, rota ou User-Agent. 403 com marcador (`ambiental_desafio`), 429, 5xx,
   `resposta_inesperada` e `resposta_invalida` passam idênticos.
3. `StfConnector.coverage` ganha a chave aditiva `recusa_observada`, que declara a recusa e que o acervo local não é afetado.
4. Não há via alternativa para o STF na 1.4.0: sem perfil assistido (D-STF-B), e o STF não entra em `FONTES_BARRADAS`
   nem em `PERFIS`. O texto da orientação não cita nenhuma via.
5. Ressalva restrita à 1.4.0: o trio `regressao` / `recusa_identificado` / `http_403` do STF não impede o `fv doctor`
   nem o aceite do `saude-fontes.json`.
6. Retirada da chave `recusa_observada`: por PR, depois de dois `ok` semanais seguidos na issue #8.
7. Registros e capturas já gravados permanecem como estão.

## Questão aberta

Pedido formal ao STF (acesso do cliente identificado ao portal): redigido; depende de aprovação e envio pelo titular.

## Fora de escopo

Qualquer via de acesso ao STF além da atual; mudança em `service.py` (a fachada de `verificar_citacao` não repassa a
evidência da fonte; ver relatório).
