# 0099 - Codificação padrão da fonte em captura nova do Planalto

Status: **proposta do supervisor, 30/11/2026; depende de aprovação do titular para ativar.** A implementação entra
no ramo da 0098, que já nasce desligada por padrão; nenhum home passa a usá-la sem a opção ligada.

## Problema

O ensaio real da rota da 0098 (30/11) capturou `l6404consol.htm` em www.planalto.gov.br com 200 e corpo íntegro
(757.607 bytes) e recusou a captura com `INTERPRETACAO_ASSISTIDA_INVALIDA`. A página é FrontPage 6.0, servida com
`Content-Type: text/html` sem `charset`, sem BOM e sem `<meta charset>`; os bytes são windows-1252 e não são UTF-8
válido. A interpretação única (0061 a 0064) termina em UTF-8 estrito quando nada é declarado; a 0065, emenda, só
admite o padrão da fonte (`{"planalto": "windows-1252"}`) em captura **legada** e **sob conferência** com o modelo já
persistido, e recusa expressamente a captura sem modelo anterior.

O defeito não é da rota de navegador: a captura HTTP de 1.4.x recusaria a mesma página pelo mesmo motivo. Ficou
oculto porque o firewall derruba o UA do transporte e o home só tem capturas do Planalto de 18/10 (legadas). Sem
esta decisão, nenhuma captura nova da maior parte do acervo do Planalto (páginas antigas sem declaração) é legível.

## Fundamento

1. O padrão de codificação do HTML (WHATWG, *encoding sniffing algorithm*) manda, na falta de declaração no
   transporte, BOM e prescan, usar o padrão definido pela implementação conforme a localidade; para a localidade
   portuguesa, o padrão é windows-1252. É o que o navegador faz com essa página.
2. A tabela por fonte já existe e já foi auditada (0065, emenda). A objeção da 0065 à captura nova era a falta de
   prova; a prova aqui é a regra do próprio formato, restrita ao único caso em que ela se aplica.
3. windows-1252 decodifica qualquer sequência de bytes (com o tratador `fv_whatwg_c1` para os indefinidos): o risco
   não é erro de decodificação, é ler errado um documento em outra codificação não declarada. Esse risco existe só
   se o Planalto servir UTF-8 inválido ou outra codificação sem declaração, o que a condição 3 abaixo exclui em parte
   e a origem declarada torna visível.

## Decisão

1. Em captura nova (HTTP ou navegador), `interpretar` admite a codificação da tabela `CODIFICACAO_LEGADA_POR_FONTE`
   (renomeada, com alias, para `CODIFICACAO_PADRAO_POR_FONTE`) quando, cumulativamente: (a) a fonte da captura tem
   entrada na tabela; (b) o Content-Type é `text/html` sem `charset`; (c) não há BOM, `<meta>` no prescan nem
   declaração XML; (d) o corpo não é UTF-8 válido. Fora disso, nada muda.
2. Origem da interpretação: `padrao_da_fonte_whatwg` (distinta de `legado_padrao_da_fonte_conferido`), registrada no
   recibo, no derivado e em `proveniencia.interpretacao` de toda resposta que dependa da captura.
3. `verified` continua possível: a interpretação é determinística e reproduzível pela regra do formato. A origem
   aparece na resposta para que o leitor saiba que a codificação não veio declarada.
4. A fonte é informada por quem chama (conector), nunca inferida do conteúdo; a tabela muda só por decisão.
5. A emenda da 0065 continua valendo para capturas legadas; a releitura conferida tem precedência quando houver
   modelo anterior.

## Pendências

Aprovação do titular; testes de regressão (página real da LSA, fixture existente; corpo UTF-8 válido sem declaração
continua UTF-8; `charset` declarado continua prevalecendo; fonte sem entrada continua recusada); auditoria
independente; ensaio real da rota da 0098 com a LSA.
