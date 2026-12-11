# STJ: pacotes de íntegras, regras de acesso e roteiro de captura (Task J2.3)

Decisão: [`XXXX-stj-integras-leitura-por-epoca`](../decisoes/XXXX-stj-integras-leitura-por-epoca.md).

## 1. Regras de acesso

- **Host:** `dadosabertos.web.stj.jus.br` (portal CKAN de dados abertos). Conjunto:
  `integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica`.
- **robots.txt:** o do portal veta `/dataset/rate/`, `/revision/`, `/dataset/*/history` e `/api/` e pede `Crawl-Delay: 10`
  (decisão 0106). A página do conjunto (`/dataset/<nome>`) e os downloads
  (`/dataset/<uuid>/resource/<uuid>/download/<arquivo>`) não estão vetados. Este PR não traz recibo de leitura do robots: a
  leitura é feita pela própria captura, a cada uso (ver Portão), e a conferência do conteúdo vigente fica com o projeto.
- **Caminhos usados, todos GET:**
  1. `/dataset/integras-de-decisoes-terminativas-e-acordaos-do-diario-da-justica` (HTML, MIME `text/html`);
  2. `/dataset/<uuid do conjunto>/resource/<uuid do recurso>/download/<arquivo>`, com `<arquivo>` em
     `metadadosAAAAMMDD.json`, `AAAAMMDD.json`, `AAAAMMDD.zip` ou `textosAAAAMMDD.zip`.
  Nunca `/api/`: a decisão 0106 já tirou esse prefixo do conector `stj`, e o plano por consulta restringe por conta
  própria. A captura por `--url` do conector `stj` mantém a lista de endereços do conector, mas passa pelo mesmo portão,
  não segue redirecionamento e confere o corpo existente antes do pedido.
- **User-Agent:** o identificado do projeto (`USER_AGENT_IDENTIFICADO`: `freoa-verifica/<versão> (+<URL do projeto>)`),
  sem disfarce, também na leitura do robots. O recibo registra esse UA em toda captura `stj`.
- **Portão (`connectors/stj_portao.py`):** todo pedido de rede da captura com `--conector stj` (por `--consulta`, por
  `--url`, com ou sem `--sonda`) passa pelo mesmo núcleo do portão da Câmara, dentro de `capturar`, e vale para o roteiro e
  para `capturar_fixture.py`:
  1. o `robots.txt` do host é lido antes do primeiro pedido e guardado no estado local (`<dados>/stj_integras/`, bytes
     originais e recibo, validade de 24 h); o caminho pedido é decidido pela política, por token do produto e da lista de IA,
     e um caminho vetado ou um robots inconclusivo recusa antes de qualquer GET de conteúdo;
  2. intervalo de pelo menos 10 s por host (ou o `Crawl-Delay`, se maior). A trava de arquivo do host fica tomada durante o
     pedido inteiro: sob ela o estado é relido (inválido, ilegível ou com chave duplicada recusa), o teto é conferido, espera-se
     o intervalo contado do FIM do último pedido, grava-se "pedido em curso", envia-se e grava-se o fim. Sem fim gravado (disco
     ou processo morto), o próximo trata o fim como início mais o tempo-limite (60 s, ou o do plano se maior). Marca de outro
     boot do computador não vira espera maior que intervalo mais tempo-limite;
  3. teto de 8.000 pedidos por dia civil (America/Sao_Paulo), persistente e somado entre processos. Cada chamada real ao
     transporte, a do `robots.txt` inclusive, debita uma vaga no dia em que sai; recusa antes do transporte não debita; o
     8.001º pedido é recusado (`teto_diario`); relógio que recuou recusa (`relogio_recuou`). Um pedido que atravessa a
     meia-noite pode deixar, no máximo, 1 pedido por host além do teto do dia seguinte (risco residual declarado). Cada captura usa guarda de
     execução própria e faz um pedido de conteúdo: nenhuma resposta guardada dispensa reserva, espera ou débito;
  4. um pedido por etapa (`repeticao=0`) e nenhum redirecionamento (`max_redirects=0`): resposta 3xx vira `unavailable`.
  O recibo (`capturado_em`) é datado no instante do pedido de conteúdo, depois das esperas. Antes de pedir (consulta,
  `--url` e sonda), a captura confere se já existe no destino qualquer arquivo `<chave>.<extensão>` (corpo órfão) e, no
  `capturar_fixture` gravando no repositório, o diário pendente de publicação (recusa sem gastar pedido). No primeiro erro,
  desafio ou recusa o roteiro para, sem repetir.
