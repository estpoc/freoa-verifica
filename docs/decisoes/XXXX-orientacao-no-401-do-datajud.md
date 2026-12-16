# XXXX — Orientação no 401 do DataJud

Data: 15/12/2026 · Versão: 1.4.0 · Emenda aditiva à 0045, item 1 (chaves de `evidencia`)

## Contexto

A chave pública do DataJud pode ser trocada pelo CNJ (PR #166). O 401 resultante aparecia só como
`http_401`, sem indicar ao usuário o que conferir.

## Decisão

1. Quando o DataJud responde 401, `DatajudConnector._post` mantém `reason == "http_401"`, a categoria
   (`recusa_identificado`) e toda a evidência recebida, e acrescenta `evidencia["orientacao"]`: texto fixo
   do conector, até 200 caracteres, que levanta a hipótese de troca da chave, indica
   `https://datajud-wiki.cnj.jus.br/api-publica/acesso/` e a variável `FV_DATAJUD_KEY`.
2. `orientacao` não é prova, não altera a categoria nem o estado (continua indisponível).
3. Invariantes: a chave (embutida, de ambiente ou o cabeçalho `Authorization`) nunca aparece; o texto é o
   mesmo com ou sem `FV_DATAJUD_KEY`; nenhuma requisição nova; 403, 429, 5xx e demais motivos passam idênticos.
4. Não generaliza para outros conectores.

## Fora de escopo

Renovação automática da chave: 1.4.1.
