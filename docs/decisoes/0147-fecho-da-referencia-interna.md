# 0147 — Referência interna: guarda e isolamento por citação

Decisor: Fable. Data: 15/12/2026. Decisão superveniente t76guardaf, por ordem
do titular, incorporada à task 76f. A implementação não constitui aprovação D5.

## Origem e vínculo

A referência interna nasce exclusivamente de `extract(texto)` em
`verificar_texto`. O teste estrutural da issue 76 prova que só esse método
define o contexto e só a fachada pública entrega a referência ao privado.
Revisa-se a exigência de validação adicional de span: a origem é garantida por
construção e por teste estrutural; raw e caminho continuam conferidos pela
guarda preexistente. `_cite` e `_path` não integram a API pública.

## Predicado e invariantes

Depois da seleção isolada pelo caminho, antes da resolução, uma extração com
obra diverge quando sua obra difere da referência, ou quando seu caminho
difere e a referência não requer conferência. A divergência levanta
`_ReferenciaDivergente`, subclasse privada de `ValueError`, em um único ponto.
A guarda anterior conserva `ValueError` puro.

I1a exige igualdade de obra no momento da entrega à resolução, antes da
promoção de ano na saída. I1b exige igualdade de caminho, salvo referência
de conferência: nesse caso, a entrada exige conferência e nenhuma dimensão
pode ser `verified`. I3 continua exigindo que a obra da captura seja a obra
relatada, sem tolerância. Confirmação exige resolução observada e captura
não vazia, autenticada e ligada à obra no acervo.

A ressalva de caminho preserva a decisão 0016. Na sonda do Fable, das 5.383
referências com obra, 5.284 tinham obra/caminho iguais, 50 não tinham extração
isolada (`raw=CC`) e 49 divergiam no caminho, todas `provavel`; nenhuma
divergia na obra. Comparar o ano após promoção confundiria momentos distintos.

## Isolamento e recibo

`verificar_texto` captura apenas `_ReferenciaDivergente` no bloco da chamada
à fachada. A entrada usa `_finalizar`, com `identity: unknown`, motivo
`REFERENCIA_DIVERGENTE`, evidências vazias; `text` e `temporal` começam como
`not_assessed` com o mesmo motivo; support mantém `SUPPORT_NOT_ASSESSED`.
O resultado tem recibo recuperável e participa de total/total_processado.
Mapeia-se para `indisponivel`, ou para `requer_conferencia` quando aplicável,
sem criar estado contratual. Outro `ValueError` continua propagando.

O `except SourceUnavailable` que já existia na autenticação de negativas
permanece intocado: a exclusividade da nova captura refere-se ao `try` da
fachada. `_REFERENCIA_DE_TEXTO` sempre é restaurado pelo `finally` existente.
Não se alteram `_finalizar`, contratos, MCP nem REST.

Com a concordância do titular em 15/12/2026, amplia-se a exceção ao congelamento
de 15 para até 28 linhas não vazias acrescentadas, em três trechos (classe,
guarda, except), sem remover nem alterar linha existente. Se `_finalizar`
acrescentar capture_id à divergente ou produzir temporal fora de
`not_assessed`/`unknown`, a execução para e retorna ao Fable.

## Corpus, diferencial e interfaces

O corpus anterior perdido é substituído pelo gerador determinístico sintético
`tests/corpus_verificar_texto.py`, semente 76, 4.756 textos, SHA-256
`084292cf5c2f40d73d8ac41ddde97c89afd91103b1ef31c6b9c05431b8edc8ac`.
Os cenários usam home isolado e rede proibida: A vazio, B com capturas reais
LSA/RCVM e C igual a B com data 2026-12-01 (a fachada não expõe gate de apelidos).
O teste confere cobertura de referências, resolução e evidência; mutações
de perda total, confirmação sem resolução e confirmação sem captura devem falhar.

O script diferencial executa o mesmo corpus nas duas árvores em subprocessos,
normalizando recibos/tempos e identificadores aleatórios de captura/obra por
hash/chave semântica. Diferenças de estado, texto, obra, caminho, evidência ou
flags permanecem visíveis; exit 0 exige zero divergência. Controles com árvores
iguais e alteração plantada verificam o detector. O registro 76-fecho informa
os resultados reais, sem presumir equivalência.

MCP e REST recebem `_cite` e `_path` no corpo: a interface recusa os campos ou
os ignora com resultado igual ao controle. REST GET nas rotas de verificação
é recusado com 405. Divergência plantada entre duas citações válidas deve ser
isolada em Python, MCP e REST, preservando integralmente as vizinhas após
normalização de recibos/tempos.

