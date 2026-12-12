# XXXX - STJ: leitura dos pacotes de íntegras por época

Status: proposta.

Data: 08/12/2026.

Numeração a cargo do mantenedor. Parte da Task J2.3 do plano 1.5.0. Base: o ramo `feat/stj-integras-1.4` (a9bcf88) e a
decisão 0044 desse ramo (não está na `main`). Plano de captura e roteiro em [`docs/operacao/stj-integras-captura.md`](../operacao/stj-integras-captura.md).

## Problema

A decisão 0044 do ramo aceita para o parser UM formato de pacote diário (metadados `SeqDocumento`/`NM_MINISTRO`, data
`AAAA-MM-DD`, ZIP com `<seq>.txt` na raiz) e foi provada só com a amostra de 08/10/2026. Os pacotes oficiais de
quatro dias mostram, para 23/12/2022, 04/01/2023 e 11/07/2023, pacotes de outra forma: chaves `seqDocumento` e
`ministro`, datas em inteiro de milissegundos, `processo` com espaços à direita, `recurso` por extenso e os textos em
`AAAAMMDD/<seq>.txt` com um `metadadosAAAAMMDD.json` na raiz do ZIP. O leitor do ramo recusaria o ZIP pelo nome do membro e
descartaria todos os itens dos metadados por falta de `SeqDocumento`. O plano 1.5.0 pede que formato diferente entre como
regra explícita da época, com fixture, sem afrouxar a regra geral, e que metadados de uma época com ZIP de outra
recusem o par inteiro (Review Focus 1).

O bloqueador de auditoria do ramo (`docs/auditoria/1.4.0/pr10-adiamento.md`, B1 e I1) é do vínculo texto-espelho
(`combinar`), não da leitura do pacote. Esta decisão trata só da leitura.

## Decisão

1. **Só a leitura.** `freoa_verifica/connectors/stj_integras.py` traz a leitura da 0044 do ramo (`ler_metadados`, `ler_textos`,
   `ler_textos_detalhado`, validador estrito de ZIP, limites e confronto local x central, UTF-8 estrito) portada do ramo,
   sem `combinar`, `classe_tokens`, `Integra` e `Resultado`. Os nomes e os motivos de recusa são os do ramo. A única
   mudança estrutural é o percurso do ZIP, que passa a aceitar um classificador de nomes (`percorrer_zip`); com o
   classificador da época atual, `ler_textos_detalhado` faz exatamente o que fazia. Três acréscimos desta porta, todos no leitor de ZIP: (1) membro cujo TIPO declarado nos 16 bits altos de
   `external_attr` (`S_IFMT`) é diferente de arquivo regular (link simbólico, dispositivo, fifo, socket, diretório) recusa o
   recurso (`zip_membro_nao_regular`), em qualquer `create_system`, e os 16 bits baixos (atributo DOS) valem em conjunto
   FECHADO, só 0x20 e 0x0 (o bit de diretório, 0x10, e qualquer outro recusam); (2) flags do ZIP em conjunto fechado, só os bits 3 e 11; cifra (bit 0) sai com `zip_criptografado` e
   qualquer outro bit com `zip_flags_nao_suportadas`; (3) texto de membro vazio, ou só de espaço, BOM ou NUL, sai como
   entrada recusada (`zip_texto_vazio`), não como texto de hash do vazio.
