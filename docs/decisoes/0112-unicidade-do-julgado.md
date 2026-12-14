# 0112 — Unicidade do julgado e classe completa da citação

Estado: vigente (Claude, por delegação do titular, 14/12/2026; auditoria adversarial em três rodadas e conferência do Codex).
Origem: relato privado de Estevão (SECURITY.md), com reprodução sobre `e8de10e`.

## Contexto

`_confirm_decision` consultava primeiro o acervo local e só ia à fonte quando nada encontrava. Um único registro
local bastava para `DECISAO_CONFIRMADA_NA_CAPTURA`, inclusive quando o identificador citado (PAS da CVM, acórdão do
TCU sem colegiado, classe e número do STJ) tem mais de um julgado e o acervo local está incompleto: busca cortada
pelo limite, falha no segundo candidato, semente com `max_itens`, conflito de captura. O acervo local é parcial por
natureza; a afirmação de unicidade não tinha fundamento.

Três defeitos vizinhos, revelados pela mesma reprodução:

1. O leitor de citações só reconhecia o prefixo `AgInt no`. "EDcl no REsp N", "AgInt nos EDcl no REsp N" e "AgRg no
   AREsp N" eram lidos como a classe-base e saíam `verified` contra o acórdão principal, isto é, com a prova de
   outro julgado. A classe `AR` não era reconhecida.
2. A confirmação múltipla (`PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`) anexava só a evidência do primeiro registro.
3. O `resolve` do TCU por número e ano devolvia a primeira correspondência dos 200 itens mais recentes, sem olhar o
   colegiado, e "não encontrado" quando a varredura acabava.

## Decisão

1. **Chave individualizante.** A unicidade só se presume quando a chave citada individualiza o julgado: data de
   julgamento citada; súmula e tema; acórdão do TCU com número, ano e colegiado. Nos demais casos de CVM, TCU e STJ,
   um único registro local não basta.
2. **Prova positiva.** Sem chave individualizante, `DECISAO_CONFIRMADA_NA_CAPTURA` exige prova de unicidade: a
   listagem completa da fonte pelo identificador citado, com um único julgado, gravada com data, fonte e total
   (`prova_unicidade`, na tabela `meta`, só por acréscimo, anexada a cada evidência). A prova vale para o julgado que
   listou e só enquanto ele for o único registro local. A listagem é estado da chamada, nunca da instância nem do
   conector (REST e MCP atendem requisições simultâneas), e só prova se a fonte dela for a do tribunal da chave.
   Na CVM, a listagem só é completa quando a página declara o total ("N resultados encontrados") e ele é igual ao
   número lido, abaixo do limite; o total da listagem é o de todos os resultados devolvidos para o número (inclusive
   os que não o reproduzem no texto, como a página pelo número SEI). No STJ, a listagem conta todos os espelhos da
   classe e do número; UF divergente entre espelhos é conflito de dado e impede a prova.
3. **Sem prova.** Vale quando há um único registro local do identificador (sem registro local, a resposta continua
   `NAO_CONFIRMADO_NO_ACERVO` offline, e online a fonte é consultada como antes, com a mesma exigência de prova).
   Online, a fonte é consultada pela chave do identificador. Se ela lista mais de um julgado, todos
   entram no acervo e a resposta é `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`. Se não individualiza, ou se a
   verificação está offline, a resposta é `unknown` com `UNICIDADE_NAO_DEMONSTRADA`, sem evidência de julgado
   específico, e com os julgados locais como material em `identity.julgados_locais` (identificador, URL, classe,
   órgão e data; sem recibo). Fonte indisponível responde `unavailable`, com o mesmo material.
4. **Confirmação múltipla** anexa a evidência de todos os julgados correspondentes.
5. **Classe completa.** A citação preserva a cadeia de recursos internos (EDcl, AgInt, AgRg, EDv, níveis
   intermediários de RE, REsp e AREsp, estes só na grafia da classe) e reconhece `AR` só em maiúsculas e com o
   tribunal declarado na própria citação ("AR 1/STJ", "AR 1 do STF", "AR 1 (STF)"), porque a classe existe nos
   dois tribunais e a sigla é comum fora deles. O número não pode ter letra colada, nem por retrocesso da leitura ("REsp 1.234a" não é "REsp 1"). A comparação de classes
   uniformiza no/nos/na/nas, que são grafia e não nível. O tribunal se lê pela classe-base. Cadeia de recursos
   do STF não vai ao portal do STF, que responde pela classe-base.
6. **TCU.** Com número, ano e colegiado, o `resolve` devolve a primeira correspondência do colegiado; a varredura
   que atinge o limite sem achá-la é `Unavailable`, nunca "não encontrado". Sem colegiado, reúne as
   correspondências; a varredura no limite fica incompleta e não prova unicidade (`unknown`).
7. **Deduplicação rejeitada.** Dois registros com a mesma classe, número, data e órgão não são presumidos o mesmo
   julgado (no mesmo dia e na mesma turma pode haver decisão monocrática e acórdão). Tampouco o mesmo
   `numeroRegistro` com o mesmo tipo: no STJ, `numeroRegistro` identifica o processo, não o julgado, e dois
   acórdãos da mesma classe em datas distintas o compartilham. Só o mesmo identificador documental da fonte (`id`
   do espelho) é o mesmo julgado, e esse já é a chave do registro. Os demais continuam
   `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`, com todas as evidências.
8. **Tipos do recibo.** `save_capture` recusa recibo com `url`, `final_url`, `fetched_at` ou `sha256` fora de texto,
   corpo fora de bytes, `mime` fora de texto e `status` fora de inteiro (`RECIBO_TIPO_INVALIDO:<campo>`), sem
   converter. O snapshot recusa pacote com recibo fora do tipo (`snapshot_recibo_tipo_invalido`). O SQLite aceita
   qualquer tipo em qualquer coluna, e um `fetched_at` em bytes ordena depois de todo texto: viraria a captura
   canônica do ato, e a citação com a data antiga sairia `verified` com registro e MAC válidos (relato de
   Estevão). O conteúdo do instante continua julgado na leitura e no snapshot (IL.3-c).

## Limites e questões abertas

- HC, MS, Rcl e AI também existem nos dois tribunais e continuam atribuídos ao tribunal da classe-base quando a
  citação não o declara ("STJ, HC 1" lê STF). Defeito anterior a esta decisão; questão aberta.
- O recibo (`obter_registro`) compromete a tripla da evidência, não a prova de unicidade. A prova fica guardada
  por acréscimo na `meta`, com data; incluí-la no compromisso do recibo depende do desenho do registro em revisão
  no PR #149. Questão aberta.
- STF fica fora desta regra: a citação "RE N" sem data continua confirmada pelo caminho atual, e o sufixo "AgR" ou
  "ED" (uso do STF) não é lido. Questão aberta.
- No TCU, a data de julgamento é tratada como individualizante; dois colegiados com o mesmo número e a mesma data
  de sessão continuam possíveis e caem na confirmação múltipla só se ambos estiverem no acervo.
- A prova de unicidade envelhece: embargos posteriores à data da prova não a invalidam até entrarem no acervo. A
  data fica declarada na evidência.
- O índice do STJ é tratado como a fonte (espelho dos dados abertos); sua completude é a do índice.

## Regressão

`tests/test_unicidade_do_julgado.py` (reprodução de Estevão, com os ajustes desta decisão nos casos do STJ online e
da deduplicação), `tests/test_tcu_resolve_numero_ano.py` e `tests/test_recibo_tipos.py`.
