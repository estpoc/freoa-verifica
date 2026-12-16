# 0148 — Constituição e ADCT no núcleo

Decisor: Fable. Data da decisão: 15/12/2026.
Complementação: decisões tnuccapturaf e tnuccrecusaf, executadas em 16/12/2026.

## Identidade e cobertura

A captura oficial declara `CONSTITUIÇÃO DA REPÚBLICA FEDERATIVA DO BRASIL DE 1988`.
O parser real e a trava existente reconhecem a obra federal `constituicao/1988/1988`,
sem data completa declarada na epígrafe. Não se acrescenta linha a `identity.py`.
As entradas `constituicao/None/1988` e `constituicao/ADCT/1988` do núcleo ficam
com `conferir: false`. Não se fabrica URN nem data completa.

ADCT é escopo da mesma obra: a captura contém o cabeçalho
`ATO DAS DISPOSIÇÕES CONSTITUCIONAIS TRANSITÓRIAS` e o parser lê, entre outros,
`adct/art1`, com redação. A carga exige cabeçalho e dispositivo com texto no
escopo `adct/`; ausência retém o item com `adct_ausente_na_captura`.
Os dois itens compartilham o `capture_id`, com uma obtenção da obra. Retomada
confere a captura persistida antes de nova requisição.

O índice usa identificadores locais `nucleo:constituicao:None:1988` e
`nucleo:constituicao:ADCT:1988` no campo histórico `urn`; estes valores não são
URNs nem declarações da fonte. O campo `data` fica vazio. A chave usada no
serviço é a obra CF, inclusive para o escopo ADCT. Não há migração de esquema.

O denominador continua sendo os 50 itens do arquivo. Item pendente, retido ou
sem captura conferida não conta. Com somente ADCT ausente, o resultado é 49/50.
Emendas constitucionais continuam fora (N7, 1.4.1): notas de emenda no texto
compilado não criam obras nem fornecem declaração de vigência.

## Importação offline e revisão pontual da 0144

Admite-se exclusivamente a importação de recibo `navegador_0098_avulsa` para a
URL exata `KNOWN_URLS["CF:1988"][0]`, pelo script `capturar_fixture.py
--importar-offline`. O conjunto de chaves deve ser exatamente o do roteiro;
URL final idêntica, status 200, MIME text/html, indisponibilidade falsa, tamanho
até 5 MiB, hash e tamanho do corpo, recibo de navegador identificado e robots
200/404 são obrigatórios. Não se admite cabeçalho de cookie nem instante sem
fuso. O corpo deve ser o vizinho nomeado pelo recibo.

O registro conserva o recibo original integral e seu hash. Repetição idêntica
é idempotente; divergência é recusada. Esta exceção da 0144 não abre o
instrumento de captura: `exigir_nova_captura`, `LEGIS_NOVA_CAPTURA` e `_planejar`
permanecem intactos. Capturar Planalto pelo instrumento continua recusado como
`acervo_legado_sem_nova_captura`. Nenhuma rede foi feita pelo executor.

## Proveniência e limites

- URL: https://www.planalto.gov.br/ccivil_03/constituicao/constituicaocompilado.htm
- Corpo SHA-256: `70e7ba1d46dcabfbf496e112416966594c5de9270a56e468ab4953610986979f`.
- Tamanho: 1605613 bytes.
- Capturado em: `2026-12-16T03:40:21.432105+00:00`.
- Commit da captura: `1dcc87b55238653a111784e678a11f18d86e1cf0`.
- Recibo SHA-256: `d551d50f5318cac290c040dd7891d33e2c29bc4d039af27d0e9eb2b56aeecdcc`.
- Par original: `C:\dev\tmp\140\nuccf-captura-2\planalto_cf_1988_compilada_0098.{recibo.json,html}`.
- Registro externo: `C:\dev\orq\estado\tnuccapturaf\registro_captura.md`.

O hash bruto não é reproduzível; a importação não prova a origem de rede.
Essa prova depende do recibo da rota e do registro de execução do supervisor.
O registro distingue a primeira chamada recusada e a segunda e última chamada,
autorizada pela decisão superveniente. A segunda registra robots 404 e documento
200 no host `www.planalto.gov.br`, com UA HeadlessChrome identificado pelo projeto.
Contagens de cookies omitidos não são valores de cabeçalhos de cookie.

Já havia capturas reais de outras leis do Planalto na raiz de `tests/fixtures`;
não havia captura real da CF suficiente para esta tarefa. A nova fixture é
publicada pelo script em `tests/fixtures/planalto/`, com corpo e metadados no
manifesto. Derivados sintéticos dos testes ficam somente em diretórios temporários.
