# 0102 - Citação composta e inciso em romano não canônico não confirmam dispositivo

Status: aprovada. Decisor: Fable (por delegação do titular), 04/12/2026. Continua a 0094 (marcas defensivas do
extrator: `complemento_de_dispositivo_apos_a_norma`) e segue a linha conservadora da 0091: na dúvida, a ferramenta
não confirma.

## Problema

O colega estpoc (issue #67, §1 e §2) mostrou que `extract` emitia como `exata` um caminho que o texto não escreveu:

- **Citação composta.** `art. 4º e art. 8º, § 2º da Lei nº 8.069/1990` saía `art4.par2` (o parágrafo do art. 8º
  pendurado no art. 4º); `art. 4º e art. 8º da Lei nº 8.069/1990` saía só o art. 4º, metade do que foi citado.
- **Inciso em romano não canônico.** `art. 88, inciso IIV` saía `art88.inc5`; `art. 88, IIII`, `art88.inc4`: o
  conversor de romano aceitava o que a numeração romana não escreve.

Reproduzidos na main (1.4.0a13) pela triagem da Task 0.2: nenhum commit posterior à 1.4.0a10 tocou `citation.py`.

## Decisão

1. **Citação composta.** Se o `raw` da citação escreve `art. N` mais de uma vez e o caminho tem parágrafo, inciso ou
   alínea, ou se saíram menos citações do que artigos escritos, a citação deixa de ser `exata`: `confidence` vira
   `provavel` e `flags` ganha `CITACAO_COMPOSTA` (`"citacao_composta"`).
   Conta-se cada ocorrência, com ordinal e sufixo (`art. 4º-A` não é `art. 4º`). Repetir o artigo com
   dispositivos distintos (`art. 109, inciso I e art. 109, inciso II`) é composição; a repetição literal
   (`art. 4º e art. 4º`) também rebaixa, recusa em excesso aceita por ser rara e fail-closed. Na rodada 1
   da auditoria a contagem passou a artigos distintos, o que liberou `art109.inc1` como `verified` na
   composição do mesmo artigo (rodada 2, bloqueador); a contagem por ocorrência é a correção.
2. **Inciso não canônico.** A guarda confere o grupo do match que efetivamente originou o inciso contra
   `int_to_roman(N)`, incluindo a parte romana de componentes com sufixo (`incN-A`). A validação acompanha o
   caminho até a criação da citação; sem origem validada, a citação vira `provavel` com a marca
   `INCISO_NAO_CANONICO` (`"inciso_nao_canonico"`). Romanos de capítulo, alínea ou anexo não validam o inciso.
3. A validação romana roda na associação do dispositivo em `extract`; a guarda de composição roda depois
   da marca da 0094, só sobre citação com caminho e `exata`. O `provavel` da
   citação leva a fachada a `ASSOCIACAO_REQUER_CONFERENCIA`, nunca a `verified`.
4. Não são alcançadas, e continuam `exata`: `arts. 3º e 4º da Lei X` (duas citações), `§ 2º do art. 8º`,
   `art. 1º, § 1º, I, a`, `art. 4º ou art. 8º, inciso II, da Lei X` (o trecho da citação é só o do segundo
   artigo), `ART. 150, VI, C` (alínea em maiúscula não é inciso) e `inciso I do caput do art. 16`.

## Fundamento

1. **Só restringe.** A regra só troca `exata` por `provavel` e acrescenta marca; não cria caminho, não move texto e
   não toca `service.py`, `verify.py`, MCP ou contrato. Não pode produzir `verified` a mais, desde que a contagem seja por ocorrência (ver item 1 da Decisão). A triagem sondou doze
   formas corretas de citar: nenhuma mudou, exceto `art. 186 e art. 927, parágrafo único, do Código Civil`, que
   emitia o parágrafo do art. 927 no art. 186 (o caminho errado, que é o objetivo corrigir).
2. O caminho confirmado tem de ser um dispositivo que o texto escreveu (regra 1 do AGENTS.md: `verified` exige
   âncora reproduzível e confronto efetivo).
3. Simetria com a 0094: lá o `provavel` vem de complemento do dispositivo depois da norma; aqui, de composição ou
   de romano que o texto não escreve.

## Fica de fora (N1 da triagem; Task 2.4 da 1.4.0 final)

Casos que o PR #68 declara deixar de fora e que ainda confirmam errado, registrados em
`tests/test_citacao_composta_pendencias_n1.py` como `xfail(strict=True)`:

- `arts. 3º e 4º, § 1º, da Lei nº 8.069/1990`: distribui o § 1º aos dois artigos (`art3.par1` exata);
- `art. 5º, inciso lxxviii, da Constituição Federal`: romano minúsculo; o inciso some e sai `art5` exata;
- `art. 5º, inciso II e inciso III, alínea a, da Constituição Federal`: a alínea vai ao inciso II (`art5.inc2.ali-a`);
- `art. 5º, LV, e art. 93, IX, da Constituição Federal`: o primeiro artigo desaparece sem aviso (só `art93.inc9`;
  `total_detectado` não acusa). Defeito já presente na main, não introduzido pelo PR.
- `art. 4º e art. 8º e 9º da Lei nº 8.069/1990`: sai `art4` e `art9`, omitindo `art8` sem aviso.

A Task 2.4 os resolve; o `xfail` estrito obriga a remover a marca quando isso acontecer. A contagem por `span` igual
em `work_cites` (`citacoes_no_trecho`) não prova cobertura da lista: o último caso demonstra a limitação.

## Autoria

Defeito e correção do colega estpoc (issues #67, PRs #68), incorporados sobre a 1.4.0a13 com testes (30 casos do PR)
e esta decisão, que faltava (AGENTS.md, regra 8).

## Testes

`tests/test_citacao_composta_e_inciso_invalido.py` (PR #68); `tests/test_citacao_composta_pendencias_n1.py`
(pendências N1 e duas formas legítimas que não podem ser rebaixadas);
`tests/test_citacao_composta_fachada_com_fonte.py` (com fonte: a simples dá `OBRA_E_CAMINHO_OK`, a composta
`ASSOCIACAO_REQUER_CONFERENCIA`).
