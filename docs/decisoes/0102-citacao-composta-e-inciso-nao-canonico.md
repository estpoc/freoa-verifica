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

## Adendo: resíduos N1 e citação única N2 (Task 2.4)

A Task 2.4 cobre os casos anteriormente excluídos, sem ampliar a gramática exata.
Os sete casos N1 em `tests/test_citacao_composta_pendencias_n1.py` passam a testes
normais, preservando suas asserções e as duas formas legítimas obrigatórias.

- Mais de uma ocorrência de artigo rebaixa mesmo quando o número de saídas coincide:
  `art. 4 e art. 8 e 9` pode emitir dois caminhos e ainda omitir o intermediário.
- Lista de artigos com subdivisão compartilhada rebaixa; não se distribui um parágrafo
  como exato a todos os artigos de `arts. 3º e 4º, § 1º`.
- Listas de incisos, inclusive com rótulo compartilhado (`inciso I e II`,
  `inc. II, III`, `incisos I, II e III`) e sufixos, rebaixam com `citacao_composta`;
  não se exige repetir o rótulo para detectar a composição. Listas sem rótulo
  também rebaixam: conjunção entre romanos ou vírgula seguida de romano com duas
  ou mais letras; preserva-se a alínea em `VI, C`. A alínea não pode
  ser confirmada no primeiro inciso quando foi escrita depois do segundo.
- Romano minúsculo ou de caixa mista, com ou sem rótulo, perdido na conversão
  rebaixa com `inciso_nao_canonico` (incluindo `iI` e as combinações de `LXXVIII`);
  a guarda não normaliza nem promove o inciso.
- Na rodada D5 r3, a guarda sem rótulo cobre todas as combinações de caixa de
  romanos com duas ou mais letras. Uma letra solta ainda pode ser alínea;
  `ART. 150, VI, C` conserva a confiança anterior.
- Alíneas concorrentes no mesmo nível rebaixam com `citacao_composta`, inclusive
  letras soltas, aspas, rótulos abreviados e repetições. Depois de retirar o inciso
  efetivamente selecionado, `I, C, alínea a` contém duas alíneas: não se confirma C
  ignorando a explícita posterior. A ordem inversa também rebaixa. A contagem usa
  fronteiras de palavra para preservar `inciso I do caput do art. 16`.
- Um artigo anterior descartado, ligado por `e` e separado apenas por tokens de
  dispositivo, rebaixa com `citacao_composta`. Abrange o primeiro artigo com inciso,
  ordinal antes de sufixo e caput omitido. A guarda não atravessa prosa nem `ou`.
  A leitura dos tokens é sequencial: dígitos seguidos de prosa inválida não podem
  provocar retrocesso exponencial. Há regressão de extração em processo com prazo limitado.
- Em `parse_one`, escolher uma obra sem caminho quando a extração também tem um
  dispositivo deixa a obra `provavel`, com `dispositivo_nao_selecionado`. Preserva-se
  a seleção anterior, sem confirmar o artigo descartado. Caso literal do issue #67:
  `Lei nº 6.404, de 1976 (art. 999 da LSA, § 2º)`.

Somente confiança e marcas mudam; caminhos, spans e textos continuam os anteriores.
Na rodada D5 r2, o confronto com captura real demonstrou que `verify.verificar`
ignorava essas marcas, embora a fachada já as respeitasse. A guarda de saída e
persistência do verificador passa a abranger `citacao_composta`,
`inciso_nao_canonico` e `dispositivo_nao_selecionado` quando a confiança é
`provavel`: identidade confirmada vira `unknown`, texto `not_assessed` e temporal
`unknown`, com `ASSOCIACAO_REQUER_CONFERENCIA`. Evidências e estados já negativos
são preservados. Esta correção alcança `verify.py`, além do escopo inicial de
`citation.py`, para fechar o `verified` indevido reproduzido pela auditoria.
`ART. 150, VI, C, DA CONSTITUIÇÃO FEDERAL` e `inciso I do caput do art. 16`
continuam exatas. Uma obra citada sozinha também conserva a confiança anterior.
A reconstrução integral das listas e a ampliação da gramática ficam de fora: resíduos
ambíguos exigem conferência. O adendo implementa o critério conservador delegado
na Task 2.4; não declara concluída a auditoria independente do delta.

