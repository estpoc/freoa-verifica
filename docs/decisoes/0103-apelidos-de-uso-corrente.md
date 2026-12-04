# 0103 - Apelidos de uso corrente (ECA, Código Penal, CLT...): segunda passada opt-in

Status: aprovada. Decisor: Fable (por delegação do titular), 04/12/2026. Continua a 0094 (marcas defensivas do
extrator) e a 0102 (citação composta e inciso não canônico) e segue a linha conservadora da 0091: na dúvida, a
ferramenta não confirma.

## Problema

O colega estpoc (issue #67, §4) mostrou que os apelidos mais usados no foro voltam como não reconhecidos:
`art. 4º do ECA`, `art. 121 do Código Penal`, `art. 5º da CLT`, `art. 3º do CTN`, `art. 2º do Estatuto da Cidade` e
`art. 10 da Lei de Improbidade Administrativa` dão `extract == []` e, na fachada, `not_found / CITACAO_NAO_RECONHECIDA`.
Reproduzido na main pela triagem da Task 0.2. É lacuna de cobertura, não confirmação errada.

## Decisão

1. **Segunda passada, opt-in.** `citation.extract` e `citation.parse_one` ganham `apelidos_novos` (padrão `False`).
   Com `False` a saída é a de sempre, citação por citação. Com `True`, depois da extração de sempre, uma segunda
   passada reconhece os apelidos da tabela `_CODIGOS_E_LEIS` (`aliases.py`), sem tocar `ALIASES` nem `ALIAS_SURFACES`:
   o extrator de base, `identity.py`, `remissoes.py` e os leitores não mudam. A citação nova nasce com
   `Citation.apelido_novo = True` e nunca se sobrepõe a um trecho que a base já emitiu.
2. **Gramática fechada de confirmação.** A citação por apelido novo só sai `exata` quando a **entrada inteira**, sem
   `strip`, é `art. N[, §/inciso/alínea] do <apelido>` ou `<apelido>, art. N`, com aposto opcional de espécie, número e
   ano idênticos aos da obra. Só espaço ASCII simples separa as partes. Tudo o mais (frase, aposto de outro ato,
   vários dispositivos, romano não canônico, data completa no aposto) fica `provavel`.
3. **`provavel` dentro de frase.** Fora da gramática, a citação sai `provavel` com a marca
   `APELIDO_NOVO_NAO_CONFIRMA = "apelido_novo_nao_confirma"`, porque a frase pode trazer o apelido de um ato e a
   identificação de outro (`art. 1º do ECA (Decreto Federal nº 8.069/2013)`).
4. **Nome que também designou código anterior.** Para `Código Penal`, `CP`, `Código de Processo Penal`, `CPP`,
   `Código Penal Militar`, `CPM`, `Código de Processo Penal Militar`, `CPPM` e `Código Eleitoral`
   (`APELIDOS_COM_ANTECESSOR`), a citação sai sempre `provavel` com a marca
   `NOME_TAMBEM_DESIGNOU_CODIGO_ANTERIOR = "nome_tambem_designou_codigo_anterior"` (Código Penal de 1890, códigos
   estaduais de processo penal, Códigos Eleitorais de 1932 e 1950). `Código Penal de 1890`, com outro ano, não é
   reconhecido. O Código Penal Militar e o CPPM entram na tabela só para não serem lidos como Código Penal e CPP.
5. **Siglas curtas** (`cp`, `cpp`, `eca`, `ctb`, `cpm`, `cppm`) entram em `CONTEXT_REQUIRED_ALIASES`: só valem com
   contexto normativo (`art.`, `§`, inciso, `do/da`). `reunião com o CPP amanhã` não é citação.
6. **`verify.verificar`.** Ganha `apelidos_novos` (padrão `False`) e `_cite`. `_respeitar_confianca_do_apelido_novo`
   rebaixa a `unknown/ASSOCIACAO_REQUER_CONFERENCIA` qualquer `verified` de citação por apelido novo marcada
   `provavel`, em todos os retornos (todos passam por `_persist`, inclusive com `persistir=False`). Só restringe.
7. **`Citation.apelido_novo` é interno.** Não entra em `_citation_to_dict`, em `verify._result_to_json` (o que o
   recibo grava) nem em hash. Teste de regressão em `tests/test_apelidos_de_uso_corrente.py`.
8. **Tabela de obras.** As 14 linhas de `_CODIGOS_E_LEIS` foram conferidas contra fonte oficial gravada no
   repositório, com o resultado em `docs/auditoria/1.4.0/final/0.2-pr69a.md`: quatro conferidas por texto de outro
   ato oficial capturado (Código Penal, CLT, CTN, ECA), uma compatível pela URL do catálogo, uma só por decisão
   judicial e oito sem captura no repositório. As sem captura **não** estão provadas, e a conferência contra a
   epígrafe fica pendente para a 5.7. `Lei de Licitações` fica de fora de propósito (8.666 x 14.133).

## O que entra agora (parte a) e o que fica para a 5.7

- **Entra agora:** `aliases.py`, `citation.py`, os parâmetros de `verify.py` (padrão `False`) e
  `tests/test_apelidos_de_uso_corrente.py` (extract, parse_one, `verify.verificar` direto, não interferência,
  padrão desligado idêntico à base). **Desligada por padrão: nenhuma fachada, MCP ou REST passa `apelidos_novos=True`,
  logo nenhum efeito observável até a 5.7.** `resolver_citacao`, `verificar_citacao` e `verificar_texto` continuam
  respondendo `CITACAO_NAO_RECONHECIDA` para esses apelidos.
- **Fica para a Task 5.7 da 1.4.0 final:** as 32 linhas de `service.py` do PR #69 (`resolver_citacao`,
  `verificar_citacao`, `verificar_texto`, `_guardar`), reaplicadas sobre o que as Tasks 2.3 e 5.6 deixarem, e os
  testes de fachada (`tests/test_apelidos_de_uso_corrente_fachada.py`, hoje com `skip`). Condições da 5.7:
  em `verificar_texto`, sem citação por apelido novo o caminho é idêntico ao da main (sem `sorted` nem
  `resultados.sort`); registrar na 0100 o efeito observável (três fachadas reconhecem os apelidos, marcas novas em
  `flags`, `total_detectado` soma as duas passadas); contrato MCP e REST executado; conferir a epígrafe das obras
  sem captura; medir em corpus real o efeito das siglas fora de contexto jurídico.