2. **Época por assinatura fechada.** `freoa_verifica/connectors/stj_integras_epocas.py` (camada pura: bytes para
   estrutura, sem rede, banco nem relógio) identifica a época pelo conjunto EXATO de chaves de cada item e pelo tipo de
   cada valor (na `atual`, `dataPublicacao`, `dataRecebimento` e `dataDistribuição` em texto só valem se forem `AAAA-MM-DD` e data real;
   senão o item é recusado, `data_publicacao_invalida`, `data_recebimento_invalida` ou `data_distribuicao_invalida`, e o
   pacote segue). Um pacote DIÁRIO tem uma só data de publicação: itens de mais de uma `dataPublicacao` legível, entregues
   ou recusados por outro motivo, recusam o par (`datas_de_publicacao_mistas`); texto do ZIP cujo `seq` não tem item
   entregue não é entregue (`textos_recusados`, `item_nao_entregue`). Isso vale nas épocas sem dia de pasta (`atual`, ou
   `2022_2023` com o ZIP e o JSON sem dia). Na `2022_2023` com dia de pasta (ZIP em subpasta `AAAAMMDD/`) o dia da pasta é a
   âncora: o item de outro dia é recusado SOZINHO (`data_publicacao_diverge_do_dia_do_zip`) e o pacote segue. Exemplo: na
   pasta `20230518`, o item `1001` com publicação de 19/05 sai recusado e o `1002` de 18/05 é entregue. Duas épocas, cada uma com UMA assinatura, e só com as formas que alguma fixture prova: `atual`
   (`dataDistribuição` com cedilha, em texto; `assuntos` em texto; `recurso` e `descricaoMonocratica` texto ou nulo)
   provada pelo pacote de 26/12/2024 (formato) e pela `metadados.json` herdada do ramo; `2022_2023` provada pelos pacotes de
   23/12/2022, 04/01/2023 e 11/07/2023 (`recurso`, `teor` e `descricaoMonocratica` texto ou nulo; `assuntos` texto; as
   três datas inteiras). Chave a mais ou a menos, tipo diferente, `bool` no lugar de inteiro, itens de épocas
   diferentes no mesmo arquivo, e também a forma `atual` sem cedilha, com `dataDistribuição` ou `assuntos` nulos:
   `epoca_nao_prevista`, recusa do par inteiro. Essa restrição vive só nesta camada; `ler_metadados`, portado, não a faz.
3. **Disposição do ZIP.** Duas disposições, também fechadas: `raiz` (`<seq>.txt`) e `subpasta_data` (`AAAAMMDD/<seq>.txt`
   de um só dia válido mais um único `metadadosAAAAMMDD.json` na raiz, do mesmo dia). Qualquer outra (pasta funda, dois
   dias, dois JSON, nome fora do padrão) é `epoca_nao_prevista`. ZIP sem membro combina com qualquer época. O percurso
   segue o do ramo: estrutura estrita, limites (5.000 entradas, 2 MiB de diretório, 200 MB, 5 MB por entrada, razão
   100), confronto local x central; o JSON interno passa pelos mesmos limites e uma divergência dele recusa o par.
4. **Época mista.** Só duas combinações valem: metadados `atual` com ZIP na raiz e metadados `2022_2023` com ZIP em
   subpasta. Qualquer outra combinação de época e disposição reconhecidas é `epoca_mista`: recusa do par, uma exceção
   (`PacoteRecusado`, subclasse de `IntegrasInvalidas`) e nenhum item entregue. Não há vínculo parcial. Par incoerente:
   texto no ZIP cujo `seq` não existe nos metadados (pacote de outro dia, por exemplo) recusa o par
   (`texto_sem_metadado`); o inverso, item sem texto no ZIP, continua valendo.
5. **Regras da época `2022_2023`.** (a) `dataPublicacao` em milissegundos vira `AAAA-MM-DD` só se for exatamente
   00:00:00.000 em -03:00 ou em -02:00 e, com ZIP em subpasta, se a data for o dia do ZIP (a pasta, ou o nome do JSON interno quando o ZIP só tem ele; `data_publicacao_diverge_do_dia_do_zip`). Sem dia
   para conferir (ZIP vazio), vale só a meia-noite em -03:00: a mesma data em -02:00 poderia ser a véspera. Outro
   instante, valor negativo ou fora do intervalo recusa o item com motivo (`data_publicacao_nao_e_meia_noite_brt`,
   `data_publicacao_fora_do_intervalo`). Observação, sem explicação confirmada: em 23/12/2022 e 04/01/2023 o instante é
   02:00Z, meia-noite em -02:00, embora o Brasil não tenha horário de verão desde 2019 (provável fuso de servidor com
   horário de verão). Fora de -03:00 e -02:00 o item é recusado (teste com -01:00 e -04:00). (b) `dataRecebimento` e
   `dataDistribuicao` não são convertidas, porque nem sempre caem à meia-noite: ficam em milissegundos em
   `ItemPacote.literais`. (c) `recurso` por extenso fica LITERAL em `ItemPacote.recurso_por_extenso`; o item canônico não
   leva a chave `recurso`. Atenção: o `_classe_da_integra` do ramo lê item sem essa chave como "sem recurso"; quem
   vincular itens desta época TEM de consultar `recurso_por_extenso` (ponto aberto abaixo; nenhuma sentinela inventada). (d) `processo` perde os espaços à
   direita. (e) `ministro` vira `NM_MINISTRO`; os demais campos mantêm nome e valor. A época `atual` passa sem alteração.