## Cobertura total

Task 2.4w: modelo fechado adjudicado pelo Fable. Esta seção prevalece sobre
as heurísticas históricas acima. A implementação separa `_lexico_cobertura`,
`_agrupar_cobertura`, `_verificar_span`, `_verificar_vizinhanca` e
`_verificar_entrada`, chamadas por `_verificar_cobertura`.

### Princípios

P1. A cobertura só altera citação de norma que chega `exata`. Nunca promove,
nunca muda caminho, obra, superfície ou span; não acrescenta flags à que já
chega `provavel`.

P2. O caminho confirmado deve ser o que o texto escreveu para aquela citação.
Referência não emitida pelo extrator é perda de cobertura, não confirmação.

P3. A suíte preexistente é o piso. Uma forma que teste de `origin/main` exige
exata ou sem flags conserva o comportamento anterior por regra estreita,
identificada abaixo pelo teste. Nenhuma outra exceção é admitida.

### Léxico fechado

Comparação sem caixa nem acento, exceto a exigência expressa de caixa do romano.
OBRA é a superfície reconhecida, opaca. RÓTULO: `art`, `art.`, `artigo(s)`,
`arts.`, `§`, `§§`, `parágrafo(s)`, `inciso(s)`, `inc.`, `alínea(s)`, `al.`,
`letra`, `item`, `itens`, `caput`, `anexo(s)`. Plural fica marcado.

VALOR: número ordinal (`º`, `ª`, `°`), com sufixo opcional, sempre; `único`
após rótulo de parágrafo; número sem ordinal apenas após rótulo ou em
continuação. Romano é palavra inteira de I/V/X/L/C/D/M, com sufixo opcional:
maiúsculo sempre, com minúscula apenas após rótulo ou em continuação. Letra
entre aspas ou parênteses, ou após rótulo de alínea, sempre; letra solta
diferente de a/e/o, sempre. A/e/o soltas somente em continuação e seguidas
de vírgula, fim da janela, fechamento ou do/da/dos/das + OBRA. Continuação
significa outro VALOR anterior separado apenas por vírgula ou coordenação.

SEQUÊNCIA: `seguintes`, `ss.`, `segs.`, `et seq`. FRACO: vírgula, hífen e
demais sinais que não sejam fronteira; do/da/dos/das/de/no/na/nos/nas/em/ao/aos;
o/a/os/as; seu/sua/seus/suas; coordenação e/ou/a/até/c/c/bem como/combinado com.
FRONTEIRA: ponto que não seja abreviatura, interrogação, exclamação, quebra
de parágrafo, travessões —/– (R15) e PROSA. PROSA é qualquer outra palavra.
Tokens fracos sozinhos nunca rebaixam a vizinhança.

### Grupos e condições

Rótulo de artigo abre grupo novo, salvo ordem ascendente com do/da/no/na
imediatamente antes e grupo corrente apenas com átomos abaixo de artigo.
Grupo com artigo é de artigo; sem ele é órfão. Rótulo define o nível;
sem rótulo, romano é inciso se o grupo ainda não tem inciso, letra única
é alínea. Ambiguidade rebaixa.

C1. No span de `extract` e `parse_one`: exatamente uma OBRA e um grupo,
no máximo um átomo por nível, rótulos singulares, nenhuma coordenação,
SEQUÊNCIA ou PROSA entre átomos. Sinais somente vírgulas e aspas/parênteses
emparelhados em torno da letra de alínea. Caminho reconstruído igual ao emitido.
Romano não canônico ou minúsculo: `inciso_nao_canonico`; lista, plural ou
coordenação: `citacao_composta`; demais resíduos: `residuo_de_dispositivo`.
Exceção só em `extract`: lista pura de artigos sob um rótulo, ligada por
vírgula/e, se o conjunto emitido no mesmo span e obra igualar o reconstruído.

C2. Em `extract` com caminho: percorrer FRACOS dos dois lados até FRONTEIRA,
outra OBRA ou span de outra citação emitida. RÓTULO, VALOR ou SEQUÊNCIA
alcançados rebaixam com `residuo_de_dispositivo`. Tolera-se somente grupo
vizinho de artigo com rótulo explícito, quando a própria citação também tem
esse rótulo e o separador contém e/ou/c/c/bem como/combinado com, sem
parêntese, colchete ou chave. Vizinho não emitido é perda de cobertura (P2).
Fracos restantes antes da fronteira não rebaixam.

