# XXXX — Nota de revogação do cabeçalho Planalto

Data: 2026-12-10. Task 5.1ay. Implementação sujeita à auditoria D5.

## Regra e limites

O módulo puro `vigencia_planalto` lê bytes já capturados. Não faz I/O, não
verifica identidade e não atribui `verified`. A saída imutável `Evidencia`
declara somente `revogada`, escopo `obra`, fonte `planalto`, referência de captura,
URL, SHA-256 integral, XPath reproduzível, nota literal com espaços normalizados
e espécie/número/ano do ato revogador. Não declara data de efeito.

- **N1:** HTTPS, host exato `planalto.gov.br` ou `www.planalto.gov.br`, sem
  credencial, caminho `/ccivil_03/`, captura não vazia, limite de tamanho do
  parser e decodificação compartilhada. Só se tolera fallback CP1252 estrito.
- **N2:** no documento inteiro, veto a `script`, `style`, `base`, `noscript`,
  `template`, `object`, `embed`, `iframe`, `frame`, `link` com token
  `stylesheet`, `meta http-equiv` diferente de `content-type`, e qualquer
  atributo iniciado por `on`.
- **N3:** região do início de `body` ao fim do bloco do preâmbulo. Blocos
  terminais `p`, `div`, `td`; cada texto não vazio tem exatamente um dono.
  Texto solto, blocos desconhecidos, repetição ou ordem divergente vetam.
  Normalização colapsa espaços, sem inserir espaços entre fragmentos inline.
- **N4:** cabeçalho institucional opcional, uma epígrafe integral de lei,
  lei complementar, decreto ou decreto-lei com número/data por extenso;
  exatamente uma epígrafe no documento inteiro; MP nunca evidencia.
  N4-U exige também exatamente dois marcadores em cada leitura integral
  definida na Rodada 4, incluído o head; referências no corpo podem abster.
  Uma nota integral `Revogad[ao] pel[ao] espécie nº número, de [dia de mês de]
  ano`, admitindo parênteses externos e ponto final. Notas neutras da lista
  abaixo, sem repetição. Até uma ementa na última célula de linha com pelo
  menos duas células entre epígrafe e preâmbulo: único ponto final ao fim,
  abertura atestada e texto integral pertencente à lista fechada abaixo,
  sem links, parênteses, colchetes ou léxico de dúvida.
  Preâmbulo integral fechado. Nenhuma cláusula livre ou exclusão por prefixo.
- **N5:** apresentação por lista abaixo. Atributo/tag desconhecido veta;
  também `s`, `strike`, `del`, `ins`, `class`, `hidden`, `dir`, `title`.
  Comentários e PI na região vetam. `style` só alinhamento listado e recuo
  de 0 a 100 px (pt não admitido nesta versão). Fundo somente branco no body;
  `font color` hexadecimal de seis dígitos, contraste WCAG >= 3 contra branco.
  `body text/link/vlink/alink` não admitidos. No máximo dois redutores
  `small/sup` na cadeia incluindo o elemento; `sub` não admitido.
  Só Latin básico/Latin-1, NBSP e travessões, excluídos controles e soft hyphen;
  tab/CR/LF são separadores de texto. Bidi e largura zero vetam. Cinto lexical
  de `<s`, `<strike`, `<del` anterior ao fim do preâmbulo independe do reparo DOM.
- **N6:** ano revogador <= ano da captura menos três. Não é cálculo de vacatio.
- **N7:** corpo posterior não classificado, mas `revigor`, `repristin`,
  `restabelec`, `sem efeito` no texto do documento inteiro vetam. A leitura
  para esse veto insere separadores nas fronteiras de blocos HTML e em br/hr,
  mantendo contíguos os fragmentos inline. Conserva também a busca anterior
  sem separadores: a nova leitura somente acrescenta vetos. A restrição de
  caracteres de N5 também vale para o documento inteiro, no texto decodificado
  bruto e no conteúdo textual DOM antes de normalizar espaços. Isso impede
  controles apagados pelo parser e entidades invisíveis de contornar o veto.
- **N8:** sem evidência, sinal anterior ao primeiro bloco iniciado por Art. 1
  produz `Indicio`: `revogad`, `revogaç`, `vigência encerrada`, `cassad`,
  `perdeu eficácia`, `convertid`, `sem efeito`. Motivo único fechado:
  `sinal_cabecalho_nao_resolvido`. Sem sinal, `None`. Falta de indício é abstenção.
- **N9:** consumidor da task 5.1 deve conferir identidade e oficialidade;
  `Indicio` só mapeia para `nao_informada` com aviso. `None` nunca é vigência.
  Não há consumidor de produção neste checkout; integração não faz parte desta task.
