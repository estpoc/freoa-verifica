# XXXX - Vigência: leitura da cláusula (Task L2.1)

Status: proposta (aguarda decisão do mantenedor; numeração a cargo dele).

Data: 08/12/2026.

Princípio: resposta errada é pior que abstenção, e `silencio` errado é o pior caso (vira os 45 dias supletivos da LINDB).

## Problema

A entrada em vigor de um ato depende da frase "Esta Lei entra em vigor ...", que pode ser escalonada ("na data de sua
publicação, exceto quanto ao art. 5º, que entra em vigor em 90 dias"). Antes de calcular data alguma (L2.2), é preciso
ler a frase sem adivinhar.

## Decisão

1. `freoa_verifica/vigencia.py` é um módulo puro (sem rede, sem banco, sem relógio) que recebe `list[Provision]`.
   Interface do plano: `Termo`, `Clausula`, `ler_clausulas(dispositivos, *, leitura_completa)` e
   `ler_producao_de_efeitos(dispositivos)`.
2. Gramática fechada, e onde "frase inteira" vale. Cada expressão regular de leitura termina em `$` e se aplica ao texto
   vigente do dispositivo inteiro (sem o rótulo "Art. N" inicial): o dispositivo tem de ser a frase de vigor, nada
   antes (a frase começa por "Esta/Este/O presente/A presente" + espécie) e nada depois (nem outro período, nem fecho,
   nem assinatura). Sobra de qualquer tipo é abstenção. A espécie aceita é lei (e complementar, delegada), decreto
   (e decreto-lei, legislativo), medida provisória, emenda constitucional, código, resolução, instrução normativa e portaria.
3. Verbo da cláusula: só `entra/entram/entrará/entrarão em vigor`. `vigora`, `vigorará` e `tem/terá vigência`
   exprimem também duração e não são lidos ("vigorará 2 anos a contar da publicação" não é vacatio).
4. Termos lidos: publicação; prazo em dias, meses ou anos (algarismo, extenso, ou os dois conferidos: "90 (noventa)
   dias"; "um ano após a sua publicação"); data certa, por extenso ou `dd/mm/aaaa` (data inexistente abstém). "Em 90
   dias", sem outra âncora, é lido como prazo contado da publicação: é a forma exigida pelo Review Focus 4 do plano
   ("..., exceto quanto ao art. 5º, que entra em vigor em 90 dias") e vale também para a frase geral. Algarismos só ASCII.
5. Cauda de revogação: aceita só por vocabulário positivo. Tiradas as citações de ato em forma fechada ("Lei nº 8.112, de
   11 de dezembro de 1990", "Decreto-Lei nº 200, de 1967", "Lei Complementar nº 101/2000"), o que sobra não pode ter data,
   ano de quatro dígitos, nome de mês depois de "em/de/do/no", "a partir", "após", "até", "desde", "quando", prazo, ";"
   nem outra regra. "revogada, em janeiro de 2030, a Lei nº 9" e "revogada a Lei nº 9 a 1º de janeiro de 2030" abstêm.
6. Exceção por dispositivo: uma `Clausula` geral e outra com `alvos`, caminhos de dispositivos do próprio ato (`art5`,
   `art5.inc2`, `art5.par1`, `art5.parunico`, `art2-A`). Todos os alvos são conferidos: abstém se algum não existe na lista
   recebida, se é de outro ato, é intervalo, é "caput", se há alvo repetido ou se o alvo é o próprio dispositivo da cláusula.
   Toda remissão "desta/deste X" dentro da frase (ou do alvo) tem de ser a espécie do sujeito: "na data de publicação desta
   Portaria" ou "o art. 5º deste Código" numa Lei abstêm.
7. Produção de efeitos: nunca vigência e nunca `Clausula`. Sai por `ler_producao_de_efeitos`, com o trecho literal, só
   quando a frase é "Esta Lei produz/terá/tem efeitos ...", "produzindo/gerando efeitos ..." ou "O(s) art(s). ... produz(em)
   efeitos ...", com resto fechado: "a partir de/da <data certa | primeiro dia do mês, ano ou exercício seguinte |
   publicação>", com qualificador opcional (financeiros, fiscais). Quando o sujeito é "Esta Lei" o registro tem
   `alvos="geral"`; quando são artigos, `alvos` é a tupla de caminhos. Resto livre abstém a frase inteira. Se a parte de vigor
   da mesma frase é inequívoca, ela é lida como `Clausula`. Resíduo declarado: efeitos ou aplicação em outra forma ("O disposto
   no art. 5º produz efeitos após a regulamentação", "O art. 5º só será aplicado a partir de ...", "surtirá efeitos em ...",
   "é exigível a partir de ...") NÃO viram registro de efeitos nem `Clausula`, e NÃO bloqueiam a `Clausula` geral lida em outro
   dispositivo: com todas as letras, as formas de aplicação, exigibilidade ou efeitos escritas sem o radical `vig` não bloqueiam.
   Impedem o silêncio só se trouxerem os marcadores do item 9. Comando de alteração datado sem o radical ("passa a ter a seguinte
   redação a partir de ...", "fica acrescido do seguinte § 2º" com data) é regra temporal de dispositivo e bloqueia (item 8).
8. Radical de vigência fora da cláusula (detector invertido: enumeram-se menções, não regras). Em todo texto de todo
   dispositivo que não seja a cláusula única lida por inteiro (redações vigentes, riscadas e concorrentes, de dispositivo
   revogado ou ambíguo, rubrica e títulos, anexos), TODA ocorrência do radical `vig` (vigor, vigora, vigência, vigente,
   viger, vige ...) bloqueia qualquer `Clausula` (`clausula_ilegivel`), salvo se coberta por uma menção da lista fechada.
   A FRASE INTEIRA tem de caber numa forma segura; o que não couber bloqueia (as citações fechadas de ato, "Lei nº 8.112, de
   1990", são trocadas por um marcador antes do exame):
   a. comando de alteração "passa(m)/passará(ão) a vigorar com a seguinte redação/alteração/modificação | com as seguintes
      alterações/redações/modificações | acrescido do seguinte X" e "vigorará com a seguinte redação/alteração": a frase
      começa por artigo + dispositivo ou ato, só tem vocabulário de dispositivo (e parêntese de apelido) até o verbo, depois
      da expressão só vem ":" ou "." (a cauda de "acrescido do seguinte X" tem até 40 caracteres sem vírgula, ponto ou ponto e
      vírgula, salvo o ponto de "art.", "arts.", "inc." e "par."), e não há marcador de tempo (`_TEMPORAL` inteiro) nem publica-, regulament-, exercício,
      legislatura, quando, enquanto, após, depois, antes ou próxim- fora da citação do ato alterado;
   b. "entrada em vigor" nominal regida por preposição temporal ("a partir da / até a / após a / antes da / desde a / a
      contar da / contados da / quando da / por ocasião da / na data da", com "a data de/da" opcional) E cujo dono é o próprio
      ato ("desta/deste/da presente/do presente <espécie>") ou ato citado ("da Lei nº ..."). "A sua entrada em vigor", dono
      dispositivo ("do art. 5º", "das disposições previstas no art. 5º") e qualquer outro dono bloqueiam;
   c. subordinada "[no dia] em que / quando <sujeito> entrar em vigor", com sujeito explícito (só artigo, espécie de ato,
      "ato/norma" ou ela/ele/essa/esse) e só pontuação ou fim da frase depois de "entrar em vigor" ("Quando entrar em vigor, ..." e "quando deva
      entrar" bloqueiam);
   d. adjetivo "em vigor"/"vigente(s)": bloqueia se houver, antes dele na frase, uma das formas LISTADAS de entrar, pôr, colocar ou tornar (entra, entrou, entrar, entrasse, entrarem, entrava, entrado, poria, posto, ponha, coloc-, torn- ...);
      se vier data ou condição logo depois ("a partir | a contar | até | desde | após | depois | quando | no dia | na data | em
      <número> | em <mês>"); se o que vem imediatamente antes não for palavra (vírgula, número, parêntese); ou se a palavra
      regente (pulados advérbios da lista fechada e "-mente") for verbo de pôr, ter ou declarar em vigor, em qualquer flexão e
      na mesóclise (entrar, pôr, colocar, tornar, ficar, passar, começar, iniciar, permanecer, continuar, ser, estar, dever,
      poder, ir, vir, encontrar-se, manter, considerar, reputar, declarar, achar, ter, haver, dar, "por", "como");
      a busca do regente não para no adjetivo nem no substantivo: sobe pelo sintagma ("o regime especial anterior em vigor")
      até a preposição que o abre, e verbo de considerar, reputar, declarar, achar, encontrar, manter, ficar, permanecer,
      continuar, passar, começar, iniciar, ser, estar, ter, haver, poder ou dever nesse trecho bloqueia ("Considera-se o
      regime especial em vigor"; "nos termos da legislação em vigor" continua menção). Duas menções de classes distintas
      na mesma frase (adjetivo com duração, entrada em vigor nominal ou subordinada) abstêm: a frase inteira tem de caber
      numa forma segura (revisão r1, achado 2);
   e. duração: "prazo de vigência", "período de vigência", "durante a vigência", "na vigência d", "término da vigência"; e, só
      para o PRÓPRIO ato, "antes da / após a / a partir da / até a / desde a / durante a / anteriormente à / posteriormente à
      vigência desta/deste X", com X igual à espécie do sujeito de uma cláusula do ato e nada depois que a faça regra ("a
      vigência desta Lei inicia-se", "fica prorrogada a vigência desta Lei" bloqueiam; "prazo de vigência desta Lei" também).
   Regras da frase inteira, para todas as menções (exceto o comando de alteração, que tem a sua): (1) fora do trecho das
   menções não pode haver marcador de tempo: o `_TEMPORAL` inteiro (a partir, a contar, desde, após, até, depois, prazo, dia(s),
   mês(es), ano(s), nome de mês, ano de quatro dígitos, "N de", data numérica, decorrid-, transcorrid-, ocorr-, termo inicial)
   mais quando, enquanto, "que se dará", fixad-, inicia(-se), início e começ-. Única exceção: quando as menções da frase são só
   de duração (e), "dias" e "até" não contam (é o que a CVM 80, art. 33, XVIII, exige: "prazo de vigência ... em até 7 dias
   úteis"). Menções legítimas como "Após a entrada em vigor desta Lei, no prazo de 90 dias, o Executivo regulamentará" passam
   a abster, por escolha. (2) Nas menções de duração e subordinadas não pode haver, na frase inteira, referência a dispositivo do
   próprio ato (art., §, parágrafo, inciso, alínea, caput, item, dispositivo, capítulo, seção, subseção, título, livro, parte
   II, anexo, tabela, "acima", "neste artigo"); a de outro ato só vale com a citação fechada ("do art. 3º da Lei nº 8.112, de
   1990"), não com a palavra "ato" solta. Exceção medida: quando o dono é o próprio ato ou ato citado (b, e a vigência do
   próprio ato) a frase pode trazer dispositivo, porque a Lei 6.385 (art. 2º, § 4º: "celebrados a partir da entrada em vigor da
   Medida Provisória nº 539 ... incisos VII e VIII do caput") e a CVM 80 (art. 68: "art. 33, XLIII ... anteriormente à vigência
   desta Resolução") exigem.
   Comando de alteração datado sem o radical ("passa a ter a seguinte redação a partir de ...", "fica acrescido do seguinte §
   2º" com data) também bloqueia. Também bloqueiam "aplica-se a partir de", "somente se aplica a partir de" e "tem/terá eficácia
   a partir de". Aspas soltas no texto não escondem nada; o texto citado de outro ato (`QuotedAmendment`) vem separado no
   modelo e não faz parte da lista recebida. Cláusula em anexo (`anexo-...`) não é a do ato: abstenção `clausula_em_anexo`.
9. Detector de silêncio, mais largo que o anterior e sem exceção de menção. `silencio` só se nenhum texto do ato (todas as
   redações, rubrica, títulos, anexos; hifenização de fim de linha desfeita) contém: o radical `vig`; `efeito`; `eficác`;
   `retroag`; `execu`; `imediat`; "sua publica-" ou "desta/deste X publica-"; "a partir d", "a contar d" ou "desde"; "depois de
   ... publicad" ou "após ... publica"; nem `aplic`, `obrig`, `exig` ou `val(e|er|erá)` no mesmo texto que um marcador de tempo;
   nem frase cujo sujeito é o próprio ato (espécie da lista) com publica-, imediat-, inici-, começ-, val-, cumpr-, observ-,
   exig- ou obrig-; nem "esta/nesta/desta/este/neste/deste/presente <qualquer palavra, inclusive espécie fora da lista>" no mesmo
   texto que marcador de tempo, "seguinte" ou aquelas raízes ("Esta Lei terá força de lei em 2027", "Esta Deliberação passa a
   valer na data de sua publicação"). Nunca com registro de efeitos. Na dúvida não há silêncio (`silencio_nao_afirmado`).
   Resíduo declarado, com ou sem demonstrativo: o silêncio passa quando a frase sobre início ou condição de aplicação não traz o
   radical nem marcador de tempo da lista: "Esta Lei não se aplica enquanto não editado o decreto", "A aplicação desta Lei
   depende de regulamentação", "O art. 5º só será exigido no exercício seguinte", "Os recursos só serão liberados depois do decreto".
9b. Revisão r1 (Codex). (1) "vacatio", "vacatio legis" e "vacância" valem como o radical de vigência: bloqueiam toda
    `Clausula` e impedem o silêncio. (2) Caracteres de formatação invisíveis (categoria Unicode Cf: U+00AD, espaço de largura
    zero, marcas de direção, BOM) saem do texto antes de qualquer detecção. (3) Dispositivo sem texto útil (vazio, só espaços,
    só invisíveis ou só o rótulo "Art. N") com `leitura_completa=True` abstém com `clausula_ilegivel` e o motivo
    `dispositivo_sem_texto`. (4) A anotação de cada redação (vigente, riscada, concorrente) é varrida como qualquer outro texto:
    radical de vigência fora de menção bloqueia (motivo `radical_de_vigencia_em_anotacao`) e menção a efeitos ou vigência
    impede o silêncio. (5) Agregado sem texto vigente (revogado ou ambíguo) torna indisponíveis o `.caput` e os demais
    descendentes (a anotação de revogação do artigo vale para eles); do agregado com texto vigente varre-se o que os
    descendentes não trazem (motivo `radical_de_vigencia_so_no_agregado`). (6) A referência de "O art. 5º produz efeitos ..."
    resolve no escopo de origem: no anexo, dentro do anexo; se só existe no corpo principal é ambígua (motivo
    `alvo_dos_efeitos_ambiguo`, sem registro e com marca), nunca alvo do corpo. (7) Data impossível ("31 de fevereiro") na
    produção de efeitos abstém a frase com o motivo `data_impossivel`.
10. Invariante: com `clausula_ilegivel` ou `clausulas_multiplas`, `clausulas` é vazio. Duas cláusulas em dispositivos
    diferentes: `[]` e `clausulas_multiplas`. Perfil que gera `artN` (agregado com descendentes) e `artN.caput`: lê-se o
    `.caput`, o agregado não conta de novo como cláusula e só o que ele traz a mais que os descendentes é varrido (item 9b).
10b. Entrada fora do formato (lista que não é lista, `None`, texto que não é `str`, `headings`/`rubrica` de tipo errado) e
    dispositivo SEM nenhuma redação fazem o ato inteiro abster com `clausula_ilegivel` (motivo `entrada_fora_do_formato`), nunca silêncio.
11. `leitura_completa` só controla o silêncio; cláusula legível é devolvida nos dois casos. Silêncio:
    `Clausula("", "geral", Termo("silencio", None), "")`; lista de dispositivos vazia nunca dá silêncio.
12. `Clausula.texto` é trecho literal do dispositivo, com espaços normalizados.

## Pontos abertos para o mantenedor

- Forma da marca: `ler_clausulas_com_marcas(...) -> Leitura(clausulas, marcas, motivos, producao_de_efeitos)`, da qual
  `ler_clausulas` é a projeção. Nomes propostos aqui: `clausula_ilegivel` (plano), `clausulas_multiplas`,
  `producao_de_efeitos_declarada`, `silencio_nao_afirmado`. `motivos` lista `(caminho, motivo)`.
- Formato do dict de efeitos: `dispositivo_fonte`, `alvos`, `texto`, `qualificador`, `data` (ISO só para data certa; termo
  relativo fica só no texto). Campos propostos aqui.
- Anexo: cláusula em anexo abstém; o texto de anexo é varrido como qualquer outro.
- Lista fechada de menções (item 8; ver "Risco residual" abaixo). Risco residual: forma de regra de vigor que traga o radical dentro de uma menção da lista
  passa quando a frase não tem marcador de tempo ou de condição nenhum da lista (por exemplo, uma condição escrita com palavra
  fora das travas); a menção cujo dono é o próprio ato ou ato citado convive com dispositivo na frase; e a lista é estreita
  de propósito: disposição material com "vigorar", "vigência" ou "entrada em vigor" fora das formas da lista bloqueia o ato
  inteiro. Ampliar a lista é decisão do mantenedor.
- A decisão 0109 do plano (contagem de prazo em meses e anos) ainda não existe na `main`; esta decisão não fixa contagem.

## Risco residual

Risco residual que nenhuma trava fecha: a leitura só bloqueia pelo radical `vig` (e `vacatio`/`vacância`) fora das formas da lista. (1) Regra de
aplicação, exigibilidade ou efeitos de dispositivo escrita sem o radical, ou com o radical só como ponto de referência, NÃO bloqueia: "Esta
Lei entra em vigor na data de sua publicação" ao lado de "O art. 5º só será aplicado a partir de 1º de janeiro de 2030" ou de "O art.
5º só se aplica um semestre após a entrada em vigor desta Lei" sai como `publicacao` geral, sem marca. (2) Menção da lista seguida de
qualificação com palavra fora dos marcadores (unidade que não seja dia, mês ou ano; "seguinte"; condição com se, caso, mediante, uma
vez) passa: "Após a entrada em vigor desta Lei quanto ao art. 5º, no semestre seguinte, ...", "O art. 5º presume-se em vigor se
aprovado o regulamento", "Esta Lei só obriga quando o decreto entrar em vigor". (3) A busca do regente de "em vigor" para na
preposição que abre o sintagma: "Considera-se, nos termos do decreto, o regime especial em vigor" passa como menção, porque o
verbo fica além de "do". Ampliar as listas não fecha o risco e já custa leituras reais. A `Clausula` geral não autoriza concluir
que todo dispositivo vige ou se aplica desde o termo lido. Os exemplos são testes (`test_residuo_declarado_*`). Saíram desta lista, por
corrigidos na revisão r1: "vacatio" e prazo de vacância, caractere invisível no meio do radical, anotação com regra, texto só do agregado,
`.caput` de agregado revogado, dispositivo sem texto, efeitos do anexo e data impossível nos efeitos.

## Abstenções conhecidas

Vigência relativa ("primeiro dia do exercício seguinte", "dia seguinte à publicação"); cláusula em incisos ("entra em
vigor: I - ..."); ressalva em forma de "ressalvado/ressalvada ..., que entra em vigor"; "aplicando-se, todavia, a
partir ..." na mesma frase; condição ("quando regulamentada", "em até 90 dias"); intervalo de artigos; remissão a outro
ato; texto com assinatura ou fecho depois da frase; qualquer ato que traga regra de vigor de outro assunto em outro
dispositivo; "acrescido do seguinte" com vírgula, ponto (fora de "art.", "arts.", "inc.", "par.") ou mais de 40 caracteres; a preposição
"entre" antes de "em vigor" ("entre as partes em vigor"), que o detector de formas de entrar lê como verbo (0 casos reais).

## Fora desta decisão

Cálculo da data e contagem da LC 95/1998 (L2.2), início de vigência de cada redação (`temporal.py`, L2.3), migração,
`service.py` e MCP, e a leitura por modelo da cauda (L2.4).

## Testes

`tests/test_vigencia_clausula.py` prova: os sete casos do Step 1 da L2.1 com as frases do plano; espécies; prazos; data certa;
cauda (as formas que abstêm e as citações fechadas que passam); efeitos; alvos (repetido, próprio, inexistente, de outro ato,
`§`, parágrafo único e artigo com letra); remissão a outra espécie; as frases de regra que bloqueiam e as menções da lista
fechada, cada uma com a forma vizinha que bloqueia; a frase inteira decidindo a menção (advérbios, regentes, data ou condição fora
do trecho); entradas fora do formato; desempenho (Código Civil, CVM 175 e 100 mil caracteres de exceção repetida); rubrica, títulos e anexo; as frases que não podem dar silêncio, cada uma
isolada, e os casos de redação só riscada e de agregado; perfil com caput; invariante das marcas; textos hostis que nunca
levantam; e fixtures reais (Lei 6.385, LGPD original, lida pelo perfil `camara_original`, e Resolução CVM 80 leem, conferidas à mão; as demais abstêm, e o Código Civil e a CVM 175 afirmam a marca e o motivo, não só o tempo).
