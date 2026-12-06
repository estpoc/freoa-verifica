# XXXX: catálogo CVM conferido e mudança por hash

Tasks 6.1 e 6.2 do plano 1.4.0 final.

## Regra

1. O contador "N resultados encontrados" do índice CVM é conferido contra os `<article>` da página, sempre que a
   página enumera atos. Zero declarado (`0 resultados encontrados` ou `Nenhum resultado encontrado`) com atos
   enumerados é divergência: os atos saem com `parcial_motivo = "contador_divergente"`, nunca lista vazia. Zero
   declarado sem atos enumerados segue vazio e sem marca. Com `itens_pagina` informado, o esperado por página é
   `min(itens_pagina, total - (pagina-1)*itens_pagina)`; diferença, para mais ou para menos, devolve o mesmo
   motivo. Sem `itens_pagina` (chamadores antigos) só o zero é conferido. Anexos contam como enumerados (o
   parser descarta duplicatas só depois da conferência). O serviço declara `status: parcial` com `motivo_parcial`
   (contrato em `docs/CONTRATO.md`, `buscar_legislacao` e sincronização de normas).
2. `listar_catalogo` percorre o índice paginado. Página cujo **conjunto** de chaves é igual ao de uma anterior
   (a ordem não conta) encerra a enumeração com `parcial_motivo = "laco_paginacao"`. Página que repete só parte
   das chaves não é laço: as chaves repetidas são deduplicadas e a conferência do contador decide. Nunca devolve
   lista sem marca quando a enumeração não bate com o contador. Toda a coleta roda sob uma única guarda,
   inclusive os GET/POST das páginas seguintes. Mudança do contador entre páginas, inclusive seu aparecimento
   ou desaparecimento, mantém `contador_divergente` até o fim da coleta, mesmo se cada página isolada conferir
   ou o contador retornar ao valor inicial. `total` continua sendo o último total lido; não prova completude
   quando há motivo de parcialidade. A detecção de laço mantém precedência sobre a divergência.
3. A ficha do ato prevalece sobre o catálogo: catálogo sem "(Revogada)" e ficha com revogação resulta em
   `revogada` (comportamento já existente, agora coberto por teste).
4. Mudança de conteúdo é o hash (sha256) dos bytes capturados. `Last-Modified` e outros cabeçalhos nunca decidem:
   `ressincronizar` conta `mudadas` (hash diferente do anterior) e `sem_mudanca` (hash igual); primeira leitura
   não conta em nenhum.
5. DOCX consolidado (com `w:strike`) segue preferido ao PDF; o PDF só entra se o DOCX faltar de forma explícita
   (404/410). Recusa ou desafio não autoriza tentar o PDF.

## Por quê

Contador divergente ou laço indicam enumeração incompleta; tratá-la como completa transformaria ausência em
inexistência. Cabeçalhos de data variam sem mudança de texto e fariam relatar mudança falsa.