- **N10:** as listas de apresentação e os literais abaixo foram conferidos
  nas capturas reais preexistentes. Sintéticos nunca atestam construção nova.

O léxico de dúvida da ementa conserva r3 (`398f535`): ressalv, exceto, salvo,
parcial, revigor, restabelec, vigente, vigência, eficácia, conver[st], cassad,
a partir, produ[çz], mantid, preservad, suspens, vigor, subsist, aplicável,
aplicáveis; acrescenta revog, vide, repristin, efeito, prorrog, inconstitucional,
permanec, continu, segue, vale, válid, alcanç.

## Atestação N4

Identificadores abaixo são de `tests/fixtures/FIXTURES.json`, categoria
`captura_real`; hashes, proveniência e leitura independente estão também em
`tests/gabarito/planalto_cabecalho.toml`. XPaths foram lidos nos bytes por
`decode_html_bytes` e lxml. O reparo DOM faz parte da reprodução.

| Lista/item | Fixture real e XPath |
|---|---|
| Presidência da República; Casa Civil; Subchefia para Assuntos Jurídicos; composição nessa ordem | `planalto_lei_10303_2001`, `/html/body/div/center/table/tr/td[2]` |
| Secretaria-Geral em lugar de Casa Civil; composição Presidência + Secretaria-Geral + Subchefia | `planalto_lei_14430_2022`, `/html/body/div[1]/center/table/tr/td[2]` |
| Mensagem de veto | `planalto_lei_10303_2001`, `/html/body/table/tr/td[1]/a` |
| Texto compilado | `planalto_lei_6404_1976`, `/html/body/table/tbody/tr/td[1]/a` |
| Ementa na célula direita, abertura Dispõe | `planalto_lei_6404_1976`, `/html/body/table/tbody/tr/td[2]` |
| Abertura Altera | `planalto_lei_10303_2001`, `/html/body/table/tr/td[2]` |
| Abertura Institui | `planalto_lei_10406_2002`, `/html/body/table/tr/td[2]` |

Cabeçalho completo, quando presente, precisa de uma das duas composições
atestadas, mesmo se distribuído em blocos. Não se admitem combinações livres,
alternativas cumulativas nem repetição. Texto para impressão e Regulamento
não entram por falta de atestação nesta seleção. Atestar a abertura de uma
ementa não autoriza seu restante: os demais filtros continuam obrigatórios.
A lista de ementas integrais é exclusivamente
`Dispõe sobre as Sociedades por Ações.` — `planalto_lei_6404_1976`,
`/html/body/table/tbody/tr/td[2]`, após normalização de espaços.
Esse texto descreve o objeto da lei e não contém ressalva ou invalidação da
nota. Não se admitem complementos, lacunas ou paráfrases. As aberturas Altera
e Institui continuam atestadas, mas não bastam para admitir qualquer ementa.

Preâmbulos exatos, após normalização de espaços:

1. `O PRESIDENTE DA REPÚBLICA Faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:` — `planalto_lei_10406_2002`, `/html/body/p[2]`.
2. `O PRESIDENTE DA REPÚBLICA, faço saber que o Congresso Nacional decreta e eu sanciono a seguinte Lei:` — `planalto_lei_6404_1976`, `/html/body/font[1]/p[1]`.
3. `O PRESIDENTE DA REPÚBLICA , faço saber que o CONGRESSO NACIONAL decreta e eu sanciono a seguinte Lei:` — `planalto_lei_6385_1976`, `/html/body/font[1]/p[1]`.

Fórmulas presidenciais de decreto e vice-presidente não entram por inferência.
Espécies, meses e sintaxe da nota seguem a gramática expressa N4; não há
captura real positiva de revogação total nas seis fontes disponíveis. Os
positivos são sintéticos declarados, derivados da estrutura real da L6404.

## Atestação N5 e argumento de apresentação

Na tabela seguinte, **A** = `planalto_lei_10303_2001`, **B** =
`planalto_lei_10406_2002`, **C** = `planalto_lei_6385_1976`.
Atestar tag não autoriza os demais atributos existentes na captura original.