C3. Em `extract` sem caminho: mesmo percurso; átomo alcançado produz
`dispositivo_nao_selecionado`. Sem átomo, símbolos/prosa não alteram confiança.

C4. Em `parse_one`: C1 mais entrada inteira. PROSA e fim de oração não
delimitam a procura de átomos externos. RÓTULO, VALOR ou SEQUÊNCIA fora do
grupo rebaixam, sem tolerância C2. Duas obras distintas produzem
`citacao_composta`; superfícies repetidas da mesma obra não. Sem caminho,
qualquer átomo dá `dispositivo_nao_selecionado`. Uma obra, sem átomo, com
prosa ou símbolos permanece exata (adjudicado).

C5. Reescrito por R-G abaixo. A guarda distingue confronto bruto da
finalização e aplica a recusa antes de gravar o recibo SQLite.

C6. Nenhuma promoção nem mudança de caminho/obra exatos contra `citation.py`
de `2b1a377d32fef9314d7b474d9ee53e5e02b10154`. Somente o gerador lê Git;
T4 lê a fixture sintética e não usa Git nem rede. A fixture inclui matriz,
controles, T7, T9–T11, literais anteriores e corpus R15; nunca é editada à mão.

### Formas adjudicadas por teste anterior

- `tests/test_apelidos_de_uso_corrente.py::test_padrao_desligado_e_identico_ao_da_base[arts. 3º e 4º da Lei nº 8.069/1990]`:
  por P3, `parse_one` conserva `art3`, `exata` e flags vazias somente
  para a sequência de tokens `arts.`, `3º`, `e`, `4º`, `da`,
  `Lei nº 8.069/1990`. Exige lista pura e caminho selecionado `art3`.
  Só vale com `apelidos_novos=False` (R-F).
  A entrada inteira continua sendo examinada por C4; complemento externo
  não é dispensado. Não se estende a outras obras, artigos ou listas.
- `tests/test_cf_adct.py::test_extrator_adct` e
  `tests/test_cf_adct.py::test_verifica_cf_art60_trecho_adct_nao_verified`:
  a superfície ADCT (ou seu nome por extenso) conserva o prefixo `adct/`
  ao reconstruir o caminho; não se troca pela parte permanente da Constituição.
- `tests/test_r14.py::test_same_norm_scope` e
  `tests/test_r15.py::test_all_audit_cases[C019/C080]`: `do Capítulo` seguido
  de romano dentro do span qualifica o artigo, sem componente no caminho.
- `tests/test_r15.py::test_canonical_case[P0444/P0888/P1332/P1776]`:
  um único artigo ligado por `e` ao seu único caput não é lista de dispositivos.
- `tests/test_0094_citacao.py::test_formas_sem_complemento_continuam_exatas`:
  `art. 5º da CF/88, caput` conserva `art5`; a tolerância é restrita ao
  caput posterior sem delimitadores, após vírgula, nesse artigo da Constituição.
- `tests/test_apelidos_de_uso_corrente.py::test_padrao_desligado_e_identico_ao_da_base[art. 5º do CPC: “Leia a CLT agora.”]` e
  `tests/test_apelidos_de_uso_corrente.py::test_padrao_desligado_e_identico_ao_da_base[art. 1º do CPC e art. 2º do Código Penal]`:
  somente com opt-in desligado: lado externo associado exclusivamente a
  um apelido inativo, com um só grupo de artigo explícito, sem prosa,
  fronteira, plural, resíduo ou nível duplicado, é ignorado inteiro;
  apelido inativo separado da citação por PROSA ou FRONTEIRA não conta
  como segunda obra. Esta segunda forma não dispensa átomos externos.

### Rodada 5 — adjudicações do Fable de 12/12/2026

