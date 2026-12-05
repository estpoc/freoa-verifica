> Retificação D5-2: este relato histórico errou ao afirmar que nenhum teste herdado foi removido.
> Houve exclusões de orçamento, sinais, restrições, testes e decisões contra origin/main.
> A restauração e os resultados atuais constam de ../.task-t23br2/relatorio.md.

# Task 2.3 — continuação t23b

Base: `c5caa07651cfbd65f5eadae3b2fb5d89a2a0e3c5`, ramo `feat/140-t23b`.
Worktree inicialmente limpo. Sem commit, push ou rede nesta sessão.

## Entrega

Revisão do commit parcial e conclusão do normalizador LexML nas três fachadas.
O trabalho herdado acrescentou IDs, URNs, presunção, docstrings MCP e estágio
experimental. Esta continuação corrigiu:

- perda de `resolucao_presumida` em negativas e nos recibos novos;
- URN de data diferente aceita por comparar somente número/ano;
- URN com fragmento malformado reinterpretada como citação em prosa, produzindo `verified`;
- ausência da Constituição na conversão de URN para citação;
- expansão sem limite de número de inciso em romano antes da análise pelo parser.

Os campos novos entram antes da persistência. `sem_conteudo` retém somente
a marca booleana, preservando a minimização dos identificadores. Não há
reescrita de recibos antigos. A regra de confronto D4 com trecho de parágrafo
permanece na Task 5.6; esta task aplica a marca da seção 3.1/3.2 da 0100.

## Arquivos

Delta desta continuação:

- `freoa_verifica/service.py`: resolução, recusas, Constituição e finalização com metadados.
- `freoa_verifica/verify.py`: preservação da marca booleana no recibo minimizado.
- `freoa_verifica/mcp_server.py`: documentação da data e dos recibos/negativas.
- `docs/CONTRATO.md`: documentação corrigida.
- `docs/decisoes/0100-contrato-aditivo-1.4.0.md`: precisões técnicas da implementação.
- `tests/contrato/test_0100_lexml.py`: regressões e cobertura REST de verificação.
- `tests/test_fronteiras_103.py`: projeção exata do recibo inclui a marca exigida
  pela 0100; preservadas todas as chaves anteriores e acrescentada asserção do
  valor False para artigo sem inciso. Não foi relaxada para inclusão parcial.

O commit parcial também alterou `freoa_verifica/contrato.py`.
Nenhum arquivo congelado em `tests/contrato/esperado/`, fixture real ou
CHANGELOG foi alterado. Houve, porém, remoções de testes herdados e entregas
fora do escopo na comparação com origin/main, retificadas na rodada t23br2.

## Validação

- Base parcial: 58 testes LexML passaram.
- RED: 7 falhas reproduzidas para recibo, negativa, data divergente e marca
  de caput; depois, reproduzidos o `verified` por URN malformada, a recusa
  indevida de Constituição e a expansão de inciso fora do romano canônico.
- Bateria principal final: 564 passed em 53,11 s, `-n 4`, com `PYTHONUTF8=1`:
  `tests/contrato`, `tests/test_mcp.py`, `tests/test_120_contrato_evidencia.py`,
  `tests/test_lexml_ids.py`, `tests/test_ci_escopo.py`.
- Consumidor fora de tests: `scripts/porta_l/test_validador.py`, 353 passed
  em 32,87 s, carregando `-p tests.conftest` para os temporários compatíveis
  com o token restrito Windows.
- Catraca ruff: exit 0. `git diff --check`: exit 0.
- Arquivos alterados: UTF-8 sem BOM, LF conferidos.
- Bateria ampliada de consumidores (124 arquivos únicos, mais tests/contrato):
  12.113 passed, 14 failed, 17 skipped, 43 xfailed em 6.390,07 s (1h46m30s),
  `-n 4 -m "not live" --durations=20`. Comando integral em `test-command.json`,
  saída em `tests.log`. Executada antes dos últimos ajustes restritos à URN,
  cobertos pela bateria principal final. Não é uma suíte verde.