| Tag admitida | Fixture/XPath | Argumento sem CSS/script |
|---|---|---|
| html | A `/html` | raiz, sem atributos admitidos |
| body | A `/html/body` | fluxo principal, só fundo branco |
| div | A `/html/body/div` | bloco estático, só centralização |
| center | A `/html/body/div/center` | centraliza sem trocar ordem |
| table | A `/html/body/div/center/table` | tabela estática sem atributos de dimensões |
| tr | A `/html/body/div/center/table/tr` | linha em ordem DOM |
| td | A `/html/body/div/center/table/tr/td[1]` | célula sem spans, largura ou direção |
| tbody | C `/html/body/table/tbody` | agrupamento de linhas |
| p | A `/html/body/div/center/table/tr/td[1]/p` | parágrafo, alinhamento/recuo limitados |
| font | A `/html/body/div/center/table/tr/td[2]/p/font` | fonte Arial e cor contrastante, sem size |
| strong | A `/html/body/div/center/table/tr/td[2]/p/font/strong` | negrito |
| big | A `/html/body/div/center/table/tr/td[2]/p/font/strong/big[1]` | amplia, não oculta |
| br | A `/html/body/div/center/table/tr/td[2]/p/font/strong/br` | quebra estática |
| a | A `/html/body/p[1]/a` | link sem execução; texto preservado, vedado na ementa |
| small | A `/html/body/p[1]/a/font/strong/small` | redução limitada pela contagem de ancestrais |
| sup | A `/html/body/p[1]/a/font/strong/small/sup` | sobrescrito com redução limitada |
| u | A `/html/body/table/tr/td[2]/p/font/u[1]` | sublinhado, não tachado |
| b | A `/html/body/p[2]/font/b[1]` | negrito |
| i | A `/html/body/i[1]` | itálico |
| em | A `/html/body/p[368]/font[2]/em` | ênfase em itálico |
| span | B `/html/html/p[4]/font/span` | inline sem atributos, não altera visibilidade |

| Atributo/valor ou família | Atestação | Restrição/argumento |
|---|---|---|
| body bgcolor #FFFFFF | A `/html/body` | só branco, sem imagem de fundo |
| div align center | A `/html/body/div` | somente center |
| p align center | A `/html/body/div/center/table/tr/td[1]/p` | case-insensitive |
| p align justify | A `/html/body/table/tr/td[2]/p` | alinhamento, preserva ordem |
| p style text-align: justify | A `/html/body/table/tr/td[2]/p` | declaração exata, sem outras propriedades |
| p style text-align: center | B `/html/html/p[227]` | declaração exata |
| p style text-indent: 30px | A `/html/body/p[2]` | família decimal px limitada a 0..100; sem negativo/em/pt |
| font face Arial | A `/html/body/div/center/table/tr/td[2]/p/font` | único literal, não fonte de símbolos |
| font color hexadecimal | A `/html/body/p[1]/a/font`, #000080 | família #RRGGBB com contraste calculado >=3; nomes e branco vetados |
| a href | A `/html/body/p[1]/a` e `/html/body/table/tr/td[1]/a` | destinos não são buscados; só forma fechada N5-H, em todo o documento |

Não se autorizam recuos por outra unidade, alinhamento left/right, atributos
de tamanho, listas, imagens, tags condicionais ou substitutivas. A combinação
de estruturas pode causar abstenção por resíduo/ordem mesmo com tags admitidas.

## Cobertura e limitações declaradas

Gabarito 5.1ax parcial: seis capturas, zero novas capturas e zero positivos
reais. Todas resultam `None`; duas entradas `nada` coincidem; as quatro
`indicio` (L10406, L14430, L6385, L6404) abstêm porque Vide/Vigência/Produção
de efeito isolados não constam de N8. Não se amplia a regra para ganhar casos.

O módulo não prova vigência temporal nem detecta toda ressalva no corpo.
Ano de captura é fornecido pelo consumidor. Cobertura real positiva permanece
não demonstrada; nenhuma rede, fixture ou gabarito foi alterado.

Os testes mantêm as negativas r3 transpostas ao preâmbulo completo e verificam
tipos exatos, hash, XPath, trecho, ato e imutabilidade. O teste parametrizado
de mutação substitui somente em memória, um por vez, os guardas N2, N3, N5,
N6, N7, e a lista neutra de N4; executa a regressão antes e exige que ela
falhe após remoção. Isso demonstra causalidade por regra N2–N7, não cobertura
exaustiva de todas as combinações de HTML.

## Rodada única de correção após D5

O parecer Sol foi **REPROVA**, por dois bloqueadores do inciso (i): segunda
epígrafe em `center` dentro de `div` não contada (N4), e `sem efeito` separado
por blocos ou `br` não detectado (N7). Não se reclassifica esse parecer como
aprovação após a correção.

As regressões literais e suas generalizações produziram 13 falhas antes da
correção. A unicidade agora examina também início textual de descendentes
que são blocos de fluxo, ainda que o bloco terminal externo já tenha texto.
Contagem redundante em estruturas aninhadas pode causar abstenção conservadora;
não se elimina a contagem antiga para ganhar cobertura.

