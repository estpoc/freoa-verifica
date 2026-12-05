`obter_dispositivo`, `verificar_citacao` e `historico_dispositivo` aceitam
URN LexML e devolvem identificadores aditivos, preservando os campos do
contrato congelado. A obtenção também aceita ID LexML no parâmetro
`caminho`. URN malformada ou de data divergente é recusada antes da
confirmação; a conversão inclui Constituição.

A marca `resolucao_presumida` acompanha as negativas e os recibos novos.
No registro `sem_conteudo`, somente essa marca booleana é preservada;
identificadores continuam omitidos. A conversão para prosa recusa incisos
fora do intervalo romano canônico do parser antes de expandi-los.

Validação: bateria principal com contrato, MCP, evidência e normalizador:
564 passed; consumidor externo porta_l: 353 passed; reexecução final de
fronteiras e LexML: 111 passed. Ruff e diff --check: exit 0.

A bateria ampliada terminou com 12.113 passed, 14 failed, 17 skipped e
43 xfailed. A expectativa antiga do recibo foi atualizada para exigir a marca
aditiva com comparação exata e passou na reexecução. As outras 13 falhas se
reproduzem com service.py/verify.py do HEAD herdado e permanecem pendentes:
agendamento Linux simulado em Windows, captura Planalto e destino temporário
de sondas dentro do checkout. Não há declaração de suíte integral verde.

Nenhum arquivo congelado, fixture real ou CHANGELOG foi alterado. Sem commit
ou push nesta sessão. Detalhes e evidências em `relatorio.md`.
