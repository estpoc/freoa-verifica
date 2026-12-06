# XXXX - normas.leg.br: rota de enumeração não declarada nos scripts alcançáveis (Task 3.2b, BLOQUEADO)

06/12/2026. Sonda de fonte (pesquisador), sem alteração de código nem de catálogo.

## 1. Regra da sonda (S1 a S6)

- S1. Nenhuma requisição a `legis.senado.leg.br` (nem ao robots), LexML, Planalto ou DOU. `FONTES_BARRADAS` não muda.
- S2. Toda requisição pelo instrumento (`scripts/capturar_fixture.py --fonte-sonda normas_leg --sonda`), UA do projeto,
  depois de ler o `robots.txt` do host na sessão.
- S3. Rota só é admitida se declarada no cliente oficial servido pelo host (os dois scripts catalogados ou o documento
  raiz e os scripts que ele referencia). Rota de terceiros ou de memória não é admitida nem sondada.
- S4. Ampliação do catálogo limitada ao documento raiz, aos scripts por ele referenciados e ao caminho exato da rota
  declarada.
- S5. Teto de 12 requisições, intervalo mínimo de 5 s; resposta inesperada para a sonda e vira BLOQUEADO.
- S6. Fixture real nunca é editada.

## 2. Requisições (3 de 12; intervalo de 6 s entre elas)

| # | URL | Resultado |
|---|---|---|
| 1 | `/robots.txt` | 200 `text/plain`, 25 bytes, sha256 `1cbdbc6504be7abe1267d01d7f565bfcfe5851ba3f6a3754d1d61c8f8a2c6aa3`: `User-agent: *` / `Allow: /`. Nada proibido. |
| 2 | `/main.9e54abd8eff4fac4.js` | **404** (`unavailable(http_404)`). O nome catalogado em 14/11/2026 não existe mais. |
| 3 | `/987.9451176cf8cb4e12.js` | 200 `text/javascript`, 879 862 bytes, sha256 `b04f0e8b48bce6635e570de4f52bb3a8af58bf70c4162ed6b237f92324039324`, `last-modified` 18/11/2026. |

Parada na requisição 2 por resposta inesperada (S5). Nenhuma repetição.

## 3. O que o script 987 declara (trecho literal; sha256 acima)

Todas as chamadas HTTP do script, enumeradas por busca de `http.get(` e `http.post(`:

- `apiPrefix=ha.c.publicApiUrl+"normas?urn="` e `` http.get(`${this.apiPrefix+e}&&tipo_documento=${t}`) ``
- `http.get(ha.c.publicApiUrl+"metadados/simples?urn="+t)`
- `http.get(ha.c.publicApiUrl+"organizations")`
- `http.post(ha.c.publicApiUrl+"comparator/word-diff",...)`
- reescrita `e.replace("/api/binario/","/api/public/binario/")`

Nenhuma rota de pesquisa ou listagem por espécie, nenhum campo de total, nenhuma paginação. `metadados/simples?urn=`
é por URN já conhecida (não enumera) e `organizations` lista órgãos, não normas. Estas duas últimas não foram sondadas
(S3 admite a rota declarada, mas nenhuma delas atende ao objetivo da task; S4 só amplia para a rota de enumeração).

## 4. Por que não se foi adiante

O script que deveria conter a rota de pesquisa (o `main`, que declara `publicApiUrl`, ou um chunk carregado sob
demanda) não é alcançável: o nome do `main` mudou. S3 manda recorrer ao documento raiz `https://normas.leg.br/`
para descobrir os nomes novos, mas o instrumento não o admite: `FonteSonda` recusa o caminho `/` (validação em
`sondas.py`, `p == "/"`) e `connectors/normas_leg.admitir` só aceita robots, `/api/public/normas`, binário e os dois
nomes fixos de script. Ampliar isso exigiria alterar `connectors/normas_leg.py` e a validação do catálogo, ambos
vedados por esta task (e S4 não cobre mudança de validador). Nenhum meio fora do instrumento foi usado (S2).

## 5. Decisão

1. Estado: **BLOQUEADO**. Não há rota de enumeração com total e paginação provada pelo cliente oficial.
2. Catálogo `normas_leg` e docs/FONTES.md inalterados. Nenhuma fixture nova no manifesto: a captura do script (879 KB)
   e a da requisição 404 ficaram como sonda fora do repositório (`C:\dev\tmp\140\s32b`), que o instrumento não
   registra no manifesto; hashes acima.
3. Para retomar (decisão do Fable): autorizar ajuste de `connectors/normas_leg.admitir` e do validador do catálogo
   para admitir o documento raiz exato `/` e os scripts que ele referenciar (S3/S4), com teste de regressão; depois
   1 requisição ao raiz e 1 a 3 aos scripts referenciados, ainda dentro do teto (9 restantes). Alternativas da D10:
   sessão assistida, pedido ao órgão ou revisão da D10.