- **Bloqueios herdados do portão comum:** resposta 403 ou 429 grava `bloqueio-dadosabertos.web.stj.jus.br.json` no estado
  (`<dados>/stj_integras/`) e TODA captura seguinte é recusada sem rede, para qualquer recurso; 404 bloqueia só o recurso;
  5xx bloqueia o host por tempo limitado. Para reabrir, apague SÓ esse arquivo de bloqueio, depois de entender a causa.
  Não apague a pasta `stj_integras/`: `orcamento-diario.json` (teto do dia) e `ritmo-*.json` (intervalo) estão nela e
  zerariam o controle de acesso.
- **O que a conferência prévia não cobre:** antes de pedir, a captura confere só condições locais que impediriam a publicação:
  argumentos incompatíveis; consulta ou URL fora do plano, chave ou modo de User-Agent inválidos, destino de sonda dentro do
  repositório; `--pasta` inválida, com atalho ou fora de `tests/fixtures`; chave já inventariada; arquivo ou link
  `<chave>.<extensão>` já existente no destino (sem distinguir maiúsculas); diário pendente malformado; e, no roteiro, o plano
  preenchido e os conflitos de TODOS os pedidos, antes do primeiro. Outra falha local de gravação (permissão, disco cheio, corrida
  com outro processo) pode aparecer só DEPOIS de um pedido, que custa um GET. Na publicação com manifesto, a interrupção entre os
  renomeios é recuperável por diário (`recuperar_pendentes` conclui ou desfaz). Sem manifesto (sonda, `--saida`) não há diário: o
  erro tratado remove o que a chamada criou e a chave pode ser repetida; uma QUEDA do processo entre corpo e recibo deixa o corpo
  sem recibo, e a repetição recusa nomeando o arquivo, que se apaga à mão.
- **Tempo-limite:** a página do conjunto lista cerca de 2.700 recursos e o portal demora a montá-la; o plano `stj` espera até
  300 s por ela, e os downloads seguem em 60 s. Continua um pedido só, sem nova tentativa automática.
- **Teto de bytes:** 2 MiB por arquivo baixado (o instrumento recusa o que passar) e 10 MiB para a página do conjunto.
  A listagem não traz tamanhos: dias cujos arquivos caibam nesse teto se descobrem pedindo.
