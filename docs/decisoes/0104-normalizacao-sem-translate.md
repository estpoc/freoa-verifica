# 0104 - Normalização de busca sem translate

Status: aprovada.

Decisor: Fable (por delegação do titular), 04/12/2026.

## Problema

O custo de `str.translate(dict)` na remoção de combinantes depende da versão do Python.
A normalização é repetida na seleção da Câmara sobre corpos HTML grandes. O diagnóstico
da Task 1.2 (§§ 2.1, 3.2 e 4, item 2), a conferência de Sol e a decisão de Fable
autorizam a substituição equivalente como item 2 do lote B da Task 1.4.

## Decisão

1. Exceção expressa ao limite da Task 1.4: a mudança de produção fica restrita a
   `normalizar_para_busca` em `freoa_verifica/texto_resposta.py`.
2. Preservar NFKC, casefold e NFKD, nessa ordem. Montar uma classe de regex com os
   caracteres presentes em `base` cujo `unicodedata.combining(c) != 0`, escapados
   por `re.escape`, e removê-los com `re.sub`. Sem combinantes, retornar `base`
   sem regex. Não usar classe estática de combinantes.
3. A equivalência é provada por `tests/test_normalizar_para_busca_equivalencia.py`,
   com a implementação anterior por `translate` como oráculo local: todos os pontos
   de código não substitutos em blocos de 4.096, entradas sem combinantes, somente
   combinantes, decomposições, metacaracteres e vizinhos, e todos os HTMLs das fixtures
   decodificados em UTF-8 com substituição e em latin-1.
4. Entregar em commit separado e reversível, a ser realizado pelo supervisor.
   A memoização do item 3 é outra mudança e não integra esta decisão.

## Validação e limites

Medir a função completa sobre `camara_textos_atualizado_lc123.html` e o subconjunto
`test_il2c_r3.py -k "test_classe_todos and lib"` antes e depois em cada Python disponível.
Executar a regressão de equivalência, os testes existentes de normalização e desafio
e a catraca Ruff. Medições no notebook Windows não demonstram o ganho em Ubuntu:
a medição Ubuntu 3.11/3.12 e o parecer adversarial de Sol previstos por Fable
continuam necessários para o avanço do marco.

## O que não muda

Sem mudança de saída, critérios de `verified`, detecção de desafio, revalidação
documental, transporte ou cache. A reversão restaura a remoção por `translate`
na mesma função, sem migração de dados.


## Medição em Linux e limitação conhecida

- Linux x86_64 (builds `uv`), `tests/test_il2c_r3.py -k "test_classe_todos and lib"`: antes 52 s (3.11) e 61 s
  (3.12); depois 40 s (3.11) e 38 s (3.12). A razão 3.12/3.11 desse teste cai de 1,17 para 0,96. Microbenchmark da
  remoção isolada em ~732 mil caracteres: `translate` 21,3 / 36,0 / 35,3 / 9,6 ms (3.11 a 3.14); `re.sub` 9,3 a
  10,3 ms em todas.
- Limitação (auditoria D5, achado médio): cada conjunto distinto de combinantes compila um padrão; alternar mais
  conjuntos do que o cache de `re` comporta torna lotes de entradas curtas e variadas mais lentos que o `translate`.
  Não ocorre no uso atual (único chamador em produção: `challenge.py`, sobre corpos de resposta HTTP, com poucos
  conjuntos distintos). Se surgir chamador com milhares de textos curtos e variados, usar `translate` abaixo de um
  limiar de tamanho.