O veto N7 usa duas leituras do documento: a contígua anterior e uma com
espaços nas fronteiras de blocos e em quebras. Assim `sem<br>efeito` e
`sem</p><p>efeito` passam a vetar sem quebrar `revi<b>gor</b>ado`.
O conjunto `_FRONTEIRAS` somente identifica separadores para recusa e candidatos
adicionais a epígrafe; não autoriza nenhuma tag nova na região N5, nem classifica
o corpo como slots. Mantêm-se todas as regressões e as seis mutações N2–N7.

## Rodada 2 solicitada pelo supervisor

Os dois bloqueadores reproduzidos sobre cda25ea são tratados por restrição,
sem ampliar léxico para tentar interpretar cláusulas livres: ementas passam
a exigir igualdade integral ao literal atestado; caracteres fora do conjunto
N5 impedem evidência em qualquer parte do documento. A segunda restrição
também recusa texto inofensivo fora desse conjunto no corpo: abstenção
conservadora deliberada, sem atribuir estado. A classificação de slots segue
limitada ao cabeçalho. Nenhum positivo real novo foi demonstrado.

A base ainda não incorpora origin/main 6182d44 (STJ e normas.leg.br).
Essas alterações não pertencem aos três arquivos autorizados. O orquestrador
deve preservar os commits na integração e validar o resultado integrado;
os testes locais deste módulo não substituem essa validação nem parecer D5.

## Rodada 3 solicitada pelo supervisor

A apresentação do corpo também precisa ser interpretável para sustentar o
veto global. Aplicam-se os mesmos limites de atributos, cores, fontes,
caracteres e redução de N5 ao corpo inteiro. Tags desconhecidas, controles
de formulário, imagens e apresentações que ocultem ou substituam texto
impedem evidência, mesmo quando não contêm radical de veto no DOM.
Metadados vazios `meta` e `link` continuam sob N2; não apresentam texto.
Não se classificam os artigos por slots nem se interpreta seu mérito.

Somente fora da região, preserva-se a leitura de `s` e `strike`, sem atributos:
ambos mantêm os caracteres na página e na busca, mesmo tachados. Atestação:
`planalto_lei_6404_1976`, `/html/body/font[44]/p[75]/span/s` e
`/html/body/font[1]/p[16]/strike`. Isso preserva o teste preexistente de artigo
tachado fora do cabeçalho; não autoriza tachado na nota ou no preâmbulo.
Não se removem caracteres tachados para procurar os radicais de N7.

A unicidade conserva a contagem estrutural anterior e acrescenta uma busca
integral em duas leituras (contígua e com fronteiras de fluxo), sem descartar
descendentes ou tails de blocos terminais. Referências que casam com a nota
de revogação são retiradas apenas dessa contagem adicional: a data por extenso
do revogador não é segunda epígrafe. Essa retirada não afeta os vetos, slots,
resíduos ou trecho emitido. Referências integrais a outras leis em prosa e
epígrafes no título HTML podem causar abstenção conservadora adicional.

As regressões novas cobrem todos os cortes dos quatro radicais globais com
oito apresentações, texto substituído por controles/imagens e epígrafes
internas a `div`, `p` e `td`, inclusive sem tag separadora. A prova contra o
código original de 079775e resultou em 47 falhas e 7 passes. Os testes de
mutação retiram os dois guardas novos em memória e exigem a falha das
regressões correspondentes. Nenhum teste anterior foi removido ou enfraquecido.

O achado de integração com main permanece pendente: seus arquivos são
explicitamente proibidos nesta task. A correção local não autoriza merge
nem representa aprovação D5; cabe ao orquestrador/Fable integrar e validar
STJ e normas.leg.br preservando as proteções da main.

## Rodada 4 (decisão do Fable)

**N4-U — unicidade por marcador de número.** Marcador é toda ocorrência,
com `re.I`, da expressão normativa abaixo; espécie, data, caixa e posição
no DOM não alteram essa definição:

```regex
(?<![0-9A-Za-zÀ-ÿ])(?:n\s*\.?\s*[º°o]?\s*s?\s*\.?|nro?s?\.?|n[úu]m(?:eros?|\.)?)\s*[0-9]
```

Só há `Evidencia` quando cada uma das duas leituras do documento inteiro
(`root`, incluído o `head`) contém exatamente dois marcadores: o da epígrafe
e o do ato revogador na nota. A primeira leitura é `_texto(root)`. A segunda
percorre `etree.iterwalk(root, events=('start','end','comment','pi'))`, insere
espaço em cada evento de elemento cujo tag esteja em `_FRONTEIRAS`, soma
`text` no `start` e `tail` no `end`; comentário e PI contribuem só com `tail`.
Ao final, colapsa espaços. Qualquer contagem diferente de dois veta evidência.