## Fundamento

1. **Só restringe a confirmação.** O que era `CITACAO_NAO_RECONHECIDA` passa a ser verificável, e só pela gramática
   fechada o artigo sai `exata`; nada que era recusado por outro motivo muda.
2. **Não interferência por construção.** Segunda passada separada, e não fusão na tabela existente, para que o que o
   extrator já emitia saia idêntico (o autor mediu 53.724 frases) e para não alterar `identity.py`, `remissoes.py` e
   os leitores. A duplicação do mecanismo de apelido tem custo de manutenção, aceito (AGENTS.md: duplicação local
   antes de abstração prematura).
3. A confirmação exige âncora reproduzível e confronto efetivo (regra 1 do AGENTS.md); `provavel` nunca vira `verified`.
4. Regex pura, sem modelo generativo (regra 7).

## Autoria

Defeito, desenho e código do colega estpoc (issue #67, PR #69), incorporados com a autoria preservada na parte a, sobre
a base já adaptada do #68 (0102). Esta decisão, a separação dos testes, os testes de padrão desligado e de
serialização e a conferência da tabela são da Task 0.2.

## Testes

`tests/test_apelidos_de_uso_corrente.py` (parte a, em vigor); `tests/test_apelidos_de_uso_corrente_fachada.py`
(parte de `service.py`, `skip` até a 5.7); `tests/test_citacao_composta_*.py` e `tests/test_0094_*.py` (regressão).


## Revisão do Fable (0.2b, após a auditoria D5 r1)

Opção B, com travas: a conferência das 14 linhas de `_CODIGOS_E_LEIS` contra a epígrafe da própria obra, por
captura oficial pela rota 0098, com hash e registro, deixa de ser condição de aceite da 69a e passa a ser
**pré-condição bloqueante da Task 5.7**: o opt-in não liga em fachada alguma antes de 14/14 conferidas; linha
divergente é corrigida ou retirada antes; não se liga parcialmente. Nenhuma linha é dada por verificada agora
(10 sem captura no repositório; 4 só por citação em outro ato, que não substitui a epígrafe). Travas na 69a:
`_cite` removido de `verify.py` (volta na 5.7 com validação de correspondência com a entrada e o opt-in) e teste
que falha se `service.py` ligar o opt-in.

**Pendência nominal (5.7):** epígrafes de Código Penal, Código de Processo Penal, CLT, CTN, ECA, Estatuto da Cidade,
LINDB, CTB, Código Eleitoral, Lei de Improbidade Administrativa, Estatuto da Pessoa Idosa, Marco Civil da Internet,
Código Penal Militar e Código de Processo Penal Militar.
