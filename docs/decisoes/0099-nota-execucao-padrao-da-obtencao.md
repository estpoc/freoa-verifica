# 0099 - Nota de execução: o padrão da fonte é atributo da obtenção (issue #73)

Data: 03/12/2026. Origem: relato de terceiro no issue #73, reproduzido na 1.4.0a12 (`9e297ed`).

## Defeitos

1. `<meta>` com `charset` declarado e rótulo desconhecido era descartado pelo prescan e a página caía no padrão
   windows-1252, contra a condição (c) da decisão; texto errado podia chegar a `verified`.
2. O padrão era deduzido do `source_id` em toda leitura (recibo, releitura, exibição, materializador, conector), e não
   só na captura nova (decisão, itens 1 e 5): bytes antigos sem recibo 0099 eram relidos pelo padrão sem conferência e
   sem declarar a origem; `PlanaltoConnector.parse` lia pelo padrão qualquer `Response`.
3. A fachada (`indexar_obra` → `populate_from_parsed`) descartava o `Response` real e gravava recibo genérico: a
   resposta do navegador da 0098 perdia procedência, modalidade e recibo. A dedução pelo `source_id` mascarava a perda.
4. Menores: mescla de snapshot sem comparar a decisão de interpretação; registro de tentativa assistida sem chamada ao
   transporte; `listar_fontes` anunciando sessão assistida disponível sem terminal.

## Execução

- `Response.padrao_da_fonte` carrega a fonte do padrão. Nasce no `fetch` do Planalto (HTTP e navegador, inclusive
  acerto de cache da guarda), na admissão da sessão assistida 0089 e na releitura de captura cujo recibo gravado tem
  origem `padrao_da_fonte_whatwg` (também sob procedência `snapshot`). Nenhuma leitura deduz o padrão do `source_id`.
  A releitura conferida da 0065 (`legado_padrao_da_fonte_conferido`) e a exceção da 0091 não mudam.
- `indexar_obra`/`populate_from_parsed` aceitam `resposta=`: corpo, sha256, URL final, instante e Content-Type são
  conferidos antes de qualquer escrita, e a captura é gravada a partir do próprio `Response`. Fachada e semente passam
  a resposta; a Câmara mantém o caminho próprio. Sem `resposta`, página do Planalto não declarada e inválida em UTF-8 é
  recusada (`interpretacao_indisponivel`).
- Recibo 0098: `sha256` conferido contra o corpo na gravação, na exibição e na importação de snapshot; reindexar a
  mesma obtenção, com recibo idêntico, é idempotente; outra obtenção continua em conflito.
- Exibição de captura com recibo 0099 exige que a releitura reproduza codec e origem; senão
  `indisponivel / interpretacao_divergente`.
- Declaração efetiva em `<meta>` (atributo `charset` não vazio, ou `content` com `charset=` sob pragma
  `http-equiv=content-type`), qualquer que seja o rótulo e a ordem dos atributos, impede o padrão:
  `charset_declarado_desconhecido`. Vale também para a releitura legada conferida.
- Mescla de snapshot: `codificacao` e `origem_da_codificacao` integram o recibo comparado. Tentativa assistida só se
  registra depois de chamada real ao transporte. `sessao_assistida` vale `requer_terminal` quando a conferência de
  terminal da abertura recusa; `assistido.habilitado` continua a indicar o perfil.

## Decisões por delegação

O titular delegou ao Fable as decisões humanas deste ciclo (03/12/2026): D1 recusar rótulo declarado e desconhecido;
D2 manter a recusa do caso inverso na mescla (modalidade nula no pacote); D3 `requer_terminal`; D4 só o #73 nesta
release, #67 em ciclo próprio em seguida; D5 reutilizar o snapshot da 1.4.0a12 só se a releitura de cópia do home real
com este código não alterar nenhum derivado (por hash), com o resultado registrado na release.

## Efeito sobre acervos instalados

Captura legada com Content-Type `text/html` em `headers_json`, recibo sem decisão e derivado gravado pela 1.4.0a11 ou
1.4.0a12 com origem `padrao_da_fonte_whatwg` volta a `interpretacao_indisponivel`, como na 1.4.0a10. O snapshot
oficial e o home do titular não têm captura nessa situação (conferido na releitura registrada na release).
