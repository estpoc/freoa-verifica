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
- S6. Fixture real nunca é editada. Tudo o que for capturado consta do manifesto com proveniência.

## 2. Requisições (3 de 12; intervalos de 14,59 s e 8,18 s, conforme os recibos)

| # | URL | Resultado |
|---|---|---|
| 1 | `/robots.txt` | 200 `text/plain`, 25 bytes, sha256 `1cbdbc6504be7abe1267d01d7f565bfcfe5851ba3f6a3754d1d61c8f8a2c6aa3`: `User-agent: *` / `Allow: /`. Nada proibido. |
| 2 | `/main.9e54abd8eff4fac4.js` | **404** (`unavailable(http_404)`), sem corpo; recibo `js_main.captura.json`, sha256 `1ab655bdf8361521a225438d929938b917310fa5f78f8230fd513d7667f7d0bf`. O 404 mostra que o nome catalogado não responde; não prova se o script foi renomeado ou removido. |
| 3 | `/987.9451176cf8cb4e12.js` | 200 `text/javascript`, 879 862 bytes, sha256 `b04f0e8b48bce6635e570de4f52bb3a8af58bf70c4162ed6b237f92324039324`, `last-modified` 18/11/2026. |

Depois do 404 da requisição 2 fez-se a requisição 3, a outro script catalogado (S3 admite os dois nomes); não houve repetição da URL que falhou. Parada na requisição 3, por não haver rota de enumeração nos scripts alcançáveis. O recibo 3 é de 12:04:10Z, o 2 de 12:04:02Z e o 1 de 12:03:47Z.

A requisição 2 não gerou corpo e por isso não vira fixture; consta aqui pelo hash do recibo. Robots e script 987 constam do manifesto (seção 5).

## 3. O que o script 987 declara (trecho literal; sha256 acima)

Todas as chamadas HTTP do script, enumeradas por busca de `http.get(` e `http.post(` (5 ocorrências):

- `apiPrefix=ha.c.publicApiUrl+"normas?urn="` e `` http.get(`${this.apiPrefix+e}&&tipo_documento=${t}`) ``
- `http.get(ha.c.publicApiUrl+"metadados/simples?urn="+t)`
- `http.get(ha.c.publicApiUrl+"organizations")`
- `http.post(ha.c.publicApiUrl+"comparator/word-diff",...)`
- reescrita `e.replace("/api/binario/","/api/public/binario/")`
- `http.get(e,{responseType:"text"})` em `fetchAndProcessText(e,t=!1)`: lê como texto o endereço do binário, depois da reescrita acima (`loadBinarioDeNorma`); não é rota de pesquisa.

Nenhuma rota de pesquisa ou listagem por espécie, nenhum campo de total, nenhuma paginação. `metadados/simples?urn=`
é por URN já conhecida (não enumera) e `organizations` lista órgãos, não normas. Estas duas últimas não foram sondadas
(S3 admite a rota declarada, mas nenhuma delas atende ao objetivo da task; S4 só amplia para a rota de enumeração).

## 4. Por que não se foi adiante

O script que deveria conter a rota de pesquisa (o `main`, que declara `publicApiUrl`, ou um chunk carregado sob
demanda) não é alcançável pelos nomes catalogados: o `main` respondeu 404, e não se sabe se foi renomeado ou removido. S3 manda recorrer ao documento raiz `https://normas.leg.br/`
para descobrir os nomes novos, mas o instrumento não o admite: `FonteSonda` recusa o caminho `/` (validação em
`sondas.py`, `p == "/"`) e `connectors/normas_leg.admitir` só aceita robots, `/api/public/normas`, binário e os dois
nomes fixos de script. Ampliar isso exigiria alterar `connectors/normas_leg.py` e a validação do catálogo, ambos
vedados por esta task (e S4 não cobre mudança de validador). Nenhum meio fora do instrumento foi usado (S2).

## 5. Decisão

1. Estado: **BLOQUEADO**. Não há rota de enumeração com total e paginação provada pelo cliente oficial.
2. Catálogo `normas_leg` e docs/FONTES.md inalterados. Robots e script 987 foram incorporados ao manifesto, sem nova
   requisição, por `scripts/capturar_fixture.py --importar-offline` (que passou a aceitar recibo de sonda `normas_leg`,
   só robots e os dois scripts catalogados, com teste em `tests/test_normas_leg_sonda_importacao.py`):
   `normas_leg_sonda_robots_r1` (sha256 `1cbdbc65...c6aa3`) e `normas_leg_sonda_script_987` (sha256 `b04f0e8b...39324`),
   cada um com o recibo original e seu hash. A requisição 404 não tem corpo e fica documentada só pelo hash do recibo.
3. Para retomar (decisão do Fable): autorizar ajuste de `connectors/normas_leg.admitir` e do validador do catálogo
   para admitir o documento raiz exato `/` e os scripts que ele referenciar (S3/S4), com teste de regressão; depois
   1 requisição ao raiz e 1 a 3 aos scripts referenciados, ainda dentro do teto (9 restantes). Alternativas da D10:
   sessão assistida, pedido ao órgão ou revisão da D10.
