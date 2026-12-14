# XXXX — Núcleo semeado por normas.leg.br

Data: 2026-12-05. Escopo: Task 3.2a da 1.4.0 final.

A enumeração federal permanece suspensa. A lista fechada do titular pode ser
resolvida pela rota admitida na decisão 0085, sem consultar o Senado.

1. O universo é `data/nucleo_titular.json`, validado integralmente por `_nucleo`
   antes de chamadas ou escritas. Arquivo malformado ou ausente levanta
   `ValueError`; ausência não significa núcleo completo. A leitura é conferida
   contra alteração durante a validação.
2. `conferir: true` nunca gera requisição ou linha e aparece em
   `pendentes_conferir`, inclusive CF e ADCT.
3. Uma entrada não pendente já presente por espécie, número e ano conta em
   `presentes`, sem requisição e sem modificar qualquer coluna existente.
4. Para as demais, chama-se `resolve({"tipo": especie, "numero": numero,
   "ano": ano})`. Somente `Candidate.metadata["urn"]` na forma
   `urn:lex:br:federal:<tipo>:<AAAA-MM-DD>;<numero>` pode fornecer URN e data.
   Espécie, número e ano devem coincidir literalmente com a identidade pedida;
   o `ItemIndice` também deve passar por `_validar`. Título, `datePublished` e
   dados locais não completam nem corrigem a identidade da fonte.
5. Recusas são `ausente_na_fonte`, `urn_sem_data`, `identidade_divergente` e
   `resposta_inesperada`; indisponibilidade é `unavailable:<motivo>`. Não há
   segunda fonte ou repetição. O gancho legado de strings aceito por `_nucleo`
   continua inalterado para `indexar`; na semeadura, uma string sem os campos
   do objeto é recusada como `resposta_inesperada`, sem resolução ou escrita.
6. Qualquer `Unavailable` encerra as chamadas. Todas as entradas seguintes
   recebem `nao_tentado`; aquelas com `conferir` também permanecem na lista de
   pendências. Ausência e divergência permitem seguir para a próxima entrada.
   A chamada inteira de `semear_nucleo` compartilha uma guarda de execução,
   reutilizando a externa quando existente. O resumo e seu JSON na CLI
   preservam também `indisponibilidade` (nulo quando não houve interrupção;
   caso contrário, rótulo, motivo e os campos de `Unavailable.classificacao()`).
   Categoria não provada não é inferida. O campo é aditivo: `falhas` e a
   interrupção incondicional continuam com o mesmo contrato (correção D5 r2).
7. Cada inserção usa SAVEPOINT próprio, com prioridade zero, situação
   `nao_informada` e URL Planalto nula. Marcadores de captura nunca são escritos.
   A reexecução é idempotente. Erro SQL reverte só o item e é propagado; a
   transação do chamador e os itens anteriores são preservados, sem commit
   imposto ao chamador.
8. A linha é candidata: nenhuma obra, captura ou selo é criado. A trava de
   identidade da captura permanece responsável pela confirmação. Não há novo
   caminho para `verified` nem inferência de vigência.
9. `completo` exige `presentes + semeados == total_nucleo`. A CLI `acervo
   indexar-federal --nucleo` retorna JSON com contagens, pendências e falhas;
   somente completo retorna sucesso. Resultado incompleto tem `status:
   "parcial"` e exit 2. Com CF e ADCT pendentes, o resultado é parcial.
   Identidade repetida no arquivo é recusada como `resposta_inesperada` na
   segunda ocorrência, para não contar a mesma linha duas vezes e declarar
   completude com menos linhas que entradas.
10. A CLI instancia `NormasLegConnector(home=home)`. Intervalos, tetos e
    transporte da rota não mudam; o caminho com a flag não chama
    `SenadoConnector`. Sem a flag, o comportamento anterior permanece.

Não houve semeadura ao vivo nesta task. A carga real pertence à Task 9.3.
O supervisor atribuirá o número definitivo desta decisão.