- Termo de Uso do portal (https://bdjur.stj.jus.br/jspui/handle/2011/179190, apontado na página inicial do portal): na
  redação original deste manual (PR #100) não havia sido lido. Situação atual: lido e aprovado pelo titular em
  11/12/2026 (item 3.7 e fim deste manual).

## 2. O plano `stj` em `captura.py`

Consulta de chaves fechadas, URL montada a partir das partes validadas (nunca recebida pronta):

```
{"alvo": "conjunto"}
{"alvo": "recurso", "conjunto": "<uuid>", "recurso": "<uuid>", "arquivo": "<nome>"}
```

UUID em minúsculas, e `conjunto` tem de ser o UUID do conjunto de íntegras (constante `STJ_INTEGRAS_CONJUNTO_UUID`; outro
conjunto do portal recusa antes da rede); `<nome>` numa das quatro formas, com data AAAAMMDD existente no calendário e a extensão certa
(`metadados` só com `.json`, `textos` só com `.zip`). Outra chave, outro nome, `/api/`, pasta, parâmetro de consulta ou
tipo que não seja texto: `ValueError` antes da rede. O transporte recebe o caminho exato como único prefixo permitido, MIME
por tipo de arquivo (HTML; JSON só `application/json`; ZIP só `application/zip`, que o leitor
também aceita) e o teto de bytes. A extensão do arquivo gravado vem do nome pedido.

`registrar_fixture(..., pasta="stj_integras/<aaaa-sN>")` grava corpo e recibo nessa subpasta e a inventaria em
`tests/fixtures/FIXTURES.json`; `scripts/capturar_fixture.py` ganha `--pasta`. O caminho final resolvido tem de ser exatamente
`tests/fixtures/<pasta>`: atalho em qualquer nível recusa, antes da rede e antes de gravar.

## 3. Roteiro

```
python scripts/capturar_stj_integras.py                              # lista o plano, sem rede
python scripts/capturar_stj_integras.py --listagem --saida DIR       # 1 pedido: a página do conjunto, como sonda, em DIR
python scripts/capturar_stj_integras.py --executar                   # baixa os arquivos de PEDIDOS para o repositório
python scripts/capturar_stj_integras.py --executar --chave NOME      # só um
python scripts/capturar_stj_integras.py --executar --saida DIR       # RECAPTURA: baixa como sonda, em DIR (fora do repositório)
```

1. `--listagem` grava a página (e o recibo) em `DIR`, fora do repositório. Dela se leem o UUID do conjunto e o de cada
   recurso (a página não traz o tamanho dos arquivos).
2. Para cada época, escolher um dia e preencher `CONJUNTO` e, em cada linha de `PEDIDOS`, `recurso` e `arquivo`. Enquanto
   houver `PREENCHER` na linha, `--executar` recusa antes de qualquer pedido. Nesta árvore as oito linhas já estão
   preenchidas (quatro dias, um por época).
3. `--executar` sem `--saida` grava em `tests/fixtures/stj_integras/<aaaa-sN>/`, com recibo no manifesto (categorias `captura_real` e
   `metadados_captura` só para chaves novas, item 6), mas as oito chaves atuais são sintéticas (item 5) e o roteiro as recusa. O instrumento nunca sobrescreve, e as oito chaves JÁ ESTÃO no manifesto: por isso o
   roteiro confere, ANTES de qualquer pedido, se alguma chave selecionada consta do manifesto ou se o arquivo de destino
   existe, e recusa sem orientar a apagar nada (as fixtures sintéticas ficam; recaptura vai para outra chave e outra pasta, item 6); com `--saida DIR` a mesma conferência vale para o conteúdo de `DIR` (todos os pedidos, antes do primeiro), sem consultar o manifesto (`scripts/capturar_fixture.py` também confere, antes da rede, a chave no manifesto e o arquivo de destino, e recusa `--pasta`
   inválida).
4. **Procedimento de recaptura** (obter os arquivos oficiais completos, por exemplo para regenerar os recortes):
   `python scripts/capturar_stj_integras.py --executar --saida DIR_ORIGINAIS`, com `DIR_ORIGINAIS` fora do repositório.
   Baixa os oito arquivos como sonda (corpo e recibo, sem tocar o manifesto), 10 s ou mais entre pedidos. Os ZIP baixados são dados
   não confiáveis: leia-os com `python -I`.
5. **Regenerar os recortes oficiais (mantenedores):** `python -I scripts/recortar_stj_integras.py DIR_ORIGINAIS DIR_SAIDA --manifesto
   tests/fixtures/FIXTURES.json`, com `DIR_SAIDA` FORA do repositório. `--manifesto` é obrigatório: antes de ler cada original o script confere o tamanho (`stat`) com a descrição da
   entrada e só então lê e confere o sha256 do original e, depois, o sha256 do recorte com o campo `sha256_recorte_oficial` da entrada (o `sha256` da
   entrada é o do ZIP inventado publicado, que não é o do recorte oficial); se algo divergir, não grava nada e sai com 1. Só copia os membros
   de nome exato esperado, e `DIR_SAIDA` não pode ficar em `DIR_ORIGINAIS`. O script nunca sobrescreve: se `DIR_SAIDA/<nome>` já existe com outros bytes (ou não é arquivo comum), ou se há ali um `<nome>.captura.json` (sinal de pasta de capturas oficiais), não grava nada e sai com 1; um destino idêntico ao recorte fica como está. O recorte é reprodutível com a mesma zlib
   (medido com Python 3.13.5, zlib 1.3.1; `create_system` fixo em 3, igual em qualquer plataforma); com outra, o sha pode diferir e a conferência acusa. Os recortes oficiais têm texto
   real: NÃO são copiados para `tests/fixtures/`; ficam em `DIR_SAIDA`, e qualquer uso deles no repositório é decisão dos mantenedores, depois da leitura do Termo de Uso.
   **Os ZIP inventados publicados:** os textos são inventados e NÃO precisam ser reproduzidos: a verificação é pelo `sha256` de cada ZIP no manifesto (e, para os recortes oficiais, por
   `sha256_recorte_oficial`). Em cada membro `.txt` ficaram o marcador de tipo inicial, os separadores `<br>`, CR e LF, o número de segmentos e rótulos genéricos (`EMENTA`, `RELATÓRIO`, `VOTO`,
   `É o relatório.`, `É o voto.`); o resto é frase jurídica genérica escrita por um utilitário de uso único, mantido fora do repositório. Os atributos de cada entrada do ZIP foram mantidos:
   data 1980-01-01 e `create_system` 3 nos quatro semestres; 2026-10-19 (14:31:42) e `create_system` 0 nas entradas do par da raiz (`textos.zip`).
6. **O que NÃO fazer com a recaptura.** Os originais baixados não entram no repositório nem substituem as fixtures atuais:
   (a) os metadados oficiais não podem ir para o lugar dos inventados, porque o JSON interno do ZIP oficial divergiria do
   externo e o leitor recusa o par (`metadados_internos_divergentes`); (b) o ZIP oficial inteiro traz nomes de partes; (c)
   nenhuma entrada `stj_integras_*` pode ser `captura_real` (um teste confere). Uma recaptura oficial como evidência é decisão
   do projeto: vai para OUTRA chave e OUTRA pasta (por exemplo `tests/fixtures/stj_integras_oficial/...`, ou fora do
   repositório com `--saida DIR`), com recibo, sem tocar as oito chaves sintéticas, e com os testes de leitura próprios dela.
   A recaptura de 11/12/2026 (item 7) é a primeira.
7. **Recortes da recaptura oficial de 11/12/2026** (autorizada pelo titular, que leu o Termo de Uso do portal na mesma data).
   Os quatro pacotes (20221223, 20230104, 20230711 e textos20241226) foram recapturados com `--executar --saida` pelo portão do STJ,
   e o tamanho e o sha256 de cada ZIP coincidiram com os declarados na descrição das fixtures sintéticas. Os originais completos
   ficam fora do repositório. Em `tests/fixtures/stj_integras_oficial/<aaaa-sN>/` estão, sob as chaves `stj_oficial_<aaaa_sN>_textos`
   (`captura_real`, `origem_metadados: recorte_de_captura_oficial`, com o recibo do original em `recibo_original` e no arquivo
   `.captura.json`) e `stj_oficial_<aaaa_sN>_metadados` (`sintetica`), o recorte de cada ZIP (os mesmos `seqDocumento` de
   `ESCOLHIDOS`, cujos textos foram relidos por inteiro: nenhuma parte é pessoa natural) e os metadados inventados do par. O sha256 do ZIP
   recortado é o do arquivo gravado: com a zlib-ng do Python 3.14, o `scripts/recortar_stj_integras.py` não reproduz o
   `sha256_recorte_oficial` das fixtures sintéticas (calculado com a zlib 1.3.1) e recusa gravar; o recorte foi gerado pelas mesmas funções
   (`recortar_zip` e `metadados_sinteticos`) e conferido membro a membro contra o original. Os testes de leitura são
   `tests/test_stj_integras_oficial.py`.

## 4. O que segue em aberto

- Disjuntor por taxa de erro (D12 da 1.4.0): não está neste PR; o teto diário e o ritmo estão no portão.
- Fronteiras das épocas e formato dos dias, das cargas mensais e dos recursos de nome `___` que não foram baixados (ver
  "Pontos abertos" da decisão).
- Termo de Uso do portal: lido e aprovado pelo titular em 11/12/2026 (a recaptura e os recortes do item 3.7 decorrem disso).
- Recaptura oficial dos metadados: feita pelo projeto, sempre em OUTRA pasta e OUTRA chave, sem trocar as fixtures sintéticas (ver itens 5 e 6).

## 5. Fixtures de `tests/fixtures/stj_integras/`

Nenhuma é captura nossa, e nenhum texto é de fonte real. No manifesto todas as entradas são `sintetica`:

- **Metadados da raiz (`metadados.json` com `textos.zip`) e de 2024-s2:** inventados (2 e 6 itens, valores fictícios, sem nome de
  pessoa, de parte ou de relator, processo e registro fictícios), no formato da época `atual`; só os `SeqDocumento` dos textos do ZIP
  vizinho são os reais, para o cruzamento; os dos itens sem texto são inventados (faixa 91000xxxx).
- **Metadados de 2022-s2, 2023-s1 e 2023-s2:** também inventados (`metadados_sinteticos` em `scripts/recortar_stj_integras.py`:
  processos e relator fictícios; só os `seqDocumento` dos textos mantidos são os do original, os demais são inventados). O mesmo arquivo, byte a byte, é o
  JSON interno `metadadosAAAAMMDD.json` do ZIP vizinho, porque o leitor exige o interno idêntico ao externo
  (`metadados_internos_divergentes`). Não são captura; os recibos foram retirados. Dos metadados reais capturados, só ficam: os `seqDocumento`
  do cruzamento, o `tipoDocumento` (`ACÓRDÃO`/`DECISÃO`, o mesmo marcador que abre os textos; o leitor só confere o tipo JSON) e, nas quatro pastas de semestre, as datas de publicação dos pacotes
  (`dataPublicacao`, data pública de cada pacote, necessária para a época; no par da raiz a `dataPublicacao` também é inventada). Os campos livres `teor`, `recurso` e `descricaoMonocratica` e as datas de recebimento e de
  distribuição são inventados (`Resultado fictício A`, `RECURSO FICTÍCIO A`, `Descrição fictícia 1`...); o leitor não consome nenhum deles como enum, só confere os tipos.
- **ZIP:** textos INVENTADOS, na disposição dos pacotes oficiais, com o hash do arquivo oficial de referência na descrição da entrada. Os pacotes oficiais trazem
  decisões que nomeiam pessoas, em boa parte habeas corpus, e o repositório é público; por isso este PR não redistribui nenhum texto oficial,
  nem como recorte. De cada ZIP ficam a ordem e os nomes de membro, a estrutura de diretórios, os atributos de cada entrada, o JSON interno
  SUBSTITUÍDO pelo inventado (nos dias que o têm), o marcador de tipo no início de cada texto (`ACÓRDÃO` ou `DECISÃO`), os separadores `<br>`,
  CR e LF com o mesmo número de segmentos, e os `seqDocumento` do cruzamento com os metadados (lista fixa de `seqDocumento`: 1, 2, 2 e 3 textos em
  2022-s2, 2023-s1, 2023-s2 e 2024-s2, mais os 2 de `textos.zip`). O texto de cada membro é português jurídico genérico escrito para o teste, sem nome
  de pessoa, sem número de processo e sem trecho de decisão. A recaptura oficial e a regeneração dos recortes (com o texto oficial, só fora
  do repositório público) ficam com os mantenedores, via `scripts/recortar_stj_integras.py` (só biblioteca padrão; procedimento no item 3.5),
  depois da leitura do Termo de Uso. Os testes de leitura valem para esses textos inventados; os do gerador valem para a estrutura
  publicada e são PULADOS, com a razão, só se o ZIP do repositório tiver o sha256 do original registrado no manifesto ou quando a zlib
  local produz outra saída DEFLATE (o teste de hash pula; a comparação de estrutura continua); qualquer outro ZIP faz as comparações rodarem e falharem.

**Formato observado nos pacotes oficiais** (base das assinaturas da decisão): (a) os pacotes de 2022 e 2023 têm as 12 chaves
da época `2022_2023`, e o ZIP de 23/12/2022 usa a disposição em subpasta; o de 2024 é a época `atual` (chave
`dataDistribuição`); (b) `dataPublicacao` em milissegundos NÃO é sempre meia-noite em -03:00: em 23/12/2022 e 04/01/2023 é
02:00Z (meia-noite em -02:00); a regra aceita -03:00 e -02:00 e exige que a data seja o dia do ZIP, a pasta ou o nome do
JSON interno (sem dia, só -03:00; sem explicação confirmada para o -02:00); (c) `recurso` nulo e `teor` nulo ocorrem (a
assinatura já os admitia); `dataRecebimento` e `dataDistribuicao` vieram sempre inteiros; (d) em 11/07/2023 há `seqDocumento`
repetido, todo idêntico (colapsa). Pelos NOMES da listagem do portal, `AAAAMMDD.zip` vai de 03/05/2022 a 02/02/2024 e
`textosAAAAMMDD.zip` cobre 04/01/2021 a 31/01/2022 e 03/02/2024 em diante, sem sobreposição; há ainda cargas mensais,
`dicionariointegrasdecisoes.csv` e recursos de nome `___`. As fronteiras são só de NOME: o formato dentro de cada arquivo foi
visto apenas nos quatro dias das fixtures.
