# XXXX — Teto efetivo da rota 0098

Decisor: Fable. Data: 15/12/2026. Task: rota5m. Numeração pelo supervisor.

## Problema e decisão

A reserva de 64 vezes o JSON bruto em `CanalPipe.receber` recusava o corpo
base64 do Código Civil antes da admissão. O limite nominal de 10 MiB não
descrevia a capacidade efetiva do canal. A rota deve transportar documentos
de até 5 MiB (5.242.880 bytes), incluindo a interpretação em `resultado()`,
sem elevar o orçamento global de 64 MiB, `MAX_BYTES` ou os limites da fila.
Isso é capacidade mínima para um documento válido na sessão normal, não
dispensa das verificações de origem, MIME, desafio, identidade ou contenção.
Sessão com orçamento consumido continua recusando; tamanho isolado não
garante admissão. Acima dessa capacidade, os limites existentes continuam
valendo e toda falha de orçamento chega à fachada como indisponibilidade.

## Reserva anterior ao decoder

O scanner percorre os bytes sem materializar uma lista de tokens ou copiar
strings. Reserva 8.192 bytes antes de criar iterador/contadores; depois obtém
o restante da reserva antes de chamar `json.loads`. Só conta delimitadores
fora de strings e aberturas de strings, respeitando escapes. Recusa mais de
128 níveis antes do decoder. NUL e BOM UTF-16 são recusados: o pipe é UTF-8
delimitado por NUL, e a autodetecção UTF-16/32 de `json.loads(bytes)` não pode
usar uma interpretação diferente da do scanner.

Para N bytes, o limite é `4*N + 256*T + 8192` no caso ASCII sem `\u`, e
`16*N + 256*T + 8192` no caso geral; T conta cada abertura de string e cada
delimitador estrutural, inclusive ocorrências de chaves repetidas.

- Texto decodificado e strings resultantes: até 4 bytes por byte de entrada
  cada, mais 8 por byte para o writer Unicode e realocação transitória. Em
  ASCII sem escape Unicode, cada representação usa um quarto desse espaço.
- Objetos, referências e contêineres: 256 bytes por token cobrem cabeçalhos
  de strings/números, slots e crescimento de listas/dicionários, inclusive
  o memo de chaves. Vírgulas contam elementos mínimos; dois-pontos e chaves
  contabilizam pares e objetos vazios. Números longos também estão no termo N.
- Chaves repetidas são cobradas por ocorrência, não pelo tamanho do objeto
  final. JSON denso pode ser recusado antes de qualquer alocação do decoder.
- A reserva da fila permanece ativa até terminar a interpretação. A reserva
  do JSON dura até a saída de `Mensagem`, e retenções pelo adaptador continuam
  cobradas separadamente. Falha libera somente o que foi reservado.

Testes medem o pico com `tracemalloc`, incluindo scanner e decoder, para
mensagens densas, aninhadas, chaves repetidas e promoção para Unicode. A D5
deve tentar superar essa reserva por reprodução independente; qualquer
excedente bloqueia a entrega. A primeira rodada encontrou um excedente em
UTF-16 na injeção direta da fila, corrigido pela recusa de enquadramento acima.

## Recusas e compatibilidade

Falhas de reserva em `receber` e falhas de transporte na interpretação de
`resultado()` são convertidas em `RecusaSessao` com token; mensagem livre
vira código genérico. O multiplicador de `resultado()` permanece intacto,
pois 5 MiB já cabem nessa etapa após corrigir o canal.

O `except` de `transport.capturar_navegador` mantém o cálculo de `reason` e
`categoria`. Adiciona `evidencia["codigo_interno"]` somente quando a exceção
recebida é `TransportError` e sua mensagem inteira casa
`[A-Z][A-Z0-9_]{0,95}`. Texto livre não é publicado nesse campo.

Identidade, taxa, robots, contenção, `_FALHAS` e critérios de `verified`
permanecem intactos. Nenhuma rede ou navegador real integra esta validação.
