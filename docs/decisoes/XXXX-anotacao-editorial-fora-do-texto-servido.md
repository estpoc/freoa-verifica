# XXXX — Anotação editorial fora do texto servido por padrões aditivos

Data: 2026-12-05. Task 3.7a (N4), parser 1.2.9, derivados 10.

## Problema e decisão

O Planalto contém notas editoriais que o parser 1.2.8 conserva no texto servido,
incluindo `(Regulamento)`, inclusão sem `pela` e o erro `Redação da pela`.
Reconhecê-las não autoriza reinterpretar os padrões legados: eles contêm sinais
temporais cuja perda permitiria confirmação indevida. As dez entradas de
`_ANNOT_PATTERNS` permanecem idênticas em tipo, expressão, flags e ordem.

Adicionam-se padrões separados com gramática fechada:

- A1: `(Regulamento)`, permitindo somente espaços em volta da palavra.
- A2: `(Incluíd[oa]s? ATO DATA)`, com referência do ato no grupo 1, sem `pela/pelo`.
- A3: `(Redação da pel[ao] ATO DATA)`, com referência do ato no grupo 1.
- A4: `(Vide: REM)` ou `(Vide REM)`, incluindo o parêntese literal `(ementa)`.
- A5: cauda aberta ancorada no fim: `Redação dada/da`, `Incluíd[oa]`,
  `Acrescid[oa]` ou `Renumerad[oa]`, opcionalmente `pela/pelo`, seguido de ato;
  ou `Vide` com dois-pontos opcionais seguido de remissão. A data pode estar partida.

ATO exige espécie enumerada (Lei, Lei Complementar, Lei Delegada, Decreto,
Decreto-Lei, Decreto Legislativo, Emenda Constitucional, Emenda Constitucional de
Revisão, Medida Provisória, Resolução, Portaria, Instrução Normativa, Ato
Complementar, Ato Institucional ou Convênio), `nº/no/n°` e número
`\d[\d.\-]*`. DATA admite somente `, de AAAA`, `, de D de MÊS de AAAA`,
`, de D.M.AAAA`, `, D.M.AAAA` ou `/AAAA`. Mês é enumerado.
REM admite indicação opcional de artigos, com ordinal e sufixo de letra,
listas por vírgula, `e` ou `a`, seguida de `da/do`, ATO, `(ementa)` opcional e DATA.
Não há campo de prosa livre. Datas partidas admitem prefixos numéricos e os
tokens enumerados da data, sem consumir comandos ou ressalvas.

## Extração e preservação

A1–A4 removem antes dos legados, evitando o resíduo produzido pelo `vide` lazy
no parêntese de `(ementa)`. Todos os padrões continuam anotando sobre o texto
original: inclusive a anotação parcial que o legado produziria nesse caso.
Essa ordem de remoção não determina a ordem das anotações: nos dois extratores,
as anotações legadas precedem as aditivas, preservando sua ordem relativa e seus
campos. O consumidor temporal escolhe a primeira anotação de inclusão ou redação;
uma nota aditiva não pode substituir essa precedência e neutralizar uma restrição
legada, independentemente da posição das notas no texto (D5, rodadas 2 e 3).
Ao concluir a redação, depois de todas as associações entre nós HTML, uma partição
estável desloca as anotações exclusivas de A1–A4 e as notas A5 para o fim. A identificação
exige casamento integral de tipo e texto com o aditivo e ausência de casamento
integral com o legado. Notas legadas e suas duplicatas reconhecidas pelos dois
grupos preservam os campos e a ordem relativa; a garantia vale também para notas
em parágrafos separados ou anexadas depois do corpo do dispositivo.
A5 remove por último. Se um legado terminar no `(ementa)` interno de uma cauda
A5, sua anotação é mantida e a remoção desse trecho é adiada para A5, que remove
a cauda inteira. A cauda é reconhecida no original e protegida durante as remoções
anteriores: uma nota repetida não pode apagar sua abertura, e remover uma nota
interna não pode fabricar uma cauda A5 que não existia no original. A extração
final opera sobre o texto limpo com a cauda original preservada.

