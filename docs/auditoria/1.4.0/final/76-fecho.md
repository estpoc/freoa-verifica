# Task 76f — rodada 3: referência divergente sem obra resolvível

Data: 16/12/2026. Ramo: `feat/140-t76fr3`. Decisão aplicada: Fable t76fimf,
prevalente sobre t76guardaf. Implementação e validação do executor; não substitui
o parecer D5 independente. Sem commit, push, merge ou publicação.

## Alteração e limites de escopo

No `except _ReferenciaDivergente`, `_finalizar` recebe `cite=None` e
`citation=None`. A variante de conferência recebe `_bloco_conferencia(cite)`
com confronto e evidência disponíveis nulos. Identidade permanece
`unknown / REFERENCIA_DIVERGENTE`; texto e temporal permanecem
`not_assessed / REFERENCIA_DIVERGENTE`, sem captura, inclusive no recibo.

Contra `origin/main`, `service.py` tem três trechos, 16 linhas acrescentadas
e nenhuma removida. Os corpos de `_finalizar`, `_bloco_conferencia` e
`_requer_conferencia` foram comparados por AST e permanecem iguais à main.
Classe, guarda, resolução, trava e comparação não foram alteradas nesta rodada.
`citation.py` está intacto contra HEAD; contra main conserva apenas as três
linhas restritivas autorizadas. Contratos, adaptadores, testes protegidos,
fixtures, gerador do corpus e CHANGELOG não foram editados.

O comparador ganhou somente a funcionalidade `--admitidas`: classificação
M/N, conjunto de índices derivado do corpus, distribuição exata e direção
restritiva. Todas as diferenças permanecem listadas; não há exit 0 com
diferenças. Casos fora do predicado recebem `nao_classificada` e exit 1.

## Bases e reprodução

- HEAD/base desta rodada: `5095fbb5fbd0916f723be975c4e2c8963dd22686`.
- `origin/main`: `69abd99f6b2816d1c5798297701af65e4b3a7fa0`.
- Histórico: `931c241b24722094ec809db2f648a01cca989502` (`12e3d8f^1`)
  para `12e3d8f2cc3373cb341d7794b2d9d3b3c4b1b623`.
- Cabeça validada: HEAD mais o delta não commitado, identificado em
  `.venv/saida_orq/snapshot-final.json`.
- Árvores exportadas por `git archive --format=tar -o <arquivo> <ref>`;
  na cabeça exportada, sobreposto apenas `freoa_verifica/service.py` final.
  Caminhos e referências: `.venv/saida_orq/arvores.json`.

As árvores e todos os temporários ficaram em `.venv/saida_orq`, ignorada pelo
git, conforme a pasta de saídas das regras comuns. Isso substitui os caminhos
de estado e temporário externos citados nas rodadas anteriores. Cada worker
usa home próprio, modo offline e bloqueio de sockets; nenhum home real foi usado.

```powershell
.venv\Scripts\python.exe -X utf8 -m pytest tests/test_issue76_fecho.py tests/test_issue76_referencia_interna.py tests/test_issue76_corpus.py -q -p no:cacheprovider -n 4 --basetemp .venv/saida_orq/revalidacao --junitxml .venv/saida_orq/revalidacao.xml
.venv\Scripts\python.exe -X utf8 -m pytest tests/test_c2_situacao.py tests/test_citation.py tests/test_verify.py tests/test_cli.py tests/test_mcp.py tests/test_rest.py tests/contrato tests/test_citacao_lista_caminho_selecionado.py tests/test_r7.py -q -p no:cacheprovider -n 4 --basetemp .venv/saida_orq/consumidores-revalidacao --junitxml=.venv/saida_orq/consumidores-revalidacao.xml
.venv\Scripts\python.exe -X utf8 -m pytest tests/test_garantias_estruturais.py -q -p no:cacheprovider --junitxml=.venv/saida_orq/garantias-revalidacao.xml
.venv\Scripts\python.exe -X utf8 scripts/ruff_catraca.py
.venv\Scripts\python.exe -X utf8 -m ruff check scripts/comparar_verificar_texto.py tests/test_issue76_fecho.py
git diff --check
```

