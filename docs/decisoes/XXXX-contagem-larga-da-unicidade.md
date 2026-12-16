# XXXX — Contagem larga da unicidade do julgado

Data: 16/12/2026. Regra determinada pelo Fable na task unicr2, substituindo a regra anterior.

## Problema e crédito

Estevão reproduziu o defeito no PR #149 em 16/12/2026: 20 casos com UF divergente,
tabulação no número e classe por extenso, nas duas políticas de registro, online e offline,
inclusive com prova anterior. A parametrização original permanece no teste, com crédito
no docstring e exercício das interfaces Python, MCP e REST.

## Regra normativa

1. **Dois conjuntos.** A seleção S é o que `_decision_evidence_rows` escolhe, com os filtros inalterados, inclusive o da UF. A contagem L é mais larga e só serve para negar a unicidade; nunca seleciona nem fornece evidência. E = L∖S é o excedente: Ev são os de vínculo vetado (`_decisao_vetada`), En os demais.
2. **Alcance.** Vale onde `_exige_prova_unicidade(key, None)` é verdadeiro (STJ fora de súmula e tema, CVM, TCU sem colegiado), com e sem data. Fora disso nada muda. A busca local por classe e número (`_decision_evidence_rows` chamada fora de `_confirm_decision`) não muda.
3. **Quem entra em L.** Todo julgado de S, mais toda decisão do mesmo tribunal com `identity_status='confirmed'`, vetada ou não, cujo `official_id` é igual ao número citado ou cujo número coincide com o citado. O número coincide quando os dígitos são iguais, removido tudo o que não é dígito e ignorados os zeros à esquerda, e as letras não divergem: só há divergência quando o número citado e o gravado têm letras e elas diferem, sem caixa. No STJ e no TCU isso equivale a comparar só os dígitos; na CVM, `SP2014/1234` não conta para `RJ2014/1234`, e `2014/1234` conta. Um atributo só exclui de L por divergência positiva:
   - **Classe:** exclui só se a classe gravada casa por inteiro com `_DECISION_CLASSES` e tem `classe_chave` diferente da citada. Classe vazia, nula, por extenso ou indeterminável conta.
   - **Ano:** exclui só com data válida de outro ano.
   - **Órgão:** exclui só com órgão gravado e diferente.
   - **UF:** nunca exclui (número nacional; UF divergente é conflito de dado, 0112 item 2).

   Limite: zeros internos do número não são normalizados.
4. **Sem data.** A recusa R é `unknown`, `UNICIDADE_NAO_DEMONSTRADA`, motivo interno `julgado_local_fora_da_selecao`, com `julgados_locais` de S e de En, e nada de Ev. Em R não se lê prova, não se grava prova e não sai evidência. As linhas de `meta` ficam intactas.
   - **4.1 Prova gravada.** Com E não vazio, vetado ou não, a prova gravada não é lida, online ou offline.
   - **4.2 Antes da fonte.**
     - S com dois ou mais: regra 6.
     - E vazio: como hoje.
     - En não vazio e S de um só: R imediata, sem consulta à fonte, online e offline.
     - En não vazio, S vazio, offline: R.
     - En não vazio, S vazio, online: a fonte é consultada como hoje.
     - Só Ev e S de um só: offline, R (motivo com precedência sobre `offline`); online, a fonte é consultada como hoje, porque a recoleta permitida pode liberar o vetado (0106).
     - Só Ev e S vazio: nada muda (offline `OBTENCAO_EM_CAMINHO_VETADO`; online consulta).
   - **4.3 Depois da fonte.** S′ e E′ são recalculados depois da consulta e antes de gravar prova ou confirmar.
     - Fonte indisponível: `unavailable` como hoje, nunca R.
     - S′ com dois ou mais: regra 6.
     - E′ vazio: como hoje.
     - S′ de um só e E′ não vazio (vetado ou não): R. Nenhuma prova é gravada, ainda que a listagem seja completa e de total 1.
     - S′ vazio e E′n não vazio: R.
     - S′ vazio e só E′v: como hoje.
   - **4.4** As guardas atuais (vetadas de `_decisoes_do_identificador`, `_indice_local_compativel`, confronto do identificador listado) permanecem; a regra só acrescenta.
5. **Com data.** Quando a seleção datada tem um só julgado, colide o excedente com a mesma data ou sem data válida: mesmo `unknown` do ramo de hoje (motivo `julgado_vetado_nao_distinguivel_pela_data`), sem nada do vetado. Data válida diferente não colide. A UF não afasta a colisão. A checagem do índice (`_colide_no_indice`) permanece.
6. **Preservado.** S múltiplo segue `processo_confirmado` com as evidências de S, ainda que reste excedente: a afirmação é de mais de um registro, não de unicidade. Recibos e provas em `meta` não são tocados.
7. **Custo.** Sem migração e sem índice novo. No máximo duas varreduras de L por consulta sem data (uma antes e uma depois da fonte) e uma com data: `_sem_unicidade` recebe o excedente já calculado (parâmetro opcional) em vez de varrer de novo; `_decisao_vetada` só é consultado para as linhas de E. Limite declarado na decisão: a varredura é linear nas decisões confirmadas do tribunal; índice fica para depois da 1.4.0.
8. **Motivo.** `julgado_local_fora_da_selecao` é interno (retorno de `_confirm_decision`), como os demais motivos de `_sem_unicidade`. A interface pública (Python, MCP, REST) entrega `status`, `reason_code` e `julgados_locais`. Expor motivo é mudança de contrato, fora desta task.
