# XXXX. BCB: soma das páginas e NormasVinculadas (Task 6.4)

Complementa a 0100 (contrato aditivo 1.4.0). O número fica `XXXX` até o supervisor numerar.

## Decisão

1. **Paginação conferida.** `BcbConnector.search_paginado` percorre as páginas e só declara a lista completa
   (`parcial_motivo=None`, `total_exato=True`) quando as três condições valem juntas: (a) a soma das linhas lidas
   é igual ao `TotalRows`; (b) as identidades das linhas lidas (tipo, número, `listItemId`) são todas
   distintas, na mesma página e entre páginas; (c) o `TotalRows` anunciado não variou durante a travessia.
   Igualdade com o último contador não basta. Valores de `parcial_motivo`:
   - `soma_divergente`: as linhas lidas não somam o total (inclui página curta antes do total);
   - `truncamento`: página vazia antes do total, teto de páginas (`max_paginas`) ou orçamento da operação
     esgotado;
   - `identidade_repetida`: linha vista duas vezes (a fonte não honrou o deslocamento); a página
     repetida é descartada e o percurso para;
   - `total_variavel`: o total mudou entre páginas (inclusive página vazia com outro total); o percurso para.
   A primeira página vazia com total positivo segue `resposta_invalida` (`unavailable`).
2. **Contagem após filtragem local.** A busca filtra tipo e número no cliente. Percurso completo: `total` é o
   número de candidatos que passaram o filtro, `total_exato=True`, `truncado=False`. Percurso parcial: `total`
   é a cota superior da fonte (`TotalRows`), `total_exato=False`. Zero explícito é `total=0`, exato (não
   `None`). Página inteiramente filtrada não interrompe o percurso; a recusa
   `resposta_parcial_sem_correspondencia` continua valendo para `search` de página única.
3. **Ligação ao serviço.** `_buscar_normas` usa `search_paginado` (até 4 páginas) quando o conector o tem;
   `parcial_motivo` impede `status="ok"` e a resposta ganha `motivo_parcial`, pelo mecanismo já
   entregue pela Task 6.1 (campo condicional existente; apenas valores novos). `search`, usado por `resolve` e `health`, segue lendo uma página.
4. **Limitação conhecida.** A conferência é interna à resposta da fonte: não detecta registro inserido ou
   removido entre duas páginas que mantenha o total e a unicidade. Uma busca por termos livres também não
   prova completude além do que o `TotalRows` da fonte informa.
5. **`NormasVinculadas` como WorkKey.** `parsers.bcb_json.normas_vinculadas_bcb` converte
   `TIPO;@número;@ano;#...` em `WorkKey`: `RESOLUÇÃO CMN` e `RESOLUÇÃO` (série antiga) → `cmn/resolucao`;
   `RESOLUÇÃO BCB` → `bcb/resolucao_bcb`; `CIRCULAR` → `bcb/circular`; `CARTA CIRCULAR` →
   `bcb/carta_circular`; `INSTRUÇÃO NORMATIVA BCB` → `bcb/instrucao_normativa`. Tipo desconhecido ou
   entrada malformada não vira chave: volta numa segunda lista (`nao_resolvidas`) com o texto original.
6. A Task 5.4 consome a lista como `saida` do tipo `normas_vinculadas_bcb`. `ParsedDocument` não muda.
