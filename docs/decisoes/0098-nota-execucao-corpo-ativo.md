# 0098 — Nota de execução: corpo bruto no adaptador ativo

30/11/2026. Registro do Desenvolvedor, por instrução expressa do supervisor sobre
a base `641ca2d`. Não altera a especificação da 0089 nem constitui aceite do marco.

A captura ativa passa a usar a alternativa (a) autorizada: pausa no estágio de
resposta, com `Fetch.enable` restrito à URL literal e a `Document`. A validação do
evento exige o quadro principal, sessão, URL, GET e `networkId` do pedido observado.
Somente `Fetch.getResponseBody` com `base64Encoded=true` fornece os bytes.
`Fetch.continueResponse` contém apenas `requestId`; nenhuma alteração de resposta
é admitida pela lista de comandos do adaptador ativo.

O corpo é projetado para o buffer da porta existente após todos os `dataReceived`
reais, antes de entregar o `loadingFinished` real à porta. Não são inventados
eventos de dados nem contadores. A porta confronta o comprimento do corpo com a
soma dos `dataLength`. A admissão espera também o ACK de continuação, mantém a
correlação da chave, confronta status/cabeçalhos Fetch com Network/ExtraInfo e
valida o total codificado final contra os contadores codificados observados.
ExtraInfo pode chegar antes da pausa ou depois do término; não é substituído
pelos metadados Fetch. As demais validações da porta permanecem intactas.

A alternativa (b) não garante uma janela de atendimento para resposta curta:
o código já enviava streaming no pedido, antes de `responseReceived`. O protocolo
não promete que sua resposta chegue antes do término. A variante com
`Fetch.takeResponseBodyAsStream` foi descartada porque o contrato CDP diz que a
resposta não pode ser continuada tal como recebida após tomar o stream.

Fontes técnicas primárias consultadas nesta rodada:

- [Fetch.pdl](https://raw.githubusercontent.com/ChromeDevTools/devtools-protocol/master/pdl/domains/Fetch.pdl):
  pausa no estágio Response, correlação `networkId`, continuação sem parâmetros
  de alteração, restrição de `takeResponseBodyAsStream`.
- [Interceptor do Chromium](https://raw.githubusercontent.com/chromium/chromium/main/content/browser/devtools/devtools_url_loader_interceptor.cc):
  `StartLoadingResponseBody` aplica Content-Encoding quando necessário;
  `BodyReader::OnDataAvailable` acumula bytes e `OnDataComplete` usa base64,
  sem conversão de charset.
- [FetchHandler do Chromium](https://raw.githubusercontent.com/chromium/chromium/main/content/browser/devtools/protocol/fetch_handler.cc):
  `ContinueResponse` sem campos opcionais usa modificações vazias.

As fontes descrevem o upstream consultado, não substituem o ensaio da versão
Brave instalada. O observador passivo, sua lista de métodos e o transporte não
recebem alterações nesta rodada. Resultados e limitações ambientais constam de
`C:\dev\tmp\codex-0098\relatorio2.md`.
