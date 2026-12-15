# XXXX - STJ: listagem dos conjuntos pelo HTML do portal de dados abertos

Status: proposta.

Data: 11/12/2026.

Numeração a cargo do mantenedor. Executa os itens 1 a 4 desta decisão (Task 0.1 do plano da 1.5.0, parte da listagem) e, na parte 2, o item 3 da 0106
(marcação dos recibos em `/api/`).
Não cria portão novo: consome o `StjPortao` (`connectors/stj_portao.py`); a consolidação dos portões fica para depois da
1.4.0. O item 5 (recibos antigos em `/api/`) é a Parte 2 (abaixo).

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
- **Recibos antigos em `/api/`:** tratados na Parte 2 (abaixo); a parte da listagem não toca em migração, snapshot,
  repositório nem nas respostas de decisão.

## Parte 2: recibos em `/api/` (item 3 da 0106)

Recibo cuja URL é `/api/` do portal do STJ fica marcado e nunca sustenta texto, situação, `capture_id` nem evidência em
saídas de decisão. O recibo imutável não é apagado nem alterado.

1. **Marca.** Migração 022 (`capture_marca`, idempotente): marca o recibo de `dadosabertos.web.stj.jus.br` cujo caminho
   decodificado e normalizado começa em `/api` (URL ou URL final). `marcar_recibos` é a regra única: a migração, a
   instalação de snapshot e a exportação a usam, e `save_capture` aplica a mesma regra ao gravar (`marcar_captura`: toda
   entrada, de gravação, semente ou importação, marca na hora; o banco exportado recalcula a marca sobre os recibos copiados, então abrir
   o diretório exportado como home também não serve recibo vetado).
2. **Regra de publicação.** Predicados únicos: `Verifica._decisao_vetada` e `repo.NAO_VETADO`. Decisão com QUALQUER vínculo a
   recibo marcado (inclusive a mista, com ementa permitida e inteiro teor vetado) é ausente em toda saída pública até a recoleta
   permitida que substitui o último vínculo vetado. Quando, tiradas as vetadas, não sobra correspondência permitida: a busca local por número ou CNJ dá `nao_confirmado_no_acervo` com o veto no
   aviso (no CNJ continua valendo a negativa categórica da fonte); `verificar_citacao` dá identidade `unknown` com `reason_code`
   `OBTENCAO_EM_CAMINHO_VETADO`; `obter_decisao` responde `parte_indisponivel` com esse motivo e não devolve campo da decisão (nem em
   `candidatos`). Decisão sem vínculo vetado segue o comportamento anterior. A autenticação central de evidência
   (`_authenticate_capture`) trata recibo marcado como `EVIDENCIA_AUSENTE`, cobrindo `obter_evidencia` e `obter_dispositivo` por ID;
   `obter_registro` não republica evidência marcada.
3. **Filtro na leitura (nada é apagado ao abrir).** O índice do conector STJ é lido por `_ler_indice`: índice e banco do home
   abertos só para leitura, com o mesmo `NOT EXISTS` antes de contar, paginar e resolver (`search`, `resolve`, total, health e
   semente). Obtenção (bytes + instante) vetada = recibo marcado e nenhum recibo permitido dos mesmos bytes e instante cujo `url` ou `final_url` seja igual a `_resource_url` da linha; também é vetada a linha cuja PRÓPRIA `_resource_url` é `/api/`, com ou sem recibo correspondente. Erro ao
   consultar a proveniência é `unavailable`; home anterior à migração avalia a URL do recibo na leitura. A migração reindexa só
   as decisões afetadas, em lotes de 500 parâmetros, sem tocar em entrada de outro conector indexada só por metadados; o rebuild
   TOTAL segue a semântica anterior. A busca local casa a parte permitida antes de paginar.
4. **Candidato obtido antes da marca e checkpoint.** `fetch` revalida o candidato antes do cache: obtenção marcada só se lê com
   recibo permitido compatível da URL do recurso, senão `Unavailable`. O checkpoint do mês só vale se o índice ainda o mostra;
   mês escondido pelo filtro é baixado e reindexado, e a semente refaz o vínculo da decisão que aponta para recibo marcado. A gravação de recibo
   marca na mesma transação e o erro propaga. A regra de `_ler_indice` é a mesma `_em_api` da migração (função SQL), pré e pós-022, e a
   linha só é liberada por recibo permitido cuja URL (inicial ou final) é a da linha do índice; erro de proveniência na leitura,
   no checkpoint ou na semente é `unavailable`, nunca aceita às cegas.