## Conjunção e limites

A regra 8 autoriza somente acrescentar `residuo_de_dispositivo` quando uma
letra solta antes de `do/da art.` foi lida como alínea. O caso RCVM sem ano
reproduziu negativa oficial de `art3.ali-e`; a marca impede a promoção dessa
associação à confirmação ou negativa definitiva. A alteração de saída deve
aparecer no diferencial, sem exceção no comparador.

A implementação acrescenta esse motivo na rotina restritiva preexistente,
antes de atribuir `so_sem_ano`, somente às referências sem ano. Não se remove
essa flag depois nem se altera a promoção em `service.py`: a referência deixa
de receber uma classificação que seria falsa, pois há outra restrição além
do ano ausente. As restrições preexistentes das referências com ano são
preservadas, inclusive `citacao_composta`.

Zero disparos num corpus sintético não prova zero em texto real; por isso a
divergência é isolada e registrada. Fica para 1.4.1 o achado lateral do Fable:
em `art. 22 da CC e art. 22 da Resolução CVM 160/2022`, uma extração toma
`CC` como inciso romano e produz `art22.inc200`. A grafia artificial do corpus
é preservada e não se altera o extrator para esse achado nesta task.

## Adendo prevalente — t76fimf, Fable, 15/12/2026

A segunda decisão superveniente substitui as condições anteriores incompatíveis.
A entrada divergente passa pelo finalizador com `cite=None` e `citation: None`,
exclusivamente no `except _ReferenciaDivergente`. Isso torna inertes os cinco
pontos que dependem da obra: promoção de ano, situação cadastral, material
histórico, aditivos LexML e cotejo de concordância. O corpo de `_finalizar`
permanece congelado. Entre o disparo e o recibo não há resolução, consulta de
situação nem cotejo, de nenhuma das duas obras.

Identidade permanece `unknown / REFERENCIA_DIVERGENTE`; texto e temporal
permanecem `not_assessed / REFERENCIA_DIVERGENTE`, com evidências vazias.
Não há `capture_id` na entrada nem no recibo, nem aditivos LexML, resolução
presumida, candidatos de dispositivo ou concordância. `parseada`, caminho,
confiança e span conservam a leitura do extrator. O recibo continua recuperável;
somente leitura declara `registro: {gravado: False, motivo: somente_leitura}`.

Na variante provável ou com `preferir_outro_referente`, o bloco de conferência
é construído diretamente com `_bloco_conferencia(cite)`: interpretação proposta
do extrator, `evidencia_disponivel: null` e `confronto_proposto: null`. O motivo
permanece nas dimensões, sem substituição por `ASSOCIACAO_REQUER_CONFERENCIA`.
O mapeamento existente dá `requer_conferencia` à confiança provável.

O diferencial contra `origin/main` admite exatamente 288 diferenças nos mesmos
96 índices por cenário. As condições comuns são: conjunção `a/e` antes do
artigo da RCVM 160 sem ano; caminho `artN.ali-a/e` com a letra do início do raw;
na cabeça, `residuo_de_dispositivo` sem `so_sem_ano`, status
`requer_conferencia`, identidade `unknown / ASSOCIACAO_REQUER_CONFERENCIA`
e nenhuma dimensão `verified`.

- M: 96 em A; só listas `flags` mudam, substituindo `so_sem_ano` pela marca
  restritiva. Estados e demais folhas permanecem iguais.
- N: 96 em B e 96 em C; a base tem `inexistente` e identidade
  `not_found / DISPOSITIVO_INEXISTENTE`; a cabeça tem o estado restritivo acima.

Os demais 4.660 textos por cenário não divergem; contagens de confirmação não
mudam. A direção inversa, índice fora do conjunto, contagem maior ou menor e
qualquer diferença não classificada são bloqueadores. O conjunto de índices
é derivado do corpus fixo, nunca de lista manual. O mecanismo é a supressão
de `so_sem_ano`, que impede a promoção e a negativa de alínea não escrita.

Sem `--admitidas`, o comparador continua listando tudo e retorna 1 quando há
diferenças. Com a opção, lista as mesmas diferenças e acrescenta classe M, N
ou `nao_classificada`, imprime contagens por cenário/classe e retorna 3 apenas
com a distribuição exata. Nunca retorna 0 com diferenças. O diferencial
histórico continua exigindo zero e exit 0, sem a opção.

Limite aceito: `a do art. N` em série única sem ano pede conferência também
quando o autor pretendia uma alínea real sem escrever a palavra “alínea”.
Essa recusa em excesso não autoriza ampliar o diff de `citation.py`.