R-A. `_verificar_cobertura` e `_verificar_entrada` recebem `apelidos_novos`.
Em `parse_one`, obra é a identidade de cada token OBRA em toda a entrada,
sem exigir contexto normativo. Resolve-se a superfície por extração de base
da própria superfície, `_ALIAS_SURFACE_MAP`, `ALIASES` e `ALIASES_NOVOS`;
sem resolução, usa-se a forma dobrada. Duas identidades distintas dão
`citacao_composta`; superfícies da mesma obra não rebaixam por esta regra.
Com opt-in ligado, não há exceção para apelidos novos: seus átomos externos
também passam por C4. Desligado, só se aplicam as duas formas P3 descritas
acima. Apelido sem grupo próprio ligado apenas por fracos, coordenação ou
sinais nunca é dispensado: `Lei 6.404/1976 e CLT`, `art. 109 da Lei
6.404/1976 e ECA` e `art. 109 da Lei 6.404/1976, CTN` são compostas nos
dois modos. Não há outras exceções novas.

R-B. O léxico aceita vírgula, ponto e vírgula, barra e coordenação como
separadores de continuação. Número sem ordinal também é VALOR quando
antecede, por esses separadores, rótulo abaixo de artigo (parágrafo, inciso,
alínea, item). As letras soltas `a`, `e`, `o`, em qualquer caixa, também são
VALOR quando antecedem outro VALOR letra pelos mesmos separadores.
A antecipação examina somente os dois próximos tokens; custo linear,
sem regex de formas ruins fora do léxico.

R-C. Número sem ordinal, sem rótulo, fora de continuação e antecipação não
é átomo. A adjudicação dos casos T1 sem rótulo permite obra exata sem
caminho, mas nunca caminho exato.

R-D. Prosa sem átomo não rebaixa em `extract` nem em `parse_one`, com ou
sem caminho. `art. 100 da Lei 6.404/1976 zebra` e `zebra art. 109, inciso
II, da Lei 6.404/1976` conservam o comportamento da base.

R-E. P1 permanece: a cobertura não acrescenta flags a citação já provável.
`Lei 6.404/1976, §§ 1º e 2º` continua sem caminho e provável; a guarda de
finalização impede sua confirmação e gravação como verified.

R-F. A lista congelada `arts. 3º e 4º da Lei nº 8.069/1990` só conserva
`art3 / exata / []` com opt-in desligado. Ligado, fica provável com
`citacao_composta`. A guarda do verificador recusa confirmação parcial
nos dois modos; com caminho selecionado vale R-H.

R-G. Disparo exige identidade verified e citação de norma. Com qualquer
valor de `persistir`, dispara para flag de `FLAGS_CONFIANCA_CITACAO`
(incluindo `complemento_de_dispositivo_apos_a_norma`) ou lista exata
adjudicada: a extração da superfície emite mais de um par obra/caminho,
salvo caminho selecionado de lista pura (R-H).
Somente na finalização (`persistir=True`), também dispara para toda norma
provável, mesmo sem flags. O regime é passado explicitamente a `_persist`,
sem estado global mutável. Com `persistir=False`, norma provável sem flag
de cobertura devolve o confronto bruto da main; a fachada aplica a 0016,
com identidade unknown e confronto proposto dentro de `conferencia`.

No disparo, identidade vira `unknown / ASSOCIACAO_REQUER_CONFERENCIA`.
Texto verified ou not_assessed vira `not_assessed` com o mesmo motivo;
conclusão negativa de texto fica. Temporal vira unknown com o mesmo motivo,
salvo status no conjunto fechado `{unknown, unavailable, ambiguous,
revogado}`, que preserva estado e motivo. `vigente_na_fonte` não sobrevive.

R-H. O disparo "lista exata adjudicada" de R-G pune a confirmação da lista
pelo primeiro caminho. Ele não se aplica quando valem todas:

