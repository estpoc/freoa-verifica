# XXXX — Unicidade do julgado e classe completa da citação

Estado: proposta (Claude, por delegação do titular, 14/12/2026), sujeita à conferência do auditor antes do merge.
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
   (`prova_unicidade`, na tabela `meta`, anexada a cada evidência). A prova vale para o julgado que listou e só
   enquanto ele for o único registro local. Listagem truncada (CVM com o limite atingido) não prova.
3. **Sem prova.** Online, a fonte é consultada pela chave do identificador. Se ela lista mais de um julgado, todos
   entram no acervo e a resposta é `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`. Se não individualiza, ou se a
   verificação está offline, a resposta é `unknown` com `UNICIDADE_NAO_DEMONSTRADA`, sem evidência de julgado
   específico, e com os julgados locais como material em `identity.julgados_locais` (identificador, URL, classe,
   órgão e data; sem recibo). Fonte indisponível responde `unavailable`, com o mesmo material.
4. **Confirmação múltipla** anexa a evidência de todos os julgados correspondentes.
5. **Classe completa.** A citação preserva a cadeia de recursos internos (EDcl, AgInt, AgRg, EDv, níveis
   intermediários de RE, REsp e AREsp) e reconhece `AR`, só em maiúsculas. A comparação de classes uniformiza
   no/nos/na/nas, que são grafia e não nível. O tribunal se lê pela classe-base.
6. **TCU.** O `resolve` por número e ano reúne todas as correspondências da varredura; só devolve candidato quando
   há uma; a varredura que atinge o limite sem esgotar a lista é `Unavailable`, nunca "não encontrado". O colegiado
   citado escolhe entre as correspondências.
7. **Deduplicação rejeitada.** Dois registros com a mesma classe, número, data e órgão não são presumidos o mesmo
   julgado (no mesmo dia e na mesma turma pode haver decisão monocrática e acórdão). Continuam
   `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`, com as duas evidências, salvo indicação da fonte de que se trata do
   mesmo documento.

## Limites e questões abertas

- STF fica fora desta regra: a citação "RE N" sem data continua confirmada pelo caminho atual, e o sufixo "AgR" ou
  "ED" (uso do STF) não é lido. Questão aberta.
- No TCU, a data de julgamento é tratada como individualizante; dois colegiados com o mesmo número e a mesma data
  de sessão continuam possíveis e caem na confirmação múltipla só se ambos estiverem no acervo.
- A prova de unicidade envelhece: embargos posteriores à data da prova não a invalidam até entrarem no acervo. A
  data fica declarada na evidência.
- O índice do STJ é tratado como a fonte (espelho dos dados abertos); sua completude é a do índice.

## Regressão

`tests/test_unicidade_do_julgado.py` (reprodução de Estevão, com os ajustes desta decisão nos casos do STJ online e
da deduplicação).