A cauda A5 terminada em ano de quatro dígitos recebe `nota_sem_fecho`, sem marca.
As demais recebem `nota_truncada`; a anotação origina
`NOTA_EDITORIAL_TRUNCADA`, com escopo de dispositivo, depois da remoção do texto.
Abertura editorial fora de A5 permanece no texto e recebe a mesma marca, mesmo
terminando em ano. Formas abertas de revogação, veto e regulamento não são removidas;
`(Vigência encerrada)` e regulamento sem parênteses também permanecem.

O comportamento legado fora dos aditivos continua sendo o da main. Não se
estreitam suas formas com ressalvas, referências judiciais ou espécies livres.

## Limite e validação

`nota_sem_fecho` não carrega sinal temporal. Esse limite permanece e será tratado
na Task 3.7b; esta decisão não altera `temporal.py` nem o critério de `verified`.

Os testes congelam os padrões legados, confrontam texto e vigência com
`MemoryResolver`, cobrem ressalvas e comandos, notas cortadas, a classe mista de
oito famílias legadas × A1–A4 × cinco dispositivos × duas posições, as três provisões
reais e as formas legadas. Sintéticos são gerados por `_html`, sem rede e sem home
real. Nenhuma fixture é alterada. A medição contra `origin/main` abrange as seis
fixtures Planalto: apenas Lei 6.385 art. 6º, CC art. 698 parágrafo único e Lei 6.404
art. 124 § 1º mudam de texto; todas as anotações antigas permanecem por dispositivo
e os `Issue`s são idênticos. Evidências e contagens constam do relatório da task.

## Redação mista e invariante de preservação (D5, rodada 3; decisão do Fable)

Task 3.7ax. A gramática A1–A5 e os padrões legados permanecem inalterados.
Anotação nova é aquela de tipo `nota_sem_fecho` ou `nota_truncada`, ou para a qual
`_anotacao_exclusivamente_aditiva` é verdadeiro. As demais são legadas.

**R7.** Nos dois caminhos de redação mista, sejam P as anotações do parágrafo
completo e V as da parte viva. Um único utilitário escolhe legadas(P), se não
vazia, ou legadas(V), em caso contrário, preservando a escolha da main.
Acrescenta novas(P) e novas(V), nessa ordem, sem repetir `(kind, raw)` e sem
reconstruir ou perder campos. A redação riscada continua sem anotações.
Em particular, uma nota aditiva em P não pode suprimir uma nota temporal que
só se forme em V; uma legada em P continua excluindo as legadas exclusivas de V.

**R8 — I1.** Para toda redação existente na main e no incremento, a lista de
anotações da main é subsequência da nova, com todos os campos e a ordem relativa
preservados. Se a main contém `incluido` ou `redacao_dada`, a primeira anotação
desses tipos continua sendo a mesma. Toda Issue da main permanece. O texto só
pode diferir pela retirada integral de trechos da gramática A1–A5.
A marca legada de cauda truncada conserva também seu detalhe anterior à remoção,
em redações mistas, não mistas e continuações. O contexto guarda esse texto por
redação até a avaliação final da sentinela; a marca não depende de o texto servido
ainda conter a cauda, nem é emitida antecipadamente para redação superada.

**R9.** A preservação abrange fonte órfã e escolha da primeira nota, parágrafo
só com nota, rubrica, continuação e os dois caminhos mistos. Nota exclusivamente
aditiva não participa da escolha da primeira nota nem antecipa a divisão do corpo
da fonte órfã: essas decisões usam o texto e as notas legadas, e A1–A5 são removidas
depois da mesclagem. Assim, conserva-se inclusive a origem das marcas de cauda.
Nota exclusivamente
aditiva em parágrafo próprio associa-se ao dispositivo anterior, como a nota
legada; a reclassificação de uma linha centrada composta apenas por A1–A4 é
registrada no relatório. As medições usam também o parser real da main carregado
em memória, pois desligar A5 na r3 mantém sua sentinela nova e não reproduz a
sentinela da main para caudas terminadas em ano. Esse limite do oráculo não
autoriza perder Issues reais nem atribuir marca própria a `nota_sem_fecho`.