6. **`seqDocumento` repetido.** Cópias idênticas colapsam e são contadas, só quando o item é entregue (cópias de item recusado não entram em
   `duplicatas_identicas`) (caso observado em 11/07/2023: 3 pares
   idênticos); com dados diferentes todas as cópias são recusadas (`seq_repetido_divergente`), sem escolher uma (caso
   não observado nas fixtures; regra conservadora). A regra vale nas duas épocas. `seqDocumento` fora de 0 a 10^15 - 1
   é recusado (`seq_invalido`) ANTES do agrupamento, porque inteiros múltiplos de 2^61 - 1 colidem no hash e tornariam
   o agrupamento quadrático. O texto do ZIP daquele seq
   não é entregue: vai para `textos_recusados` (`item_nao_entregue`), porque o ZIP não sabe qual item é o certo.
7. **JSON interno.** Na disposição em subpasta, o JSON interno tem de ser idêntico byte a byte aos metadados externos
   (`metadados_internos_divergentes`, recusa do par).
7a. **Endurecimentos só desta camada.** Chave repetida num objeto dos metadados (que `json.loads` aceitaria em silêncio,
   valendo a última) recusa o par (`metadados_chave_repetida`). As quatro exceções que as funções portadas deixam
   escapar sem serem `IntegrasInvalidas` (inteiro de mais de 4.300 dígitos, JSON profundo demais, "version needed" de ZIP
   não suportada, nome com flag UTF-8 inválido) viram `IntegrasInvalidas` com motivo em `ler_pacote`, por tupla
   explícita. As funções portadas, chamadas direto, mantêm o comportamento do ramo (as três diferenças do porte estão no item 1).
8. **Plano de captura.** `captura.py` ganha o plano `stj` por consulta fechada (duas formas de GET ao host
   `dadosabertos.web.stj.jus.br`, nunca `/api/`), `registrar_fixture` ganha `pasta` opcional (para
   `tests/fixtures/stj_integras/<aaaa-sN>/`, a convenção da Task 0.2) e `scripts/capturar_stj_integras.py` traz o roteiro
   (que, na gravação no repositório, confere antes do primeiro pedido se a chave já consta do manifesto). Toda captura `stj`
   (consulta, `--url`, sonda; roteiro e `capturar_fixture`) passa por `connectors/stj_portao.py`, o mesmo núcleo do portão da
   Câmara (decisões 0080 e 0081): `robots.txt` lido e guardado no estado local antes do primeiro pedido e decidindo o caminho
   (um caminho vetado recusa antes da rede), intervalo de 10 s por host (ou o `Crawl-Delay`, se maior) por marca em disco e
   trava de arquivo entre processos, teto diário persistente de 8.000 pedidos (dia civil de America/Sao_Paulo do ENVIO, somado entre
   instâncias e processos, com o `robots.txt` contando; relógio que recua e estado ilegível recusam; a trava de arquivo do host fica tomada durante o pedido inteiro, o intervalo conta do FIM do último pedido e um fim não gravado vale início mais tempo-limite), **risco residual:** um pedido que atravessa a meia-noite deixa, no pior caso, no máximo 1 pedido POR HOST além do teto do dia seguinte (o débito vai para o dia em que ele sai), nenhum redirecionamento e nenhuma repetição, sempre com o
   User-Agent identificado. Antes de pedir, recusa qualquer `<chave>.<extensão>` já existente no destino. O plano de
   íntegras só aceita o UUID do conjunto de íntegras (constante única, usada pelo roteiro; isso prova qual segmento
   entra na URL, não a filiação do recurso ao conjunto, que o servidor é quem responde) e
   `--pasta` só vale se o caminho final resolvido ficar dentro de `tests/fixtures`, sem atalho. Detalhe em
   `docs/operacao/stj-integras-captura.md`. O conector `stj.py` não muda (já sem `/api/`, decisão 0106). No portão comum (`camara_portao.Portao`) entram só
   ganchos opcionais que Câmara e Normas não usam e que, sem uso, deixam o comportamento idêntico ao anterior (há teste):
   três chaves de rota (`prefixos`, `max_bytes`, `timeout`) e três métodos (`_referencia_do_ritmo`, com avanço 0 no portão
   comum; `_marcar_inicio`; `_depois_do_pedido`, que não faz nada). A guarda de execução e o resto do portão comum não mudam.
