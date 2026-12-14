# XXXX — Aceitação e preservação do registro MCP no Claude Code

Data: 2026-12-05. Task 7.2, rodada 3. Numeração pelo supervisor.

## Contexto

A coincidência de comando e argumentos não basta para reconhecer um servidor
stdio. O `claude mcp add --scope user` também pode reserializar preferências
externas à entrada, contrariando a preservação textual exigida pela task.

## Regra

Antes e depois do `add`, reconhecer somente entrada objeto com `type: "stdio"`,
`command` string igual ao solicitado e `args` array de strings exatamente igual
aos argumentos solicitados. Transporte ausente ou desconhecido não é presumido.
As chaves da entrada devem estar contidas em `{"type", "command", "args", "env"}`.
O campo opcional `env` deve estar ausente ou ser o objeto vazio `{}`: mesmo valores
string podem mudar a configuração ou o acervo, como `FV_HOME`. Chaves adicionais
são divergentes, ainda que uma versão futura do CLI passe a gravá-las; recusar em
excesso é preferível a reconhecer outro registro. A igualdade de `args` exige
a mesma ordem e o mesmo tamanho.
Mesmo sem argumentos, exigir o array vazio explícito. Chave presente com valor
`null` não significa ausência; `mcpServers` presente deve ser objeto nos dois
destinos JSON. Divergências preexistentes dão `falhou:entrada_divergente`, sem
executar o CLI, sem backup e sem alterar o arquivo. Divergências após o `add` dão
`falhou:nao_verificado`, com restauração dos bytes originais ou remoção do arquivo
se ele não existia.

Capturar o texto original e fazer backup antes do `add`. Após sucesso e validação,
inserir somente a entrada conferida no texto original, usando o mesmo mecanismo
de inserção textual do Desktop. Preservar BOM, espaços, quebras e todos os outros
valores; descartar efeitos colaterais do CLI fora da entrada. A gravação final usa
substituição atômica e não cria um segundo backup do conteúdo intermediário.

Se o comando ou a validação falhar, restaurar o original; se não existia arquivo,
remover o arquivo criado pela tentativa. Falha da restauração também é falha do
registro, nunca sucesso; o backup anterior permanece disponível.

Rodada D5 t72ar2: `Unavailable` conserva a instância, categoria e motivo e é
propagada pelo controlador, após a restauração no fluxo Claude Code. Não é
reduzida a `falhou:Unavailable` pelo tratamento genérico dos destinos. A leitura
dos arquivos locais usa fluxo textual UTF-8 estrito, sem normalizar quebras de
linha e preservando o BOM a partir do mesmo arquivo aberto. A suíte de
garantias estruturais permanece intacta, sem novas exceções.

## Limites e validação

Operação pressupõe ausência de escritores concorrentes no mesmo arquivo. Não há
transação com outros processos nem garantia contra interrupção abrupta entre o
`add` e a restauração; o backup precede esses passos. Claude real não foi executado.
Regressões usam dublês do CLI e arquivos reais em diretórios temporários, incluindo
HTTP/SSE, valores malformados, `null`, reserialização, alteração de preferências,
BOM/CRLF, idempotência e restauração após falhas.

Não altera contrato MCP/REST, transporte de fontes ou critérios de `verified`.
