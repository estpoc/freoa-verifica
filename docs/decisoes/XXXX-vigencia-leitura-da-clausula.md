# XXXX - Vigência: leitura da cláusula (Task L2.1)

Status: proposta (aguarda decisão do mantenedor; numeração a cargo dele).

Data: 08/12/2026.

Princípio: resposta errada é pior que abstenção. O leitor diz só o que o dispositivo de vigência diz e nunca afirma que o resto
do ato "é silente" (o silêncio daria os 45 dias supletivos da LINDB).

## Problema

A entrada em vigor de um ato depende da frase "Esta Lei entra em vigor ...". Antes de calcular data alguma (L2.2), é preciso ler
a frase sem adivinhar e saber se há, em outro lugar do ato, texto que mexa no tempo.

## Decisão

1. Interface (`freoa_verifica/vigencia.py`, módulo puro: sem rede, sem banco, sem relógio):
   `ler_clausulas(dispositivos: list[Provision], *, leitura_completa: bool) -> Leitura`, com
   `Leitura(clausulas: tuple[Clausula, ...], resto: "limpo" | "nao_verificado", motivos: tuple[tuple[str, str], ...])`,
   `Clausula(dispositivo_fonte, termo, texto)` e `Termo(tipo, valor)`, com `tipo` em `publicacao`, `dias`, `meses`, `anos`,
   `data_certa`. Não existe `silencio`: sem cláusula lida o resultado é `clausulas == ()` com o motivo `sem_clausula_lida`.
2. Cláusula. Só é lida quando o TEXTO INTEIRO da redação vigente de um dispositivo (sem o rótulo "Art. N") casa a gramática
   fechada: sujeito o próprio ato (lei, lei complementar ou delegada, decreto, decreto-lei, decreto legislativo, medida
   provisória, emenda constitucional, código, resolução, instrução normativa, portaria), verbo `entra/entram/entrará/entrarão
   em vigor`, e termo de publicação, prazo em dias, meses ou anos (algarismo, extenso ou os dois conferidos; "em 90 dias" vale
   como prazo contado da publicação) ou data certa (data inexistente não é lida), mais, no máximo, uma cauda de revogação
   limpa (vocabulário de revogação e citações fechadas de ato, sem data, prazo nem condição). Exceção por dispositivo, condição,
   produção de efeitos, remissão a outra espécie ("desta Portaria" numa Lei) e qualquer sobra: não é lida.
   Não se lê dispositivo revogado, riscado ou ambíguo, de anexo, nem cujo ascendente não tenha texto vigente (a revogação do
   artigo vale para o `.caput` e para os descendentes, com ou sem `.caput`). No perfil com `artN` e `artN.caput` lê-se o
   `.caput`. Duas ou mais cláusulas lidas em dispositivos diferentes: nenhuma é devolvida (`clausulas_multiplas`).
3. Alfabeto fechado. O texto bruto do dispositivo da cláusula só pode ter letras latinas (com acento), dígitos ASCII, espaço,
   quebra de linha e a pontuação comum (`. , ; : - – — ( ) º ª ° § / " ' “ ” ’`). Qualquer outro caractere (controle bidirecional,
   hífen discricionário, largura zero, dígito de outro sistema ...) impede a leitura (`caractere_fora_do_alfabeto`); não se apaga
   o caractere para seguir lendo.
4. Resto do ato: só `limpo` ou `nao_verificado`. `limpo` exige TUDO: `leitura_completa=True`; exatamente uma cláusula lida; nenhum
   outro texto do ato com termo temporal (item 5): todas as redações vigentes, riscadas e concorrentes de todos os dispositivos
   (agregados inclusive), rubricas, títulos e o `raw` de toda anotação, e os mesmos campos do próprio dispositivo da cláusula,
   exceto o texto lido; nenhum dispositivo com anotação de qualquer tipo; nenhum dispositivo sem texto útil em todas as redações
   (vazio ou só espaços, tenha ou não rubrica ou título); nenhum caractere fora do alfabeto do item 3 em nenhum texto. Qualquer
   falha dá `nao_verificado` com os motivos `(caminho, categoria)`, sem repetição e até 100.
