# Numeração das 36 decisões da 1.4.0

Critério: data de autoria do commit que criou o arquivo; empate, ordem alfabética. A tabela é a da decisão do Fable
(atualizada em 16/12/2026 com 0149 a 0151). Só o número mudou; nenhum conteúdo normativo.

| Nº | Nome (antes `XXXX-<nome>.md`) |
|---|---|
| 0113 | indice-federal |
| 0114 | planalto-texto-alheio-restritivo |
| 0115 | escopos-e-numeros-no-normalizador-lexml |
| 0116 | orcamento-planalto-dia-civil-e-marcador |
| 0117 | sinais-e-rodizio |
| 0118 | sinais-rodizio-bateria |
| 0119 | catalogo-cvm-conferido-e-mudanca-por-hash |
| 0120 | normas-leg-rota-de-enumeracao |
| 0121 | bcb-soma-das-paginas-e-normas-vinculadas |
| 0122 | anotacao-editorial-fora-do-texto-servido |
| 0123 | registro-mcp-claude-code |
| 0124 | nota-de-revogacao-cabecalho-planalto |
| 0125 | vigencia-tipada-mapeamentos |
| 0126 | relatorio-da-semana-d2 |
| 0127 | stj-integras-leitura-por-epoca |
| 0128 | epigrafe-propria |
| 0129 | oficio-epigrafe-completa |
| 0130 | stf-api-janela-de-data |
| 0131 | nucleo-semeado-por-normas-leg |
| 0132 | portao-unico |
| 0133 | guia-de-contribuicao-externa |
| 0134 | planalto-ressalva-entre-parenteses |
| 0135 | listagem-html-portal-stj |
| 0136 | referencia-interna-de-verificar-citacao |
| 0137 | protocolo-de-medicao-da-porta-l |
| 0138 | escopo-final-1.4.0 |
| 0139 | planalto-indices-como-enumeracao |
| 0140 | criterio-de-adocao-da-dupla-leitura |
| 0141 | carga-retomavel |
| 0142 | modelo-persistido-epigrafe |
| 0143 | comentario-html-fora-do-texto |
| 0144 | planalto-0098-na-carga |
| 0145 | coleta-por-concordancia |
| 0149 | teto-efetivo-da-rota-0098 |
| 0150 | orientacao-no-401-do-datajud |
| 0151 | contagem-larga-da-unicidade |

Reservas não usadas: 0101, 0105, 0107 a 0111. As 0146, 0147 e 0148 já entraram numeradas por outras tasks.

## Pendente para depois da tag (`freoa_verifica/service.py`, intocado)

Localize pelo texto; as linhas se deslocam.

- `# XXXX / 3.5az: o título legado pode ser uma remissão, não a epígrafe.` (linha 1078 na `main`): trocar por **0142** (modelo persistido anterior à epígrafe própria, Task 3.5az).
- `# XXXX: última atribuição antes do recibo, após situação, identidade e D4.` (linha 3240): trocar por **0145** (coleta por concordância: o cotejo relê só o blob local e só veta). Identificação por leitura do código; o supervisor confirma.
- Fora do escopo da regra 5, mas também com `XXXX` (vieram da task unic): `L menos S (XXXX)` e `# XXXX: a data só individualiza...` (linhas 3511 e 3557): **0151** (contagem larga da unicidade).

## Linhas do `CHANGELOG.md` a trocar (supervisor)

- Linha 10, Planalto ressalva entre parênteses (#103): **0134**.
- Linha 14, recibos de `/api/` do STJ: **0135**.
- Linha 22, listagem dos conjuntos pelo HTML do portal STJ: **0135**.
- Linha 23, íntegras do STJ por época: **0127**.
- Linha 24, STF janela de data: **0130**.

`scripts/conferir_numeracao_decisoes.py` falha enquanto sobrar `XXXX` fora da lista fechada; é passo do rito de release.
