# XXXX - STJ: listagem dos conjuntos pelo HTML do portal de dados abertos

Status: proposta.

Data: 11/12/2026.

Numeração a cargo do mantenedor. Executa os itens 1 a 4 desta decisão (Task 0.1 do plano da 1.5.0, parte da listagem); o item 3 da 0106 fica parcial
(a marcação dos recibos em `/api/` vai na parte 2).
Não cria portão novo: consome o `StjPortao` (`connectors/stj_portao.py`); a consolidação dos portões fica para depois da
1.4.0. O item 5 (recibos antigos em `/api/`) é a Parte 2, num PR seguinte (abaixo).

## Problema

Desde a correção imediata da 0106, `sync` e `health` do STJ ficaram indisponíveis: a lista de recursos de um conjunto vinha
da API CKAN (`/api/`, vetada pelo robots do portal). Faltava a listagem por um caminho permitido.

## Decisão

1. **Listagem pelo HTML.** `connectors/stj_portal.py` lê a página `/dataset/<nome>` e devolve os recursos
   (`RecursoPortal`: nome, URL de download, UUID, formato; tamanho e data declarada ficam vazios porque a página não os
   declara). Cada recurso retornado tem de trazer exatamente um link de download no portal, em `/dataset/`, sem consulta e sem
   `/api/`; links de API da página são ignorados. **Item com zero links de download** (recurso do próprio portal sem arquivo, como
   o "Recurso sem nome" da página real) não é recurso: é pulado e registrado (`data-id` e motivo `item_sem_download`) em
   `ListaDeRecursos.pulados` e, no conector, em `StjConnector.last_skipped` (aviso por conjunto, canal próprio `StjConnector.last_warnings`, que NÃO é falha: no `sync` o resultado ganha `avisos` (`itens_sem_download=N`) e o status e a semente ficam como estavam; nas sondas positiva e do documento do
   `health`, `pulados=N` no detalhe; também para os precedentes); o contrato de `sync` e `health` não muda. Item com dois ou mais downloads continua recusando a página inteira, e a
   página só com itens pulados não é lista válida. Página sem itens, item com mais de um download, download malformado (link com texto "Baixar"/"Download" ou href com `download`/`baixar` que não tem a forma `/resource/<uuid>/download/<nome>`), `resource-list` aninhada, download fora do portal,
   recurso repetido, resposta que não é HTML ou HTML ilegível é `Unavailable("stj_listagem_inesperada")` com o motivo na
   evidência: nunca lista vazia. A lista é o contêiner `ul.resource-list`; todo filho direto dele tem de ser `li.resource-item`,
   e um filho desconhecido (outra tag ou classe) é listagem inesperada (nunca parcial). O estado do portão (robots, ritmo, teto,
   recibos) fica no home do serviço (`<home>/stj_integras`); conector criado sem home usa a pasta do próprio índice, nunca `FV_HOME`.
2. **Tudo pelo `StjPortao`.** `StjConnector` passa a pedir ao portal (listagem, JSON mensais, CSV de precedentes, `fetch` e
   `health`) só pelo `StjPortao`: a listagem por `listar_recursos` (que recusa `/api/` antes da rede) e os demais pedidos por
   `StjConnector._obter` (mesma recusa). O portão lê o robots e o guarda antes do conteúdo (robots lido e
   guardado antes do conteúdo, intervalo de 10 s ou o `Crawl-Delay`, teto diário, sem redirecionamento). O mesmo estado
   persistido vale para a captura de íntegras (`captura.py`). `package_show` sai (o cache de 24 h dele já estava
   inativo na main); `listar_recursos` entra em `ENTRADAS_DE_REDE`.
3. **Bloqueio do portão interrompe o `sync`.** Além do desafio e da fonte fora, bloqueio persistente do host pelo portão
   (robots recusado ou inconclusivo, bloqueio transitório) e teto diário esgotado param a sincronização, como a parada após
   desafio já fazia (FIX17/F-23).
4. **Sonda negativa do `health`.** Roda por último, no mesmo escopo do portão do `health`: a recusa da fonte (404 de um conjunto
   inexistente) bloqueia esse escopo. Só vale como "ok" se a página inexistente foi de fato pedida (nova consulta pelo
   portão, nunca resposta guardada pela guarda) e deu 404/410; recusa local (robots, teto, `/api/`) é `nao_consultada`.

## Consequências

- Fixtures: a página inventada (`sintetica`) e um recorte da página oficial do conjunto `espelhos-de-acordaos-primeira-turma`
  (`captura_real` com `recorte_de_captura_oficial`, 5 dos 58 itens, com o item sem download). A recaptura dos outros conjuntos
  `espelhos-de-acordaos-*` fica com os mantenedores. Se o portal divergir, a listagem falha fechada. Os testes não supõem links
  `/api/` nem a forma do menu; a recusa de `/api/` é testada à parte.
- Os metadados que o CKAN trazia (`last_modified`, `size`, `hash`) deixam de existir na listagem: o checkpoint compara só o
  que o HTML declara (URL, hash e bytes guardados), então os espelhos antigos NÃO são recoletados na transição; só as duas
  revalidações da decisão 0039 (2 meses recentes, 30 dias) vão à rede. O `sincronizar` comum liga o conector aos
  checkpoints do home (como a semente). **Custo único:** home de CLI anterior (índice e bytes, sem checkpoints) NÃO tem
  checkpoint reconstruído do índice (um JSON indexado parcialmente, com `max_itens`, seria dado por integral): o primeiro
  `sync` depois da atualização revalida cada mês uma vez, pelo portão (10 s, teto diário), e daí em diante vale o
  checkpoint persistido. Mesmo recurso e mesmo conteúdo com outra URL permitida: o checkpoint passa a guardar a URL nova.
- Cada operação (`sync`, listagem, pedido) abre o próprio escopo do portão: o teto de sessão e os bloqueios em memória não
  passam à rodada seguinte; ritmo, teto diário e bloqueios persistentes continuam. A rodada termina na primeira condição
  terminal (bloqueio residual, falha local, teto, exceção inesperada) e os checkpoints seguintes ficam intactos. Limite de
  30 MiB; 40 MiB só no `sync`.
- `fetch` recusa a URL em `/api/` do índice ANTES do cache e do disco (obtenção = SHA + URL + instante).
- `health`: um só escopo (o bloqueio de uma sonda vale para as seguintes); qualquer exceção encerra sem novo pedido; as sondas não
  aproveitam o desfecho guardado pela guarda de execução; sonda não consultada nesta rodada é `nao_consultada`, nunca `ok`; erro de leitura do índice local encerra sem download.
- Os precedentes casam `temas.csv`/`processos.csv` sem caixa; nome duplicado ambíguo ou um dos dois ausente falha fechado,
  antes do primeiro download.
- **Recibos antigos em `/api/` continuam servidos como hoje (nada piora):** esta parte não toca em migração, snapshot,
  repositório nem nas respostas de decisão.

## Parte 2 (PR seguinte): recibos em `/api/`

Desenho previsto: migração nova com uma tabela de marcas (marca o recibo, sem apagar nem alterar o recibo imutável, e é
recalculada na instalação de snapshot); uma função única no serviço pela qual passa toda saída pública de decisão (só
recibo permitido sustenta texto e situação); reindexação só das decisões afetadas, em lotes; checkpoint por recibo, não
por SHA.

- Reversível: sim (só código e fixtures; nenhuma migração).