A busca `rg -l 'verificar_texto|verificacao.*citation' tests -g '*.py'`
selecionou consumidores; acrescentaram-se citation, verify, REST e situação C2.
O argv amplo de 45 arquivos está em `consumidores-comando.json`, mas sua execução ficou sem resultado terminal: inconclusiva, não contabilizada como aprovação. A execução dirigida acima terminou nos 12 arquivos de consumidores, com 811 passes; contagens por arquivo em `consumidores-revalidacao-resumo.json`. Os demais consumidores desse levantamento não têm execução integral concluída nesta rodada; ficam declarados NOT RUN, além da suíte inteira reservada ao CI.

## Corpus, cobertura e invariantes

Corpus sintético determinístico, semente 76, 4.756 textos únicos. SHA-256:
`084292cf5c2f40d73d8ac41ddde97c89afd91103b1ef31c6b9c05431b8edc8ac`.

| Cenário | Textos | Referências com obra | identity verified | Disparos da guarda |
|---|---:|---:|---:|---:|
| A, vazio | 4.756 | 5.383 | 0 | 0 |
| B, capturas reais LSA/RCVM | 4.756 | 5.383 | 2.208 | 0 |
| C, B com data 2026-12-01 | 4.756 | 5.383 | 2.208 | 0 |

C usa o fallback com data: a fachada não expõe gate de apelidos. I1a, I1b e I3
passaram integralmente. O harness continua rejeitando citações vazias,
confirmação sem resolução e confirmação sem captura. Nenhuma asserção antiga
foi removida ou enfraquecida; a temporal divergente foi endurecida para
`not_assessed / REFERENCIA_DIVERGENTE`.

O integral permanece sob `repositorio`; a amostra padrão tem 512 textos por
cenário. Nesta execução concorrente, os integrais demoraram A 51,91 s,
B 269,05 s e C 312,16 s. O limite de 180 s continua excedido; não se afirma
ganho de desempenho com base nesses tempos sob concorrência.

## Testes primeiro e mutação

- Antes da correção de produto: 41 falhas no conjunto novo. Os casos de
  situação, somente leitura e AST detectaram a citação resolvível entregue
  ao finalizador. O plantio dos três casos de citação única foi corrigido
  depois: texto completo e raw precisam ser diferentes para não adulterar
  também a extração isolada.
- Antes de `--admitidas`: 9 falhas pela opção inexistente e 1 controle aprovado
  sem a opção. Depois, os quatorze controles incluem distribuição exata, falta,
  excesso, inversão, verified, folha extra em M, índice errado, segunda entrada
  marca adicional, ausência de verificação e identidade interna inconsistente, além de marcas proibidas nos espelhos de conferência M/N.
  Os dois últimos tiveram prova vermelha própria (exit 3 indevido) antes do
  endurecimento que exige dimensões presentes e identidade consistente.
- Em cópia isolada da cabeça, trocou-se só o segundo argumento de `_finalizar`
  de `None` para `cite`. Resultado final: **42 falhas esperadas**, zero passes.
  A versão correta passou os mesmos cenários. Evidência: `mutante-final.xml`
  e `mutante-final.log`.
- A mutação inicial permitiu seis casos históricos com saída aparentemente
  correta, apesar de resolução indevida. Os testes foram endurecidos para
  observar resolução durante a finalização da divergente; os seis passaram
  a detectar a mutação. Os testes de citação única proíbem também consulta
  ao resolver, à situação e à promoção.
- As regressões finais cobrem revogada/cancelada, exata/provável, sem data,
  data atual e histórica por Python, MCP e REST; vizinhas idênticas, recibo
  íntegro sem captura, conferência sem confronto, série única sem promoção,
  `preferir_outro_referente`, somente leitura e AST do argumento/campo nulos.
- A comparação inicialmente presumida entre recibo e resposta pública foi
  ajustada ao contrato real: o recibo armazena resumo das dimensões. O teste
  exige os mesmos estados e motivos, integridade e ausência de captura.
- `WorkKey.year` representa ano ausente por `0`, não `None`. O predicado e
  os dados sintéticos do comparador foram alinhados a essa representação,
  sem ampliar classe, contagem ou conjunto de índices. A execução preliminar
  com essa suposição incorreta não é a execução de aceite.

## Diferenciais integrais