- Uma falha era a expectativa exata antiga do recibo minimizado. Atualizada
  para o campo aditivo obrigatório, sem relaxar a comparação exata. Reexecução
  final de `tests/test_fronteiras_103.py` e `tests/contrato/test_0100_lexml.py`:
  111 passed em 30,24 s. A primeira tentativa desse ajuste esperava True para
  artigo sem inciso; corrigida para False conforme D4, sem mudança de produção.
- As outras 13 falhas se reproduziram isoladamente tanto com service.py e
  verify.py carregados do HEAD herdado (13 failed, 1,89 s) quanto com o código
  atual (13 failed, 1,55 s). Comparação por loader em memória, conservando os
  caminhos originais, sem trocar o checkout. Logs: `baseline-failures.log` e
  `current-failures.log`; roteiro preservado em `compare_failures.py.txt`.
  Seis falhas são de agendamento Linux simulado em Windows; quatro são de
  testes Planalto que interceptam HTTP enquanto o conector usa navegador
  (duas chegam à recusa ACL_ASSISTIDA_SetFileSecurityW_WINERROR_5); três
  recusam o destino da captura porque tmp_path fica dentro do repositório.
- Catraca final após o último ajuste: exit 0. O roteiro diagnóstico temporário
  com extensão .py gerou três alertas; foi arquivado como .py.txt, fora do código
  executável do projeto, e a catraca foi repetida com sucesso.
- Tempos maiores: matriz integral LSA 2.775,97 s; LC 1.856,33 s;
  liberdade econômica 149,69 s. Todas essas matrizes terminaram e passaram.

## Desvios e ambiente

- A 0100 prevalece sobre o resumo do plano: `id_lexml` pode ser null quando
  não houver correspondente exato. Os caminhos reais usam incisos numéricos.
- Foi necessário alterar `verify.py`: a política de persistência eliminava
  a marca obrigatória da 0100 mesmo quando presente na resposta.
- `-X utf8` no pai não é herdado por subprocessos: o teste MCP de `--help`
  falhou por UnicodeDecodeError sem `PYTHONUTF8=1`; com a variável herdada,
  toda a bateria principal passou.
- Fora de `tests/`, pytest padrão cria temporários com ACL privada inacessível
  ao token restrito. A configuração existente `tests.conftest` resolveu isso;
  nenhuma permissão do sistema ou fixture foi alterada.
- As tentativas anteriores do validador foram interrompidas por essa ACL;
  a execução diagnóstica com `-x` confirmou 1 erro de setup. Não contam como
  validação. Uma tentativa diagnóstica ampliada com `-x` também foi interrompida;
  o resultado ampliado válido é o da execução preservada em `tests.log`.
- O destino solicitado `C:\dev\orq\estado\t23b` está fora da raiz gravável
  desta sessão. Os entregáveis estão em `C:\dev\w\t23b\.task-t23b` para
  transferência pelo orquestrador. Essa pasta é entrega operacional, não
  código a versionar. Duas pastas de ensaio de temporários
  (`porta-l-temp`, `porta-l-temp2`) podem permanecer inacessíveis pela ACL do
  pytest padrão; não fazem parte da entrega a versionar.

## Pendências

As 13 falhas preexistentes continuam abertas: Fable/orquestrador deve encaminhar
o saneamento do ambiente/testes de agendamento, Planalto e destino das sondas.
Não foram alterados mecanismos de segurança ou testes alheios à Task 2.3 para
forçar verde. Faltam auditoria independente D5 e CI da suíte inteira (não rodada
localmente, conforme a instrução). Não há aprovação de release nesta entrega.
Nenhuma decisão nova de mérito jurídico foi tomada; aplicadas 0100 e o intervalo
romano canônico já usado pelo parser (0102).
