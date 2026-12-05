# t41r2 — correção D5, rodada 2

Base: `48acd71ef23587efe091b5f5c25b7ae6e8abe73d`, ramo `feat/140-t41r2`,
worktree `C:\dev\w\t41r2`, inicialmente limpo. Sem commit ou push.
Plano e desenho lidos de `origin/plano/1.4.0-final`, incluindo §§10–11.

## Arquivos alterados

- `freoa_verifica/bateria.py`: inclui por nome exato `sinais:senado`,
  `sinais:normas_leg`, `sinais:cvm_normas` e `rodizio` na classificação de manutenção,
  usada tanto pela contagem pós-instalação quanto pela lista de pendências.
- `tests/test_sinais.py`: mantém todas as asserções anteriores; semeia estado
  jurídico vinculado e compara todas as colunas de work, source, capture,
  work_status, parsed_document, provision, redaction e event. Compara também a
  linha completa de cada pendência após sinal igual. Exercita as três fontes e
  primeira observação, repetição, mudança e falha. Testa integração real com
  bateria e rodízio e mantém a reprovação de pendência real de carga.
- `docs/decisoes/XXXX-sinais-rodizio-bateria.md`: classificação operacional.
- `entregaveis/t41r2/{commit.txt,pr_corpo.md,relatorio.md}`: entrega administrativa.

O primeiro bloqueador era uma lacuna de prova, não defeito observado na coleta;
por isso sinais.py não foi alterado. O segundo foi corrigido no consumidor comum.
Não havia achados médios ou menores na auditoria fornecida.

## Testes e evidência causal

Todos os comandos usaram `.venv\Scripts\python.exe -X utf8`. Import do pacote
confirmado no próprio worktree. Testes em SQLite de arquivo via tmp_path, sem
substituição por banco em memória; persistência do cursor entre conexões passou.
Nenhuma rede ou home real foi usado.

1. Antes da correção de bateria:
   `-m pytest tests/test_sinais.py -q -p no:cacheprovider`
   → **3 failed, 18 passed**, 11,32 s, exit 1. Cada fonte apresentou exatamente
   102 falsas falhas após coleta e rodízio: reprodução do segundo bloqueador.
2. Mutações independentes, apenas no módulo carregado em memória, sem editar
   produção: UPDATE de work_status.situacao para vigente_declarada; DELETE de
   event; UPDATE de work_status.texto_oficial; DELETE de renovacao_pendente
   somente no ramo de observação igual. Cada execução de
   `pytest tests/test_sinais.py -k sinal_nunca_confirma -q -p no:cacheprovider --tb=short`
   resultou em **3 failed, 21 deselected**, exit 1 (2,49 s; 4,36 s; 4,42 s;
   2,34 s, respectivamente). As falhas foram nas comparações integrais, não
   em preparação do teste. O executor temporário de mutações foi removido.
3. Após correção:
   `-m pytest tests/test_sinais.py tests/test_s4_bateria.py tests/test_0091_r1_correcoes.py tests/test_0091_r2_correcoes.py tests/test_manifesto_aceite.py -q -p no:cacheprovider`
   → **414 passed, 2 skipped**, 143,62 s, exit 0.
4. Consumidores adicionais:
   `-m pytest tests/test_assistida_0089_fronteiras.py tests/test_assistida_0089_cdp.py tests/test_0091a_revalidacao.py -q -p no:cacheprovider`
   → **86 passed, 1 failed**, 27,88 s, exit 1.
   Falha: `test_0091a_revalidacao.py::test_agendar_monta_comando_windows_e_linux`,
   linha 252: timer systemd não criado na simulação Linux sobre Windows.
   Reexecução isolada: **1 failed**, 0,34 s. Reexecução com bateria.py de HEAD
   carregado por `git show HEAD:freoa_verifica/bateria.py` e exec em memória:
   **1 failed**, 0,34 s. Acervo_manutencao.py e esse teste permanecem idênticos
   à base. Não se alterou agendamento para resolver falha fora deste delta.
5. `scripts\ruff_catraca.py`: **exit 0**.
6. `git diff --check`: **exit 0**. Arquivos do delta em UTF-8 sem BOM e LF.

Total das duas execuções finais por arquivo: **500 passed, 2 skipped, 1 failed**.
Não inclui no total as falhas deliberadas dos mutantes nem reproduções isoladas.
Busca de consumidores com rg incluiu tests, scripts e freoa_verifica. O CLI
consome bateria e é exercitado por test_s4_bateria. Test_il3a_executor usa uma
função local homônima, não este módulo. Suíte inteira e testes live: NOT RUN,
conforme escopo local; suíte inteira fica para o CI.

## Desvios, pendências e Fable

- O diretório solicitado `C:\dev\orq\estado\t41r2` está fora da raiz gravável
  do sandbox; não foi gravado. Os três arquivos estão em
  `C:\dev\w\t41r2\entregaveis\t41r2` para cópia pelo orquestrador.
- Há uma falha preexistente de agendamento na validação ampliada; não declarar
  toda a validação verde. Causa completa e correção ficam fora deste delta.
- Auditoria D5 independente ainda necessária; este relatório não é aprovação.
- Supervisor deve numerar XXXX e executar CI. Nenhuma decisão substantiva nova
  foi submetida ao Fable; eventual exceção de avanço com a falha preexistente
  cabe ao Fable, sem gate humano.
- service.py e CHANGELOG intactos; nenhum teste removido ou asserção enfraquecida.