9. **Limites não mudam.** Nenhum limite do leitor foi afrouxado; o que passar deles continua RECUSADO com o motivo do
   limite (`zip_entradas_excedidas`, `zip_descompactado_excedido` etc.). Não se mediu aqui quais dias da listagem passam.
10. **Fixtures.** Nenhuma é captura nossa: todas as entradas do manifesto são `sintetica` (e os recibos de captura saíram).
   Todos os metadados (os quatro das pastas e o da raiz) são inventados (valores fictícios, sem nome de pessoa, de relator ou de parte, com processos fictícios; os de 2022 e 2023 por `metadados_sinteticos` em `scripts/recortar_stj_integras.py`), e o JSON interno de cada ZIP é o mesmo arquivo, byte a byte, porque o leitor o exige idêntico ao externo (item 7). Só os `seqDocumento` dos textos mantidos são os dos originais, para o cruzamento; do restante dos metadados reais ficam apenas o `tipoDocumento` e, nas quatro pastas de semestre, a `dataPublicacao` do pacote (data pública; no par da raiz a `dataPublicacao`, 2026-11-03, também é inventada), e `teor`, `recurso`, `descricaoMonocratica` e as datas de recebimento e distribuição são inventados (o leitor só confere tipos, nenhum enum). Os ZIP oficiais
   trazem decisões que nomeiam pessoas, em boa parte habeas corpus: nenhum texto oficial entra, nem como recorte. Os textos dos ZIP são INVENTADOS (português jurídico
   genérico, sem nome de pessoa, sem número de processo e sem trecho de decisão), com 1, 2, 2 e 3 textos por lista fixa de `seqDocumento`, e preservam a disposição:
   a ordem e os nomes de membro, os atributos das entradas, o marcador de tipo, os separadores `<br>`, CR e LF e o número de segmentos (o JSON interno é o inventado). A recaptura oficial e a regeneração dos recortes
   ficam com os mantenedores, via `scripts/recortar_stj_integras.py` (`create_system` fixo em 3, para o mesmo resultado em qualquer plataforma), depois da leitura do Termo de Uso; os
   testes de leitura valem para os textos inventados (com os originais no lugar não foram exercitados); os testes do próprio gerador (`tests/test_recortar_stj_integras.py`)
   valem para a estrutura publicada e são PULADOS, com a razão, só se o ZIP do repositório tiver o sha256 do original registrado no manifesto (o teste de hash também pula quando a zlib local produz outro fluxo DEFLATE; a comparação de estrutura continua). O par herdado do ramo (`metadados.json` e `textos.zip`) NÃO é
   idêntico ao do ramo: o item cujo texto identificava pessoa natural como parte foi retirado, ficando 2 itens e 2 textos,
   e o manifesto o declara. A recaptura oficial dos metadados fica com o projeto.
11. **Itens de decisão.** O leitor entrega itens de qualquer `tipoDocumento` que case a assinatura, inclusive `DECISÃO`
   (monocrática), com o seu texto. Há itens `DECISÃO` nas fixtures (inclusive nas inventadas); o par herdado traz um. Nada filtra por tipo nesta camada; o que fazer com decisão monocrática é do vínculo.

**O que a conferência prévia não cobre.** A captura só confere antes da rede as condições locais que impediriam a publicação; o resto
(falha de gravação depois do pedido, queda entre corpo e recibo) custa um GET. A lista fechada e a recuperação estão no manual
(`docs/operacao/stj-integras-captura.md`, seção 1).

## Fora desta decisão

- Vínculo íntegra-espelho (`combinar`) e o bloqueador B1/I1 do `pr10-adiamento.md`: a identidade sem inferência e a
  segmentação tipada ficam com a I2.6. A regressão I2 do passe final (setor extensível ZIP64 com tamanho declarado válido)
  entra aqui, porque é do leitor de ZIP.
- Tradução de `recurso` por extenso para sigla (`AGRAVO REGIMENTAL` para `AgRg`): é do vínculo e fica com ele. Esta
  camada só preserva o texto.
- Acervo, gravação de `decision_document`, `obter_integra`, tratamento de decisões monocráticas (a leitura as entrega
  como qualquer item; ver 11), listagem de recursos (Task 0.1), `service.py` e MCP.
- Épocas ainda não vistas: os dias entre as observações, e qualquer outra grafia
  de chave. O leitor não recebe o período do recurso, só o conteúdo: saem `epoca_nao_prevista` ou `epoca_mista` conforme o
  FORMATO encontrado, até haver fixture real e regra própria.

