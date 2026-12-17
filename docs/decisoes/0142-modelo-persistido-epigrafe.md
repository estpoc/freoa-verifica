# 0142 — Modelo persistido anterior à epígrafe própria

Data: 2026-12-12. Task 3.5az, rodada 2. Numeração pelo supervisor.

## Regra

Na reconstrução do banco em `Verifica._rebuild_from_db`, títulos persistidos
de Planalto e DOCX da CVM só podem sustentar identidade se a versão do parser
comprovar a regra da epígrafe própria. O parser antigo podia guardar como
título uma remissão posterior a outro ato.

Os pisos históricos são `1.2.10` para `planalto` (3.5ax, commit `adc245c`)
e `1.2.12-cvm-editorial5` para `cvm_docx` (3.5ay, commit `a238eb1`).
A versão atual `1.2.13-cvm-editorial6` preserva a regra; a referência literal
a editorial5 na tarefa original não impede a correção solicitada nesta rodada.

Comparam-se componentes numéricos, nunca strings. Planalto exige a tripla
numérica e o piso indicado. CVM exige tanto a tripla base mínima quanto
o contador editorial mínimo 5; aumentar a base não compensa editorial antigo.
Ausência, tipo inválido, sufixo desconhecido e formato não comparável exigem
reprocessamento. Componentes de mais de nove dígitos são não comparáveis.

A recusa precede a desserialização, inclusive quando falta `parser_version`,
e retorna `SourceUnavailable` com motivo próprio:

- `planalto_modelo_requer_reprocessamento`;
- `cvm_docx_modelo_requer_reprocessamento`.

O resultado público é indisponibilidade, nunca identidade verificada ou
vigência sustentada por esse modelo. A guarda não modifica as chamadas de
`validate_identity`, o esquema, os parsers ou os contratos públicos. Modelos
compatíveis seguem o confronto já existente. `MemoryResolver` e outros perfis,
inclusive `cvm_pdf`, não recebem esta exigência de versão persistida.

## Recuperação e alcance

O acervo afetado fica indisponível até `reprocessar_capturas` reler os bytes
com o parser atual e reconferir a identidade. O ato correto tem o modelo
substituído; conteúdo divergente invalida a associação da obra. Os recibos
de captura são preservados. Não há migração nem mudança de esquema.

Operação existente: `python -m freoa_verifica.cli --home <acervo> acervo reconstruir`
reconstrói os derivados em cópia e usa `reprocessar_capturas`. Sem
`--com-situacao`, esta operação não solicita atualização cadastral em rede.
Esta task só executa sobre homes temporários de testes.

Há seis locais de chamada da reconstrução: seleção canônica em `indexar_obra`,
recursão por anos, seleção de capturas em `_selecionar_camara`, dois ramos de
`_resolve` (fonte explícita e resolução normal) e `_obra_local`. São quatro
métodos chamadores externos mais a própria recursão. A guarda é comum a todos;
`_obra_local` converte a indisponibilidade em ausência de alvo comprovado.

## Evidência de regressão

`tests/test_identidade_modelo_persistido.py` gera HTML e DOCX sintéticos em
memória, com propósito explícito; nenhuma fixture real é modificada. Cobre
versões antigas, ausentes e inválidas, pisos e versões posteriores, entradas
da reconstrução, recuperação pelos bytes e preservação do resolver em memória.
Antes da guarda: 36 falhas e 8 controles aprovados, com reprodução de identidade
`verified` indevida nos dois perfis. Depois: 44 testes aprovados.
A mutação que desativa a guarda apenas em memória derruba os dois casos
representativos (Planalto `1.2.9` e CVM `1.2.13-cvm-editorial4`), ambos
novamente com identidade `verified` indevida.