1. o chamador selecionou o caminho: `verificar` recebeu `_path` não nulo
   (só `verificar_texto` o faz, com a referência conferida do issue #76);
2. a citação selecionada é `exata` e não tem flag de `FLAGS_CONFIANCA_CITACAO`;
3. todos os itens com caminho de `extract(c.raw)` têm a mesma obra da
   citação selecionada;
4. exatamente um desses itens tem o caminho selecionado.

Faltando qualquer condição, R-G dispara como hoje. Os outros dois disparos
de R-G (flag de confiança; norma `provavel` na finalização) não mudam e
valem também com caminho selecionado. Sem `_path`, nada muda: `verificar`
direto e `verificar_citacao` de lista continuam recusando, inclusive a lista
ECA congelada (R-F). Com caminho selecionado, a lista ECA é confrontada
artigo a artigo como qualquer lista pura.

### Fica de fora

O extrator não amplia sua gramática nem emite o vizinho tolerado por C2.
Átomo atrás de prosa em `extract` fica fora da janela. Obra sem átomo com
símbolos não perde confiança. `art. 4º-A` permanece recusado, sem promoção
do caminho truncado. `art. 100, VIII` não confirma: a captura real o marca
revogado, e a guarda temporal permanece intocada.

As divergências da rodada 3 foram adjudicadas por R-A a R-G. Número
sem rótulo, fora da continuação e antecipação, pode conservar obra exata
sem caminho (por exemplo, `100 e 101 da Lei 6.404/1976`). Prosa sem átomo
não rebaixa. As formas P3 com opt-in desligado e o confronto bruto dentro
de `conferencia` são limitações conhecidas do issue #67, não prova de
cobertura integral. A suíte integral offline permanece gate do CI.

### Rodada 6 — adjudicações do Fable de 13/12/2026

No modo ligado, R-A/N3 prevalecem sobre a igualdade de `parse_one` com a
base. O teste de interferência exige igualdade com a base no modo
desligado. No modo ligado, admite apenas rebaixamento de `exata` para
`provavel`, com flags não vazias contidas em `FLAGS_COBERTURA`, sem
qualquer outra diferença, nestas seis entradas fechadas:

- `art. 4º do ECA, art. 5º do CPC`;
- `art. 5º do CPC: “Leia a CLT agora.”`;
- `art. 5º da Lei nº 8.069/1990, c/c art. 4º do ECA`;
- `art. 1º do CPC e art. 2º do Código Penal`;
- `art. 186 do Código Civil, ECA, art. 4º`;
- `art. 5º da Constituição Federal, CLT, art. 7º`.

As seis formas são recusas em excesso no modo ligado, a rever na Task 5.7.
Nenhuma outra entrada admite diferença nesse teste.

T5 admite o confronto bruto de R-G com `persistir=False` somente para
norma `provavel`, sem caminho e sem flag de `FLAGS_CONFIANCA_CITACAO`,
com identidade `verified / OBRA_OK_SEM_CAMINHO` e texto e temporal
`not_assessed`. O `run_id` permanece nulo em todas as entradas.
Com `persistir=True`, T5 exige identidade diferente de `verified` e
temporal diferente de `vigente_na_fonte`, tanto na resposta quanto no
recibo SQLite. N7 exige, pela fachada sem trecho, identidade
`unknown / ASSOCIACAO_REQUER_CONFERENCIA` e temporal `unknown`, na
resposta e no recibo, sem confirmação fora de `conferencia`.
R-A a R-G permanecem inalteradas; estas adjudicações compatibilizam os testes.

### Rodada 7 — adjudicação do Fable de 13 e 14/12/2026

A r5 fez o disparo de lista alcançar o item que `verificar_texto` confere
individualmente. `tests/test_r12.py::test_list_each_provision_is_actually_checked`
e `tests/test_r12.py::test_read_only_verification_preserves_database` são o
piso (P3). R-H restaura o comportamento da main sem reabrir a recusa da
lista conferida só pelo primeiro caminho. A seleção chega à guarda por
parâmetro explícito. A lista ECA congelada é o caso que prova a recusa
sem seleção.


## Autoria

Defeito e correção do colega estpoc (issues #67, PRs #68), incorporados sobre a 1.4.0a13 com testes (30 casos do PR)
e esta decisão, que faltava (AGENTS.md, regra 8).

## Testes

`tests/test_citacao_lista_caminho_selecionado.py` (R-H, casos H1 a H8).

`tests/test_citacao_composta_e_inciso_invalido.py` (PR #68); `tests/test_citacao_composta_pendencias_n1.py`
(pendências N1 e duas formas legítimas que não podem ser rebaixadas);
`tests/test_citacao_composta_fachada_com_fonte.py` (com fonte: a simples dá `OBRA_E_CAMINHO_OK`, a composta
`ASSOCIACAO_REQUER_CONFERENCIA`).
