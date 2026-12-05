A coleta de sinais e o rodízio produziam 102 falsas falhas na bateria de um
acervo de 100 obras. A classificação de manutenção passa a incluir os três
namespaces de sinais e o cursor de rodízio por nome exato. Pendências de carga
continuam reprovando a conferência estrita e pós-instalação.

Os testes preservam as asserções anteriores e acrescentam dados jurídicos
preexistentes, comparação integral de linhas e preservação da pendência após
sinal igual. Cobrem primeira observação, repetição, mudança e indisponibilidade
nas três fontes. Quatro mutações independentes foram detectadas nas três fontes.

Validação: 414 passed, 2 skipped nos cinco arquivos principais; 86 passed e
1 failed nos três arquivos adicionais. A falha preexistente é
`test_agendar_monta_comando_windows_e_linux`, reproduzida também com bateria
da base carregada em memória. Ruff e git diff --check passaram.

Decisão XXXX registra a classificação operacional; supervisor deve numerá-la.
Sem alteração de service.py, CHANGELOG, interfaces ou critérios de verified.
Auditoria D5 independente e suíte integral do CI permanecem pendentes.