5. Termo temporal, em lista deliberadamente larga (falso positivo só gera `nao_verificado`). Sobre o texto normalizado (NFKD, sem
   diacríticos, minúsculas, tudo que não é letra ou dígito vira espaço) e sobre a forma "colada" (sem nenhum espaço, para pegar
   palavra partida por hífen, quebra ou caractere estranho), conta qualquer destes radicais: vig vacatio vacanc efeito eficac retroa aplic exig obrig valid valer vale prazo termo inici comec partir desde ate apos depois antes enquanto quando durante data dia mes ano seman hora exercic semestr trimestr bimestr quinzen decorr transcorr public regulament edic forca reger rege ora janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro produz surt condicion suspens prorrog revog transit; e, no texto normalizado,
   número de quatro dígitos de 1500 a 2199 e data numérica `dd/mm/aaaa` ou `dd.mm.aaaa`. Texto com mais de 500 mil caracteres não
   é analisado e deixa o ato `nao_verificado`.
6. Entrada fora do formato (qualquer campo de `Provision`, `Redaction` ou `Annotation` com tipo errado, inclusive listas que não
   são listas) dá `nao_verificado` com `entrada_fora_do_formato`, validada antes de qualquer acesso. Nenhuma função levanta por
   causa da entrada ou do texto. Frase de vigor com mais de 2.000 caracteres não é lida.
7. Produção de efeitos não é lida nem registrada: qualquer "produz efeitos" é termo temporal do item 5.
8. Nenhuma data é calculada; contagem de prazo (L2.2) fica fora.

## Por que o desenho anterior foi abandonado

O desenho anterior tentava PROVAR que o resto do ato não tinha regra própria de vigência por listas fechadas de frases seguras
(menções, regentes, formas de entrada em vigor, detector de silêncio). Sete rodadas de revisão mostraram que cada lista deixa uma
frase vizinha de fora, e que a leitura de texto com caracteres invisíveis, anotações e agregados abria novos desvios. Agora o
leitor lê só a frase de vigência por inteiro e, sobre o resto, só consegue dizer "limpo" (nenhum sinal temporal, nenhuma
anotação) ou "não verificado".

## Risco residual

- Regra temporal escrita sem nenhum radical da lista do item 5 passa como `limpo`.
- `limpo` depende de quem chama entregar TODOS os dispositivos do ato; o módulo não tem como saber que faltou algum.
- A leitura não calcula data: `Clausula` diz o que a frase diz, não que todo dispositivo vige desde o termo lido.
- A lista é larga: nas capturas reais nenhum ato sai `limpo`, porque todos têm anotações, dispositivos sem texto ou termos
  temporais comuns ("data", "prazo", "ano", "ora" ...). `limpo` é a resposta de um ato curto e sem anotações.

## Fora desta decisão

Cálculo da data e contagem da LC 95/1998 (L2.2), início de vigência de cada redação (`temporal.py`, L2.3), migração,
`service.py` e MCP, e a leitura por modelo da cauda (L2.4). A decisão 0109 do plano ainda não existe na `main`.

## Testes

`tests/test_vigencia_clausula.py`: a gramática da cláusula (espécies, prazos, datas, extenso, cauda de revogação, o que não é
lido); o alfabeto fechado, caractere a caractere; revogação do ascendente; o contrato `limpo`/`nao_verificado`; a propriedade
"cada radical, inteiro ou partido por hífen, quebra, espaço, U+00AD, U+200B e U+2011, em artigo, rubrica, título, anotação,
redação riscada, concorrente e agregado, deixa o ato `nao_verificado`"; as frases e entradas de todos os pareceres de revisão,
cada uma num caso próprio; entradas fora do formato e textos hostis; e as 27 capturas do repositório que geram dispositivos,
cada uma com a cláusula lida esperada (6) e `resto`.