Corpo que cite outro ato por número abstém deliberadamente. Trecho sem
marcador, como `LEI 789/2005`, não é epígrafe para N4-U: limite declarado.
Todos os guardas anteriores permanecem; `_sem_epigrafes_adicionais` chama
`_marcadores_exatos` pelo nome do módulo apenas no antigo retorno positivo.
`_epigrafe_unica` permanece intacta.

**N5-H — href por forma fechada.** Todo `href` de qualquer elemento textual
em `root.iter()`, incluído o `head`, precisa casar integralmente (`fullmatch`,
`re.I`) com `(?:https?://)?[A-Za-z0-9._~/#?=%+§-]+`, no valor lido da árvore.
Substitui-se a lista negra de esquemas por essa forma fechada, tanto na
apresentação quanto nos vetos de documento. Espaços, controles, `:` fora do
prefixo, `&`, `;`, barra invertida, aspas e valor vazio impedem evidência.
Não há acesso aos destinos.

Atestação: `planalto_lei_10303_2001`, `/html/body/p[1]/a` e
`/html/body/table/tr/td[1]/a`; em `planalto_lei_6404_1976`, o destino
`L6385.htm#art2§3iii` atesta a âncora com `§`. Query string com `&`, espaço
e letra acentuada na âncora abstêm. A L10406 tem 34 href fora da forma.

Contagens nas seis capturas reais, decodificadas pelo parser compartilhado:

| Captura | Leitura 1 | Leitura 2 | href fora da forma |
|---|---:|---:|---:|
| planalto_lei_10303_2001 | 20 | 20 | 0 |
| planalto_lei_10406_2002 | 524 | 524 | 34 |
| planalto_lei_14195_2021 | 85 | 85 | 0 |
| planalto_lei_14430_2022 | 37 | 37 | 0 |
| planalto_lei_6385_1976 | 182 | 182 | 0 |
| planalto_lei_6404_1976 | 719 | 719 | 0 |

Cobertura real positiva continua nula; nenhuma dessas contagens autoriza
vigência nem supre a conferência de identidade/oficialidade pelo consumidor.
Os sintéticos r4 fixam a matriz normativa e a causalidade dos dois guardas;
nenhum teste anterior foi alterado. A base recebida foi `2b1a377`, posterior
a `94dfbf6`, sem o módulo; os três arquivos foram recuperados de `0317d86`
conforme autorização expressa. Nenhum arquivo da integração preexistente
foi alterado nesta rodada.

## Correção de paridade no CI do PR #108

O log de CI aponta a linha 439 do teste de preservação da captura L10406:
o corpo não contém mais `revogad`. A asserção anterior de retorno `None`
passa. Portanto, o log não confirma o falso indício descrito no despacho.
A captura contém `</body></html>` dentro do parágrafo do preâmbulo, antes
dos artigos. A divergência de recuperação entre libxml2 2.11 (Windows) e
2.14 (Linux) para fechamentos soltos já está documentada na decisão 0096.

Para toda entrada, fechamentos de `body`/`html` que não pertençam à sequência
terminal de fechamentos e espaços são substituídos por comentários vazios
antes da leitura DOM. O lexer da 0096 é reutilizado sem alteração: atributos,
comentários, CDATA, script e style não são reescritos. O separador impede
concatenar fragmentos e fabricar marcação ou entidades. Não se aplica aqui
a conversão de referências numéricas da 0096. Os bytes e o hash permanecem
os da captura original; o cinto lexical continua examinando o texto original.

Qualquer entrada que precise dessa reparação fica impedida de produzir
`Evidencia`, mesmo que os demais guardas aprovem. A árvore completa serve
para localizar o sinal de cabeçalho e preservar o corpo; nenhum guarda de
N1–N10 é removido. Fechamentos terminais ordinários permanecem intactos.
Isso acrescenta abstenção deliberada para documentos malformados, sem
exceção por número de lei e sem transformar revogações do corpo em nota.

Verificação local: fixture com `-text`, hash validado, 6.262 CRLF em 29.281
LF; variantes em memória LF/CRLF produzem a mesma árvore no Windows.
Decodificação pelo parser compartilhado: cp1252. Regressões sintéticas
combinam LF/CRLF, UTF-8/cp1252 e três formas de fechamento; a captura real
permanece sem nota. As fixtures não foram editadas. Linux nativo não foi
executado localmente: WSL negou acesso; a confirmação na matriz fica no CI.
