# XXXX — Epígrafe completa do ofício-circular (Task 3.5, rodada 3)

Data: 2026-12-05. Numeração definitiva pelo supervisor.

A identidade do ofício-circular da CVM exige espécie, unidade inteira, número
e ano da epígrafe própria, confrontados com o pedido. Uma primeira ocorrência
incompleta não autoriza procurar outra ocorrência no corpo ou no título.

O recorte conservador aceita a primeira linha não vazia do texto como epígrafe
somente quando ela começa pela espécie. Sem texto, usa a primeira linha do
título. Linhas posteriores não completam campos faltantes. Cabeçalhos ou
epígrafes quebradas em várias linhas ainda não reconhecidos resultam em
identidade não demonstrada, sem tentativa de inferência por remissões.

As unidades compostas por siglas de duas a cinco letras separadas por barras
são confrontadas integralmente, inclusive a ordem dos componentes. SEP/SNC não
equivale a SEP. Sufixos não reconhecidos não podem ser truncados para obter uma
unidade conhecida. Formatos prefixado e sufixado seguem a mesma regra.

Data explicitamente pedida deve corresponder à data da própria epígrafe;
divergência levanta `IdentityMismatch`. Ausência de data produz `None`, mesmo
que uma remissão posterior traga a data pedida. Datas textuais e numéricas são
confrontadas nos dois formatos de epígrafe.

Não há alteração de contrato MCP/REST, de transporte ou de captura. A recusa
do serviço sem texto pedido (achado menor 4) permanece: sua propagação através
de resolução, captura e reconstrução persistida demanda trabalho na trilha
compartilhada de `service.py`. Não é permitido inferir a unidade pedida a partir
do documento para contornar essa recusa.
