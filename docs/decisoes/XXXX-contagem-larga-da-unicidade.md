# XXXX — Contagem larga da unicidade do julgado

Data: 16/12/2026. Regra determinada pelo Fable na task unic, com a correção de
`tunicuf` prevalecendo sobre `t149lf`. Antecede a task num.

## Problema e crédito

Os filtros de seleção de evidência podiam ocultar outro julgado conhecido e permitir
confirmar um julgado singular. Estevão reproduziu o defeito no PR #149 em 16/12/2026:
20 casos, com UF divergente, tabulação no número e classe por extenso, nas duas
políticas de registro, online e offline, inclusive com prova anterior. A parametrização
original foi preservada no teste novo, com asserções fortalecidas e exercício de MCP e REST.
Na base deste trabalho, 14 casos confirmavam indevidamente; 6 recusavam por offline.

## Regra

1. S é a seleção atual de `_decision_evidence_rows`, com todos os filtros preservados,
   inclusive UF. L contém S e só serve para negar unicidade; nunca seleciona ou fornece
   evidência. Implementa-se L menos S em auxiliar separado.
2. A regra alcança apenas as chaves em que `_exige_prova_unicidade(key, None)` é
   verdadeiro: STJ fora de súmula e tema, CVM e TCU sem colegiado, com e sem data.
3. Além de S, L inclui decisões confirmadas do mesmo tribunal, vetadas ou não,
   com `official_id` igual ao número citado ou número coincidente. Comparam-se dígitos,
   ignorando separadores e zeros à esquerda do número inteiro. Letras só excluem se
   presentes e diferentes nos dois números, sem caixa. Assim, no STJ e no TCU a
   comparação equivale a só dígitos; na CVM, SP2014/1234 não coincide com RJ2014/1234,
   mas 2014/1234 coincide. Zeros internos não são normalizados.
4. Classe só exclui quando casa por inteiro com `_DECISION_CLASSES` e a
   `classe_chave` difere. Classe vazia, nula, por extenso ou indeterminável conta.
   Ano só exclui com data válida de outro ano; órgão só exclui se gravado e diferente.
   UF nunca exclui de L: número do STJ é nacional e divergência é conflito de dado,
   conforme o conector STJ e a decisão 0112, item 2. S continua filtrando UF.
5. Sem data e com L menos S não vazio, não se lê nem grava prova e não há confirmação
   singular. S singular recusa imediatamente, sem consultar a fonte; S vazio offline
   também recusa. S vazio online consulta a fonte e repete a checagem após a recoleta,
   antes de gravar prova. Retorno interno: `unknown`, `UNICIDADE_NAO_DEMONSTRADA`,
   motivo `julgado_local_fora_da_selecao`, com precedência sobre `offline`.
   Material contém S e excedentes não vetados, sem evidência de confirmação.
6. Com data, excedente com mesma data ou sem data válida colide, pelo mesmo ramo de
   recusa já usado para vetados. Data válida diferente não colide. UF não afasta colisão.
7. S múltiplo mantém `processo_confirmado`. Provas e recibos anteriores ficam intactos;
   a mudança impede seu uso quando há multiplicidade conhecida.
8. Sem migração ou índice novo. A consulta percorre decisões confirmadas do tribunal;
   a medição com 100 mil decisões fica no relatório da task.

## Limites de implementação e aceite

Fora do alcance do item 2, o comportamento permanece. A gramática, os conectores,
o formato dos recibos e as regras de seleção não foram alterados.

O montador público `_decisao_para_verificacao`, fora das funções autorizadas, já
descarta `motivo` nas recusas. O motivo novo é testado no retorno interno;
Python, MCP e REST recebem status, reason_code e julgados_locais. Expor também
`motivo` publicamente exige decisão do Fable ampliando o escopo: esta entrega
não afirma atender esse ponto literal do aceite.

Testes sintéticos em tmp_path, gerados pelos auxiliares existentes, sem rede e sem
alterar fixtures. Nenhum teste existente é editado. Auditoria D5 independente é
necessária para promoção; a validação do executor não a substitui.
