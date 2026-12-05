# Task t23br2 — rodada 2 do D5

Base: ramo feat/140-t23br2, HEAD ff8a4cf4f3958881da2b674072d67064d6b3fcc2.
Sem commit, push, rede externa ou acesso ao home real do produto.

## Achados tratados

1. Restrições de texto alheio restauradas de origin/main: transcrições,
   regulamentos anexos, filhos e continuações deixam de confirmar o ato hospedeiro.
2. Restauração de todas as remoções alheias à Task 2.3, inclusive sinais/rodízio
   além dos arquivos citados pela auditoria. DERIVED_VERSION volta a 9 e parser
   a 1.2.8. Testes herdados restaurados sem eliminar casos ou enfraquecer asserções.
3. D4 implementada antes do recibo, incluindo ausência de inciso no caput,
   múltiplos parágrafos, parágrafo único, alínea/item e modos literal/normalizado.
   O confronto não sai do artigo, não usa aproximação e seleciona a redação para
   a data solicitada. Se o caput confere, prevalece.
4. URN confrontada também com work_id quando a citação já resolveu a obra.
   Há teste com duas obras efetivamente indexadas e controle da combinação válida.
5. resolver_citacao e itens de verificar_texto recebem os campos aditivos.
   Ambiguidade e candidatos são projetados e exercitados pelos três adaptadores.
6. Relatório herdado retificado expressamente: a afirmação de que nenhum teste
   fora removido era incorreta em comparação com origin/main.

## Evidência RED → GREEN

- Testes restaurados de restrições e derivados, antes de restaurar produção:
  25 failed, 24 passed, 115,86 s. Falhas por ausência das marcas e versão 8.
- Orçamento/sinais antes da restauração: coleta impedida por ModuleNotFoundError
  de freoa_verifica.orcamento_planalto; não se tratava de erro de temporário.
- Novas regressões de serviço, antes da implementação: 13 failed, 4 passed,
  80 deselected, 4,29 s. Doze falhas cobrem D4, URN/work_id e campos nas fachadas.
  A outra vinha de uma expectativa nova incorreta de promoção do caput expresso
  em prosa; o controle foi corrigido para preservar exatamente a negativa anterior.
- Bateria focada após correções: 274 passed, 126,71 s:
  tests/contrato/test_0100_lexml.py, tests/test_t38_marcas_restritivas.py,
  tests/test_orcamento_planalto.py, tests/test_sinais.py, tests/test_c6_derivados.py.
- Bateria obrigatória final: 555 passed, 63,19 s:
  tests/contrato, tests/test_mcp.py, tests/test_120_contrato_evidencia.py,
  tests/test_lexml_ids.py, com -q -p no:cacheprovider -n 4.
- A primeira execução dessa bateria teve 552 passed e uma falha de preparação
  do teste MCP: serviço completo solicitado como sem_conteudo. O helper passou
  a declarar a política do serviço; a execução final acima passou integralmente.
- Ruff catraca: exit 0. git diff --check: exit 0.

## Escopo, desvios e pendências

- O plano e a 0100 foram lidos. Foi removido o adiamento indevido da D4 para 5.6.
  A documentação existente foi precisada; não foi criada regra de mérito nova.
- Caminho real usa incisos numéricos. Uma tentativa adicional de canonizar caput
  em prosa foi retirada: a matriz test_camara_caput_reducao demonstrou que isso
  alterava caminhos existentes. Nenhum teste herdado foi alterado para acomodá-la.
  O controle novo preserva not_found em prosa e verified na URN canônica, ambos
  sem presunção, como antes. Os consumidores foram reiniciados após a retirada.
- Fixtures restauradas são os bytes de origin/main; nenhuma captura real editada.
- Arquivos congelados e CHANGELOG permanecem intactos.
- O ambiente só permite escrever no worktree e temporários. Os entregáveis estão
  nesta pasta; copiar para C:\dev\orq\estado\t23br2 permanece pendente para o
  orquestrador. Não houve tentativa de contornar essa restrição.
- Auditoria D5 independente e suíte inteira de CI permanecem com o orquestrador.
- Validação ampla encerrada; as falhas e sua comparação com a base constam abaixo.

## Consumidores e comparação com a base

- Seleção inicial: 94 arquivos, inclusive scripts/porta_l/test_validador.py,
  por busca de chamadas e consumidores das fachadas/parser. Comando em
  consumidores.json; execução por pytest.main com os mesmos argumentos,
  acrescida de registro imediato de falhas e --durations=15.
  Execução com FV_OFFLINE=1 global encerrada com exit 1: 10899 passed,
  18 failed, 25 skipped, 43 xfailed, em 7518,71 s (2h05min18s).
  Resumo final, falhas e --durations=15 em consumidores-final.txt.
  Os três casos de todos os dispositivos passaram: LSA 2815,94 s,
  LC 123 2024,54 s e Lei 13874 172,28 s.
- Conferência adicional dos imports diretos de service e verify: 39 arquivos,
  -m "not live", sem FV_OFFLINE global. Resultado: 1378 passed, 23 failed,
  252,96 s. Lista em consumidores-adicionais.json; saída em adicionais.log.
- Reexecução da união dos 41 casos malsucedidos, sem FV_OFFLINE global e com
  --basetemp em diretório temporário permitido fora do checkout:
  26 passed, 15 failed, 6,99 s. Os casos de destino de captura dentro do
  repositório e o recibo cujo mock era impedido pelo FV_OFFLINE passaram.
- Os 15 persistentes foram reexecutados com service.py e verify.py de
  origin/main (31adcd1367d3f319b548fa7815ca9032f24a61ea) carregados em memória,
  sem trocar o checkout: 15 failed, 1,81 s, exatamente os mesmos casos.
  Os módulos de agendamento e conector envolvidos não diferem da main.
  Falhas nominais e razões: falhas-reexecucao.jsonl e falhas-base.jsonl;
  roteiro: comparar_base.py.txt.
- Classes persistentes: 11 testes de agendamento Linux/macOS simulado no
  Windows; dois testes de captura recusados por
  ACL_ASSISTIDA_SetFileSecurityW_WINERROR_5; dois testes Planalto que esperam
  chamadas HTTP enquanto o conector usa a rota de navegador.
- As tentativas ampliadas interrompidas não contam como validação concluída.
  Incluem a tentativa com canonização adicional de caput já retirada.
  Nenhum teste herdado foi removido, afrouxado ou marcado para ignorar falha.

Não é uma declaração de suíte ampla verde. Não há decisão nova de regra
pendente para implementar a 0100; o tratamento das falhas da base/ambiente
e o avanço do gate ficam com o orquestrador/Fable, além da nova auditoria D5.

## Arquivos alterados

Inventário completo em arquivos-alterados.txt. Os 15 arquivos excluídos na base
foram conferidos byte a byte contra origin/main. As modificações de produção
novas estão em service.py, contrato.py e docstrings MCP; verify.py restaura os
códigos restritivos, preservando o recibo aditivo herdado. A lista inclui os
arquivos restaurados, as precisões da 0100/CONTRATO, testes e entregáveis.

## Conferência final do delta

- 23 arquivos restaurados conferidos byte a byte contra a main fixada.
- Ramo e HEAD inalterados; nenhum commit, push ou stage.
- Ruff catraca e git diff --check reexecutados: exit 0.
- Contrato congelado e CHANGELOG sem alterações.
