# STF: API de jurisprudência por janela de data (Task J3.1)

Roteiro de operação e de captura. Decisão: [`XXXX-stf-api-janela-de-data`](../decisoes/XXXX-stf-api-janela-de-data.md). Este documento
não traz evidência de acesso à fonte: a qualificação da rota (decisão 0107, que a liga) e as capturas oficiais são do projeto.

## 1. Estado da coleta: desligada

A rota só sai para a rede com `stf_portao.ROTA_QUALIFICADA = True`, constante que só muda junto da decisão de qualificação (0107); não há variável
de ambiente nem opção que a ligue. **Robots antes de ligar:** o `robots.txt` de `jurisprudencia.stf.jus.br` hoje serve o HTML da aplicação (não é um robots.txt) e o conector não o consulta; por isso
`stf_portao.PORTAO_ROBOTS` é `None` e a rota ligada sem esse portão recusa antes da rede e de qualquer débito (`stf_api_robots_sem_portao`). Ligar a rota exige antes uma decisão
sobre robots e um portão conectado (só o retorno explícito `True` permite o pedido; `None`, `False` ou qualquer outro valor recusa com `stf_api_robots_vetado`, antes da rede e do débito); um teste falha se `ROTA_QUALIFICADA` for verdadeira com `PORTAO_ROBOTS` vazio. Desligada, a coleta (`StfConnector.coletar_janela`) e a captura por consulta recusam antes de qualquer chamada, com
`unavailable(stf_api_coleta_desligada)`. O `fetch` e a captura por URL recusam o host da API sempre (`stf_api_fora_do_fetch`, `ValueError`), sem portão, débito nem espera.

Ligada, cada envio passa por um portão (`freoa_verifica/connectors/stf_portao.py`), com estado em `<home>/stf/api.json` sob trava de arquivo:

| Recusa (antes da rede) | Quando |
|---|---|
| `stf_api_host_bloqueado` | o host está parado (vale entre janelas e processos): desafio de borda, 401, 403 ou 429, resposta ilegível, 2xx que não é 200 com envelope válido ou pedido pendente sem resultado |
| `stf_api_teto_diario` | 10.000 pedidos no dia UTC, somados entre janelas e processos do mesmo `FV_HOME` |
| `stf_api_estado_invalido`, `stf_api_estado_indisponivel` | estado ilegível, fora do esquema (inclusive relógio que volta) ou que não se grava |

Limites: `>= 5 s` do FIM de um pedido ao início do seguinte, também entre processos (a trava de arquivo do estado fica tomada durante o pedido
inteiro), 1 pedido por débito (sem repetição automática), até 250 documentos por página, sem paralelismo, sem seguir
redirecionamento. O estado é por `FV_HOME`: homes distintos têm cotas independentes. Junto do débito, antes do envio, grava-se um bloqueio `pendente`; ele só sai quando o resultado do pedido está gravado. Processo que morre ou gravação que falha deixa a marca, e o próximo pedido recusa sem rede (`stf_api_host_bloqueado`) até o operador reabrir. Único risco residual: o débito é do dia em que o envio começa; se a meia-noite UTC passar dentro do transporte, o dia seguinte pode ter 1 pedido além do teto.

