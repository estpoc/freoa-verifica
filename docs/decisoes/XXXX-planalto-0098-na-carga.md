# XXXX — Portão privado do Planalto pela rota 0098 na carga

Task 3.4d1; decisão normativa delegada ao Fable. Numeração pelo supervisor.

As decisões 0048 e 0085 continuam excluindo o Planalto da nova captura geral.
A única exceção é `_capture_work`, cumulativamente com marcador privado,
somente por nome, `rota_0098=True`, seleção explícita `fonte="planalto"`,
`work.authority == "federal"` e rota 0098 ligada no home do serviço.
`LEGIS_CONNECTORS`, `LEGIS_NOVA_CAPTURA` e `exigir_nova_captura` não mudam.

`exigir_planalto_0098(home)` importa `config_ler` tardiamente. Home nulo é
recusado sem consultar configuração, evitando que `config_ler(None)` alcance
o home real. Configuração ausente ou desligada produz
`Unavailable("acervo_legado_sem_nova_captura")`. Configuração inválida,
indicada por `RecusaSessao`, produz `Unavailable("CONFIG_NAVEGADOR_INVALIDA")`,
sem ser interpretada como desligada ou ligada. Não há leitura de variável
de ambiente nem argumento de abertura forçada no portão.

Com marcador, fonte explícita e autoridade federal, a recusa do portão entra
em `errors` e `consultadas`; termina em `SourceUnavailable("planalto:<motivo>")`,
nunca em um pulo silencioso. Mantém-se o retorno offline preexistente do serviço.
Nenhuma API pública, fachada MCP/REST ou CLI recebe o marcador; nenhum chamador
de produção o passa nesta task. A ligação na carga vem na 3.4d2.

A obtenção usa o conector existente, em modo navegador, por
`transport.capturar_navegador`, sob as decisões 0097 e 0098. O laço mantém
`validate_identity` antes de `indexar_obra`, com resposta e recibo. Esta mudança
não promove resultado a `verified` e foi desenvolvida sem acesso à rede.

Captura sob demanda, busca, semente, sincronização e renovação continuam fechadas
para o Planalto até decisão própria com orçamento (D12). Também não se abre o
instrumento de captura, a indexação de candidatos nem o health.

Risco residual conhecido: o conector relê a configuração em `fetch`. Se ela
for desligada entre o portão e essa releitura, o conector existente pode seguir
para HTTP direto. Fechar essa corrida exige alterar o conector, fora desta task.
Não se autoriza contorno de bloqueio, desafio, robots ou das regras da 0097.