Limites (partes seguintes): (i) trecho de legislação sustentado só por recibo `/api/`, por `buscar_legislacao` e demais caminhos de
obra (`search_redactions`, `captures_for_work`, cache do resolvedor, `indexar_obra`), fica para a parte 3; (ii) `trava.registrar`
segue como na versão anterior. (iii) arquivos auxiliares de WAL abertos em `mode=ro` e `trava.registrar` seguem como na versão anterior; (iv) home anterior à
migração 022 aberto em somente leitura: a marca é calculada em memória e o índice FTS de decisões não é reindexado, e por isso a busca textual exclui, nesse modo, as decisões com qualquer vínculo vetado (o FTS antigo indexa o texto vetado); (v) descasamento
entre texto e recibo de dois recibos permitidos no caminho sem marca é da versão anterior; (vi) o código antigo só usava `/api/` na
listagem (`package_show`): os recursos vinham de `/dataset/`. O registro de execução antigo permanece no banco (só a saída omite a evidência marcada); o
recibo marcado continua no acervo e nos snapshots (a marca é recalculada no destino); sem recoleta permitida, a decisão fica
`unknown` enquanto a recoleta permitida não substituir o último vínculo vetado, inclusive depois de uma semente sem sucesso; a identidade só é regravada quando a captura permitida substitui o ÚLTIMO vínculo vetado e estabelece classe e número, e também a data de julgamento se a identidade gravada já a tem (a data estabelecida por captura permitida não se perde com o veto; sem ela a troca é desfeita e a decisão segue vetada, e a identidade gravada sem data libera sem data, como na main): então vem inteira dela (número, classe, UF, órgão, relator, datas; o que ela não traz fica NULL); a captura que não estabelece todos os campos exigidos para a liberação não substitui o vínculo (a troca é desfeita), a decisão segue vetada com a identidade intacta e contando na multiplicidade. Data só conta se reconhecida (AAAAMMDD, AAAA-MM-DD ou DD/MM/AAAA) e válida no calendário (`temporal.data_iso_valida`): valor em branco ou inválido equivale a sem data, em toda a cadeia (liberação, individualização por data, conferência das vetadas e dos espelhos ocultos) e a data é gravada normalizada na liberação do último vínculo vetado (o caminho comum de gravação não muda e não há migração; datas já gravadas em forma crua passam pelo mesmo critério na leitura, inclusive no filtro de ano da citação, em que data inválida não estabelece o ano); a ausência permanente da data na fonte permitida pode manter o julgado vetado indefinidamente (perda conservadora, sem confirmação indevida). Troca e reescrita são uma unidade atômica. Regra única: decisão com QUALQUER vínculo vetado (inclusive a mista, com ementa permitida e inteiro teor vetado) é AUSENTE em toda saída pública até a recoleta permitida que substitui o último vínculo vetado: a busca, os itens e o MCP não a listam; sem outra correspondência permitida, `obter_decisao` não devolve campo nenhum dela (nem em `candidatos`) e responde `parte_indisponivel` com `OBTENCAO_EM_CAMINHO_VETADO`; `verificar_citacao` dá `unknown` com `OBTENCAO_EM_CAMINHO_VETADO`, também online sem o índice local. Predicados únicos: `Verifica._decisao_vetada` e `repo.NAO_VETADO`. Limite: o snapshot exportado NÃO é filtrado; conserva os registros e o recibo imutável, com a marca recalculada por `marcar_recibos` na exportação e na instalação (`snapshot._sem_recibo_vetado` só tira os IDs vetados do mapa do manifesto), e a regra de ausência vale em toda leitura pública do serviço sobre ele.

Colisão datada (0112 × 0106): a data só dispensa a prova de unicidade se distingue os julgados CONHECIDOS. Antes de uma confirmação datada singular do STJ, se há julgado vetado de mesma classe, número, órgão e UF compatível, com a mesma data ou sem data, a resposta é `unknown` com `UNICIDADE_NAO_DEMONSTRADA` e nada do vetado aparece. O vetado pode estar (a) em `decision`, com qualquer vínculo vetado, ou (b) só no índice local, como espelho oculto por veto sem linha em `decision`; no caso (b) o conector devolve só o indicador de colisão (`colide_oculto`), vale com o julgado permitido já local ou resolvido online, e índice ilegível conta como colisão. O espelho oculto de um documento que tem decisão PERMITIDA e DATADA local sob o mesmo identificador (mesmo identificador documental, identidade e data estabelecidas por captura permitida) não conta (decisão permitida sem data não individualiza: seu espelho oculto continua contando): o serviço passa ao conector os `official_id` das decisões permitidas, colhidos, só das decisões permitidas com data, antes do filtro de data, e a conferência de data das linhas de `decision` já as trata; contam o espelho que existe só no índice e o de decisão ainda vetada. Datas diferentes ou UF incompatível mantêm a confirmação datada; `ocultos > 0` sozinho não basta. A linha do índice cuja própria `_resource_url` é `/api/` é vetada mesmo sem recibo correspondente.

- Reversível: a marca é tabela própria; o código pode ser revertido sem perda (a tabela fica sem uso).