```powershell
.venv\Scripts\python.exe -X utf8 scripts/comparar_verificar_texto.py --base .venv/saida_orq/arvores/antes --cabeca .venv/saida_orq/arvores/depois --saida .venv/saida_orq/diff-historico
.venv\Scripts\python.exe -X utf8 scripts/comparar_verificar_texto.py --base .venv/saida_orq/arvores/main --cabeca .venv/saida_orq/arvores/cabeca --saida .venv/saida_orq/diff-revalidacao --admitidas; exit $LASTEXITCODE
.venv\Scripts\python.exe -X utf8 scripts/comparar_verificar_texto.py --base .venv/saida_orq/arvores/main --cabeca .venv/saida_orq/arvores/cabeca --saida .venv/saida_orq/diff-main-estrito
```

Cada lado executa 14.268 chamadas. Os arquivos `*-exec.json` registram argv,
exit e tempo; cada diretório contém os JSONL completos e `resultado.json`.

| Comparação | Diferenças | Exit |
|---|---:|---:|
| `12e3d8f^1` → `12e3d8f` | 0 | 0 |
| `origin/main` → cabeça, sem opção | 288 | 1 |
| `origin/main` → cabeça, `--admitidas` | 288 | 3 |

A distribuição é exatamente A/M=96, B/N=96 e C/N=96, nos mesmos 96 índices.
Os demais 4.660 textos por cenário são iguais. Não mudou a contagem de
confirmações. A igualdade das listagens, removendo somente a chave `classe`,
foi conferida integralmente, não apenas por amostra. Evidência:
`resumo-diferenciais.json`.

## Validação final

| Execução | Resultado | Tempo |
|---|---:|---:|
| Fecho, corpus integral/amostra e referência interna, `revalidacao.xml` | 109 passed | 766,56 s |
| Consumidores dirigidos, `consumidores-revalidacao.xml` | 811 passed | 335,96 s |
| Garantias estruturais separadas, `garantias-revalidacao.xml` | 7 passed | 37,41 s |
| Mutação `None` → `cite`, `mutante-final.xml` | 42 falhas esperadas | 150,95 s |

Os 109 incluem 81 testes de fecho/comparador, os 18 testes de referência interna sem edição e os 10 testes do corpus, incluindo os três integrais e as três mutações do harness. As três execuções finais totalizam 927 passes, zero falhas e zero skips. Tempos medidos sob concorrência; não constituem benchmark.
Ruff, catraca e `git diff --check`: exit 0, registrados em `checks-finais.json`.

## Pendências e limites

Nenhuma nova decisão de regra é solicitada ao Fable: aplica-se t76fimf.
Permanece a pendência para 1.4.1 de `CC` lido como inciso romano, e a recusa
em excesso aceita para alínea real escrita como `a do art. N` sem “alínea”.
Zero disparos no corpus sintético não prova zero em texto real.

Suíte inteira do repositório: **NOT RUN**, reservada ao CI. D5 independente:
pendente do auditor; estes resultados são validação do executor.

## Conferência terminal de 16/12/2026

A reexecução integral produziu 14.268 linhas em cada lado e exatamente 288 diferenças no comparador final, em `diff-revalidacao/resultado.json`. A listagem completa coincide com `diff-main-estrito/resultado.json`, retirando somente a chave classe. A classificação é A/M=96, B/N=96 e C/N=96. Hash do serviço exportado igual ao serviço testado: `71ee2c06d57adaec1531985b6ad47b43c46f67eefb10d4de7ed6727f9faa2782`.

Detalhe do ambiente: o invólucro PowerShell reduz a 1 o exit não zero de um executável quando não se usa `exit $LASTEXITCODE`. Isso foi reproduzido com `python -c "raise SystemExit(3)"`: wrapper 1; com propagação explícita, 3. A execução integral retornou a distribuição esperada e wrapper 1. Para confirmar o código nativo sem repetir a geração, `conferir_exit.py` reexecutou somente a comparação/classificação dos mesmos JSONL integrais, verificando 14.268 linhas por lado: **NATIVE_EXIT=3**, propagado como exit 3. Esse helper substitui somente a chamada de geração já concluída; não substitui a comparação nem a classificação. A execução histórica e a estrita anteriores mantêm seus registros próprios de exit 0 e 1.

As três entregas estão em `.venv/saida_orq/commit.txt`, `pr_corpo.md` (Closes #76) e `relatorio.md`. Nenhum commit/push foi feito. Os resultados não substituem o D5 independente.