**Bloqueio do host.** O host para (`stf_api_host_bloqueado`, vale entre janelas e processos) com o cabeçalho `x-amzn-waf-action` em qualquer resposta, 401, 403 ou 429,
2xx que não seja 200 com envelope válido, resposta ilegível (tipo, charset ou compressão recusados, corpo truncado, JSON inválido ou fora do esquema), erro com
marcador de desafio ou pedido pendente sem resultado gravado (processo morto ou resultado não gravado; confira que nenhum processo está em curso antes de reabrir).
Envelope válido nunca bloqueia por palavras do conteúdo (a ementa pode citar "captcha"). O host só fica livre com PROVA POSITIVA de resposta: neste pedido o transporte devolveu uma resposta HTTP (avisada por `ao_responder=` de `connector_fetch`, antes de qualquer mapeamento; resposta reaproveitada da guarda não conta). Com ela, os demais 4xx e o 5xx comum encerram só a janela. Sem ela, qualquer desfecho BLOQUEIA (categoria `sem_resposta`): falha de rede, DNS ou prazo (antes não bloqueava), erro interno, recusa de política, falha copiada do cache da guarda e o 3xx comum (redirecionamento passa a bloquear: numa API JSON é anômalo e muitas vezes desafio); o 302 com `x-amzn-waf-action` é desafio provado e grava `ambiental_desafio`, não `sem_resposta`. O destino do redirecionamento não é consultado em nenhum dos casos. O transporte não distingue falha de rede de erro interno; por isso é falha fechada. Um pedido sem resposta registrada nunca termina normalmente (sucesso vindo do cache da guarda levanta `stf_api_sem_resposta`, sem corpo nem recibo de sucesso) e grava sempre `sem_resposta`, mesmo que a exceção copiada traga recusa da fonte; reentrada na mesma thread é recusada (`stf_api_reentrada`). `fork` com pedido em andamento não é suportado; cada processo coletor deve ser iniciado novo (como nos testes entre processos). `sem_resposta` significa que o transporte não devolveu resposta aceita nesta chamada (queda, prazo, ou resposta recusada pelo próprio transporte: tipo, charset ou corpo cortado; ou resposta registrada, mas o tratamento interno falhou com exceção que não é `Unavailable`, por exemplo erro no leitor do envelope). Exceção inesperada (leitor do envelope ou qualquer ponto depois do débito) bloqueia o host (`sem_resposta`) e sobe como `unavailable` de motivo `stf_api_excecao_inesperada`, com o tipo da exceção nos detalhes (nunca o texto livre) e a original encadeada; exceção inesperada do portão de robots bloqueia o host sem débito e sobe como `stf_api_robots_excecao` (o veto por `Unavailable` do próprio portão segue sem bloquear). Antes de reabrir, confira a rede E a resposta da fonte. O pedido seguinte recusa com `stf_api_host_bloqueado` sem categoria de desafio. Depois de conferir a causa (rede, DNS, log), reabra com `PortaoApi().liberar_bloqueio()`. Depois da gravação da marca `pendente`, `KeyboardInterrupt` e `SystemExit` a deixam, que também mantém o host parado. Para
desbloquear, depois de decisão do projeto, use `PortaoApi().liberar_bloqueio()` ou ponha `"bloqueio": null` no arquivo de estado: só o bloqueio sai,
o contador do dia e o último envio ficam.

## 2. Roteiro de captura (pelo instrumento do projeto, com recibo)

As fixtures dos testes (`tests/fixtures/stf/stf_api_janela_*.json`) são SINTÉTICAS, inventadas, sem recibo e sem relação com capturas. As
capturas oficiais saem do roteiro abaixo, com chaves próprias (`stf_api_captura_*`), gravadas numa pasta FORA do repositório (`--saida`, obrigatória;
o instrumento recusa destino dentro do checkout). A conferência de dados pessoais (sem pessoa natural como parte nem advogado particular) é feita
sobre essa pasta, antes de qualquer cópia para `tests/`.

```
python scripts/capturar_stf_janela.py                                                   # lista o plano, sem rede
python scripts/capturar_stf_janela.py --executar --saida PASTA               # captura todas
python scripts/capturar_stf_janela.py --executar --saida PASTA --chave NOME  # só uma
```

Seis `POST` a `https://jurisprudencia.stf.jus.br/api/search/search` (único host), User-Agent identificado, 6 s entre eles, sempre por janela:
acórdãos de 10 a 12/11/2026, um acórdão de 02/10/2025, uma decisão de 29/12/2024, a súmula vinculante de 19/10/2023, súmulas comuns de
26/11/2003 e as súmulas de 17/10/1984. Cada um é feito por `scripts/capturar_fixture.py --conector stf --consulta ...`; desafio, recusa ou erro
interrompem o roteiro, e cada pedido conta no teto diário. A sonda do projeto deve decidir, antes, a leitura do `robots.txt` do host da API e
confirmar que o User-Agent do produto passa no volume do roteiro.
