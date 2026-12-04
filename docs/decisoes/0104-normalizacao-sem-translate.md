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
   A memoização do item 3 é outra mudança, registrada na emenda abaixo.

## Validação e limites

Medir a função completa sobre `camara_textos_atualizado_lc123.html` e o subconjunto
`test_il2c_r3.py -k "test_classe_todos and lib"` antes e depois em cada Python disponível.
Executar a regressão de equivalência, os testes existentes de normalização e desafio
e a catraca Ruff. Medições no notebook Windows não demonstram o ganho em Ubuntu:
a medição Ubuntu 3.11/3.12 e o parecer adversarial de Sol previstos por Fable
continuam necessários para o avanço do marco.

## O que não muda

No item 2, sem mudança de saída, critérios de `verified`, detecção de desafio, revalidação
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

## Emenda — Task 1.4, lote B, item 3: memoização textual

Exceção expressa de Fable, posterior ao item 2 medido acima. A implementação de
produção permanece restrita à normalização em `texto_resposta.py`; não memoiza
`_rebuild_from_db`, `_revalidar_camara`, seleção ou aprovação documental. A chave é
a própria `str`, comparada por igualdade, e o resultado é `str`. Colisões de hash
não substituem a comparação de igualdade. Não há persistência nem configuração
por ambiente; as strings ficam retidas até expulsão ou limpeza.

O LRU admite pares de custo até **24 MiB** e tem orçamento agregado de **192 MiB** (valores revistos na rodada 2 da auditoria: com a reserva conservadora, o custo de um corpo Latin-1 é cerca de nove vezes o tamanho real, e os limites de 8 e 64 MiB recusariam os corpos da Câmara, anulando o ganho; na amostra da Câmara o retido real ficou entre 36 e 54 MiB; no pior caso, com representações internas forçadas por extensão nativa, chega perto do teto de 192 MiB).
Cada par custa, para entrada e resultado, `sys.getsizeof(s) + 8 * len(s) + 8`: o tamanho
atual mais a reserva das representações UTF-8 e `wchar_t` (3.11) que o CPython pode criar depois
e reter no objeto; conta ambos mesmo quando compartilham identidade (redação após as rodadas 1 e 2
da auditoria D5; substitui a fórmula original só com `getsizeof`).
É o orçamento total das strings retidas, não limite de RSS: estruturas auxiliares
do `OrderedDict`, lock, contadores e temporários da transformação não entram nessa
soma. `maxsize` por quantidade de itens não seria suficiente. O orçamento permite
vários corpos oficiais de alguns MiB; a admissão impede que um único par ocupe
mais de 1/8 desse orçamento. Itens recusados ainda são normalizados e retornados.
Antes de admitir, expulsam-se tantos pares menos recentemente usados quanto for
necessário para que a soma caiba; uma recusa não expulsa entradas existentes.

Um lock protege consulta, cálculo, promoção LRU, admissão, expulsão, contabilidade,
limpeza e diagnóstico. Serializar também o cálculo evita admissão duplicada por
faltas concorrentes e torna a limpeza atômica. O diagnóstico
`_memo_normalizacao_estatisticas()` retorna cópia dos contadores de acertos,
faltas, admissões recusadas e expulsões, bytes, itens e limites, sem conteúdo.
`_memo_normalizacao_limpar()` descarta os pares e zera os contadores.

`tests/test_normalizar_para_busca_memo.py` confronta cache frio/quente e cálculo
sem cache, prova igualdade de chaves distintas, soma de bytes, limite inclusivo
de admissão, recusa sem expulsão, expulsão múltipla e ordem LRU, oito threads com
entradas iguais/diferentes e limpeza. Reutiliza as capturas reais e a montagem de
`Response` de `test_camara_legin`, aquecendo a normalização antes de recusar corpo
adulterado, status 403, instante inválido e desafio WAF com hash recalculado.

O item é entregue sem commit, para revisão e commit separado pelo supervisor.
O gate original de Fable (queda de call de pelo menos 15% em Ubuntu 3.11 e 3.12)
e o parecer adversarial de Sol continuam necessários ao avanço do marco;
medição local no notebook Windows não os substitui.

### Medição local do item 3 — 04/12/2026

Windows, CPython 3.12.14 do venv `C:\dev\tmp\140\1.2-work\venv3.12`,
mesmo worktree `C:\dev\fv14-ci-b`, base `10efddca97d3a5b6b86355b650410f13b89cb4ac`
(já com `re.sub`). Três processos novos por condição, em sequência, sem outra
suíte lançada pelo executor durante a medição. Comando em ambas as condições:

```text
python -X utf8 -m pytest tests/test_il2c_r3.py -k "test_classe_todos and lib" -q -p no:cacheprovider --durations=3
```

`PYTHONPATH` apontou ao worktree em ambas as condições, pois o venv não tinha
o pacote instalado para o parser filho (`-P`). As três tentativas iniciais sem
esse ajuste falharam no setup (`falha_parser_camara`, pacote não importável)
e foram excluídas da comparação. Nenhum teste ou isolamento foi alterado.
Na condição posterior, `PYTEST_PLUGINS=memo_stats` carregou somente o hook
`pytest_terminal_summary` de `%TEMP%\fv14-memo-item3\memo_stats.py`, fora do
repositório, para imprimir o diagnóstico ao final. Não há hook de medição no produto.

| repetição | antes: call (s) | depois: call (s) |
|---|---:|---:|
| 1 | 109,80 | 92,58 |
| 2 | 125,67 | 95,33 |
| 3 | 124,24 | 88,67 |
| mediana | 124,24 | 92,58 |

Os seis processos passaram (um teste, 110 desmarcados em cada). Queda da mediana:
**25,48%**, acima dos 15% pedidos para esta avaliação local. Setup anterior:
30,60 / 15,97 / 18,82 s; posterior: 15,59 / 14,56 / 15,51 s. Setup não entra
no critério. Há variação de carga no notebook; não se extrapola o ganho ao CI.

Estatísticas idênticas ao fim de cada processo posterior (incluem setup e call
do processo pytest, não caches próprios dos parsers filhos): **5.561 acertos,
27 faltas, 99,5168% de acertos, 27 pares, 16.046.114 bytes contabilizados,
zero recusas, zero expulsões**. Os testes com orçamento reduzido exercitam
explicitamente os caminhos de recusa e expulsão que esse conjunto não exige.
Mantém-se a implementação para revisão do supervisor pelo ganho local medido;
Ubuntu 3.11/3.12 e auditoria independente permanecem pendentes.

### Validação executada do item 3

Python 3.12.14, `-X utf8 -m pytest -q -p no:cacheprovider`, nos arquivos:
`test_normalizar_para_busca_memo.py`, `test_normalizar_para_busca_equivalencia.py`,
`test_texto_resposta_0099.py`, `test_challenge.py`, `test_fix15_charset.py`,
`test_fix10_amostra_desafio.py`, `test_categorias_indisponibilidade.py`,
`test_camara_legin.py`, `test_il3c_desempenho_releitura.py` e `test_il3c_r2.py`.
Resultado: **823 passed, 1 failed, 395,83 s**. Os 15 casos do novo arquivo passaram,
assim como as regressões de desafio, Câmara e releitura.

A única falha foi `test_texto_resposta_0099.py::test_http_planalto_lsa_sem_declaracao`,
com `ACL_ASSISTIDA_SetFileSecurityW_WINERROR_5` na captura por navegador do Planalto.
O mesmo teste isolado falhou com o mesmo erro ao substituir, antes dos imports dos
consumidores, `normalizar_para_busca` por `_normalizar_sem_memo` em memória.
Portanto a falha foi reproduzida sem cache; não se declara a suíte integralmente
verde nem se altera esse caminho fora do escopo.

`python -X utf8 scripts/ruff_catraca.py`: **exit 0**, com o Python disponível
(o venv de medição não contém Ruff). `git diff --check`: sem erros. Os três
arquivos alterados foram decodificados estritamente como UTF-8 e conferidos sem BOM.

### Correção da auditoria D5 do item 3 (r1)

- Só `str` exata entra no cache; subclasse (que pode redefinir `casefold`, `__hash__` ou `__eq__`) vai direto à
  transformação, fora do lock, e não contamina nem é contaminada.
- O custo debitado por par é conservador (rodada 2: 8 bytes por caractere e 8 de terminadores, cobrindo
  UTF-8 e `wchar_t` do 3.11): representações que o CPython pode criar depois da admissão; conta os dois mesmo
  quando são o mesmo objeto. O custo fica guardado com o item e é devolvido exatamente na expulsão, de modo que o
  contador não fica negativo nem subestima o retido.
- Medição em Linux (container x86_64), `il2c_r3 -k "test_classe_todos and lib"`, tempo de `call`: só item 2,
  34,4 s (3.11) e 33,4 s (3.12); com o item 3, 20,7 s e 21,1 s (queda de 40% e 37%, acima do critério de 15%).