## O que os pacotes oficiais mostraram (`docs/operacao/stj-integras-captura.md`, item 5)

- A disposição do ZIP de 23/12/2022 é a de subpasta; os três pacotes `2022_2023` (23/12/2022, 04/01/2023, 11/07/2023)
  têm exatamente a assinatura da regra, e o de 26/12/2024 é a `atual`.
- Pelos nomes da listagem, `AAAAMMDD.zip` vai de 03/05/2022 a 02/02/2024 e `textosAAAAMMDD.zip` cobre 04/01/2021 a
  31/01/2022 e 03/02/2024 em diante, sem sobreposição. Nomes não são formato: a fronteira de formato continua a medir
  dentro dos arquivos.
- `dataPublicacao` em milissegundos nem sempre é meia-noite em -03:00 (item 5a): a regra aceita também -02:00.
- O `seqDocumento` repetido de 11/07/2023 é idêntico em todos os casos.

## Pontos abertos para o mantenedor

- As fronteiras entre as épocas são desconhecidas: só se viram quatro dias. A S-STJ (Task 0.2) as mede; o que ela trouxer
  entra em OUTRA pasta e OUTRA chave, com recibo, sem trocar as fixtures sintéticas deste PR (manual, seção 3, item 6).
- Formato não visto: cargas mensais (`metadados202202.json`, `202203`, `202204`, `202207`, `202207.zip`), recursos de
  nome `___`, janeiro a abril de 2022 e 2021. O leitor não recebe o período do recurso, só o conteúdo: cada um sai
  `epoca_nao_prevista` ou `epoca_mista` conforme o FORMATO encontrado, e um recurso que traga o formato de uma época
  conhecida é lido como essa época.
- Só a disposição de `20221223.zip`, `20230104.zip` e `20230711.zip` foi vista para 2022 e 2023. `2022_2023` com ZIP na
  raiz é `epoca_mista`; se aparecer, vira regra explícita nova, com fixture.
- A assinatura da `2022_2023` exige inteiros em `seqDocumento`, `dataPublicacao`, `dataRecebimento` e `dataDistribuicao` e
  texto em `tipoDocumento`, `numeroRegistro`, `processo`, `ministro` e `assuntos`; só `recurso`, `teor` e
  `descricaoMonocratica` podem ser nulos. `null` em qualquer um dos outros sai `epoca_nao_prevista`, de propósito.
- `seqDocumento` repetido e divergente: nenhum caso observado; a regra de recusar todas as cópias é conservadora. Qual
  cópia vale, se alguma, é do vínculo.
- `recurso` por extenso: o vínculo do ramo (`_classe_da_integra`) trata item sem a chave `recurso` como "sem recurso";
  quem vincular itens da `2022_2023` tem de consultar `ItemPacote.recurso_por_extenso`.
- O -02:00 de 23/12/2022 e 04/01/2023 não tem explicação confirmada. Outro instante em dia de outra época é recusado, e a
  causa deve ser investigada, não contornada.
- Termo de Uso do portal (https://bdjur.stj.jus.br/jspui/handle/2011/179190, apontado na página inicial do portal): NÃO LIDO por este PR (#100); a leitura e a conferência da licença ficavam com o projeto. Situação atual: lido e aprovado pelo titular em 11/12/2026 (ver `docs/operacao/stj-integras-captura.md`, item 3.7).

## Testes

`tests/test_stj_integras.py` (leitura, do ramo, com expectativas mantidas e testes novos para as diferenças da porta e para a regressão I2),
`tests/test_stj_integras_epocas.py` (épocas; casos sintéticos montados com `tests/zip_util.py`, declarados, e uma seção com
as fixtures de `tests/fixtures/stj_integras/`, carregadas por `tests/stj_integras_fixtures.py`: metadados e textos de ZIP inventados, na disposição dos pacotes oficiais, ver
`docs/operacao/stj-integras-captura.md`), `tests/test_captura_stj_integras.py` (plano, portão com robots, ritmo e teto diário, roteiro e `capturar_fixture`, sem
rede, com transporte e relógio simulados) e `tests/test_recortar_stj_integras.py` (o gerador dos recortes, sobre ZIP sintético montado por bytes, e a estrutura dos ZIP publicados; pulado se o ZIP do repositório tiver o sha256 do original registrado no manifesto; o teste de hash do recorte também pula quando a zlib local produz outra saída DEFLATE, e a comparação de estrutura continua).
