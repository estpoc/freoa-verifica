# XXXX: catálogo CVM conferido e mudança por hash

Tasks 6.1 e 6.2 do plano 1.4.0 final.

## Regra

1. O contador "N resultados encontrados" do índice CVM é conferido contra os `<article>` da página. Esperado
   por página: `min(itens_pagina, total - (pagina-1)*itens_pagina)`. Diferença, para mais ou para menos, devolve
   `CandidateList.parcial_motivo = "contador_divergente"`; o serviço declara `status: parcial` com
   `motivo_parcial`. Anexos contam como enumerados (o parser descarta duplicatas só depois da conferência).
2. `listar_catalogo` percorre o índice paginado. Página com as mesmas chaves de uma anterior encerra a
   enumeração com `parcial_motivo = "laco_paginacao"`. Nunca devolve lista sem marca quando a enumeração não
   bate com o contador.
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
