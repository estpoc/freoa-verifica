# 0135 - STJ: listagem dos conjuntos pelo HTML do portal de dados abertos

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
   `candidatos`). A decisão sem vínculo vetado continua disponível, sujeita às
   regras de unicidade e de individualização por data (itens 6 e 7). A autenticação central de evidência
   (`_authenticate_capture`) trata recibo marcado como `EVIDENCIA_AUSENTE`, cobrindo `obter_evidencia` e `obter_dispositivo` por ID;
   `obter_registro` não republica evidência marcada.
3. **Filtro na leitura (nada é apagado ao abrir).** O índice do conector STJ é lido por `_ler_indice`: índice e banco do home
   abertos só para leitura, com o mesmo `NOT EXISTS` antes de contar, paginar e resolver (`search`, `resolve`, total, health e
   semente). Obtenção (bytes + instante) vetada = recibo marcado e nenhum recibo permitido dos mesmos bytes e instante cujo `url` ou `final_url` seja igual a `_resource_url` da linha; também é vetada a linha cuja PRÓPRIA `_resource_url` é `/api/`, com ou sem recibo correspondente. Erro ao
   consultar a proveniência é `unavailable`; home anterior à migração avalia a URL do recibo na leitura. A migração reindexa só
   as decisões afetadas, em lotes de 500 parâmetros, sem tocar em entrada de outro conector indexada só por metadados; o rebuild
   TOTAL segue a semântica anterior. A busca local casa a parte permitida antes de paginar.
4. **Candidato obtido antes da marca e checkpoint.** `fetch` revalida o candidato antes do cache: obtenção marcada só se lê com
   recibo permitido compatível da URL do recurso, senão `Unavailable`. Para recurso não vazio e com arquivo de índice presente,
   o checkpoint só vale se o índice ainda mostra uma entrada permitida do recurso;
   mês escondido pelo filtro é reindexado, com novo download
   quando não se pode aproveitar o cache permitido, e a semente refaz o vínculo da decisão que aponta para recibo marcado. A gravação de recibo
   marca na mesma transação e o erro propaga. A regra de `_ler_indice` é a mesma `_em_api` da migração (função SQL), pré e pós-022, e a
   linha só é liberada por recibo permitido cuja URL (inicial ou final) é a da linha do índice; erro de proveniência na leitura,
   no checkpoint ou na semente é `unavailable`, nunca aceita às cegas.

5. **Liberação da decisão vetada.** Enquanto resta algum vínculo vetado, a identidade gravada não é reescrita: uma recoleta
   parcial não apaga o julgado do identificador. A captura que substitui o último vínculo vetado só libera a decisão se
   estabelece classe e número e, quando a identidade gravada já tem data de julgamento válida, também a data.
   - Se falta um desses campos, a troca é desfeita: a decisão segue vetada, com a identidade intacta e contada, e o documento
     permitido fica só na tabela de capturas.
   - Se todos estão presentes, a troca do vínculo e a reescrita da identidade são uma unidade atômica. A identidade vem inteira
     da captura (classe, número, UF, órgão, relator, datas); o que ela não traz fica NULL. Assim, nada conhecido só pelo recibo
     vetado individualiza o julgado liberado.
   - Identidade gravada sem data libera sem data, como na main.
6. **Unicidade do julgado (0112).** O espelho de obtenção vetada fica fora do candidato e das evidências, mas conta como
   multiplicidade conhecida; a classe é lida pelo mesmo critério do parser (`siglaClasse` ou `descricaoClasse`).
   - A listagem com espelho oculto não é completa e não emite prova. A prova já gravada só se reaproveita sem julgado vetado do
     identificador no acervo e com o índice local, lido sem rede, listando exatamente o julgado da prova.
   - A prova nova exige listagem completa com um só julgado, cujo identificador documental é fixado antes da resolução e confere
     com o candidato, o resultado do parser e o julgado confirmado. Depois da recoleta, o índice é conferido de novo e não pode
     restar julgado vetado do identificador no acervo.
   - Índice ausente (`FileNotFoundError`) não é multiplicidade conhecida. Índice presente e ilegível impede a prova, sem exceção:
     offline a resposta é `unknown`; online, `unavailable`, porque a fonte é o próprio índice.
   - A listagem que escreve a prova é o índice local. Os pedidos ao portal passam pelo portão, com recusa de `/api/` antes da rede;
     o cache mensal pode reaproveitar um recurso com recibo permitido para a URL. Índices anteriores à 0106 podem ter descoberto os
     recursos por `package_show`: admite-se, porque os documentos vieram de `/dataset/`.
7. **Individualização por data (0112).** Na confirmação singular, a data precisa distinguir o julgado permitido dos vetados
   conhecidos. Quando resta um único julgado permitido e há vetado de mesma classe e número, órgão e UF compatíveis, com a mesma data ou sem data, a
   resposta é `unknown` com `UNICIDADE_NAO_DEMONSTRADA` (motivo `julgado_vetado_nao_distinguivel_pela_data`), sem nada do vetado.
   - O vetado pode estar em `decision` ou só no índice, como espelho oculto. No segundo caso o conector devolve apenas o indicador
     de colisão (`colide_oculto`), e índice ilegível conta como colisão.
   - O espelho oculto não conta se o mesmo documento tem decisão permitida com data válida no acervo.
   - Data válida é a que está em AAAAMMDD, AAAA-MM-DD ou DD/MM/AAAA e existe no calendário (`temporal.data_iso_valida`); qualquer
     outro valor equivale a sem data. O critério vale na leitura das datas já gravadas, inclusive no filtro de ano da citação. Na
     liberação, a data é gravada normalizada; o caminho comum de gravação não muda, e não há migração de datas.
   - Consequência no TCU: acórdão cuja `dataSessao` não existe no calendário (por exemplo 30/02/2020) deixa de estabelecer o ano
     da citação `Acórdão 123/2020 - Plenário`, que passa a `unknown` (na `main` confirmava). A mudança é conservadora; um teste
     fixa o caso e o controle com data válida, que confirma.
8. **Registro histórico.** A migração 023 (`decision_document_historico`) guarda os vínculos entre decisão e recibo que uma recoleta
   parcial substitui. Havendo marca no acervo, `obter_registro` confere o registro autenticado por MAC, sem alterá-lo:
   - Recibo marcado, ou decisão ligada a um dos recibos e ainda com vínculo vetado: as dimensões `verified` passam a `unknown`, com
     `OBTENCAO_EM_CAMINHO_VETADO` e `invalidado_por: "0106"`.
   - Conferência que não conclui: `CONFERENCIA_DO_VETO_INDISPONIVEL` e `conferencia_veto: "indisponivel"`. O veto já
     comprovado prevalece. Em `completo`, falha na leitura do histórico antes dessa comprovação torna a conferência indisponível.
   - Em `completo`, toda evidência da confirmação de decisão precisa ter recibo existente e não vetado. Em `sem_conteudo`, todo
     compromisso precisa casar com um recibo não vetado (`url` ou `final_url`). Se nenhum veto foi comprovado, a conferência de uma
     identidade `verified` reconhecida por `_confirma_decisao` só pode confirmar na forma canônica abaixo; campo ausente,
     ilegível ou de outro tipo torna a conferência indisponível, nunca exceção. O veto comprovado prevalece sobre a recusa
     da forma, examinada antes da varredura dos recibos permitidos:
     - `identity.reason_code`: `DECISAO_CONFIRMADA_NA_CAPTURA` (exatamente um compromisso) ou
       `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO` (um ou mais compromissos).
     - `text`: `not_assessed`, com `SEM_TRECHO` se `request_json.trecho_sha256` é nulo ou igual ao HMAC do trecho vazio;
       com `CONFRONTO_DE_DECISAO_NAO_REALIZADO` se é outro texto. Chave ausente, tipo diferente, requisição ilegível ou HMAC
       indisponível não permitem confirmação.
     - `temporal`: `not_assessed` / `NAO_APLICAVEL_A_DECISAO`; `support`: `not_assessed` / `SUPPORT_NOT_ASSESSED`.
     - Cada dimensão é objeto com exatamente `status` e `reason_code`. As chaves do resultado estão contidas em
       `registro`, `identity`, `text`, `temporal`, `support`, `algo_versions`; `registro` é `sem_conteudo`.
     A constante vizinha de `_CONFIRMACOES_DE_DECISAO` espelha `_decisao_para_verificacao`, com teste de ligação ao produtor.
     `completo`, acervo sem marca e identidade que não é confirmação de decisão conservam suas regras.
     Nessa confirmação em `sem_conteudo`, requisição JSON ilegível ou não objeto e dimensão não objeto não
     encerram a leitura como `ESTRUTURA_INVALIDA`: a autenticação usa a linha original, seguida da busca do veto
     e da recusa canônica. A validação das demais colunas permanece obrigatória; MAC incorreto continua recusado
     antes da conferência. Dimensão não objeto é exposta sem status nem motivo; requisição ilegível, como objeto
     vazio, sem presumir ausência de trecho. O resultado original é conservado para a conferência da forma.
     Esse adiamento exige tipo SQLite textual nas duas colunas JSON originais: BLOB, mesmo contendo JSON
     decodificável, permanece `ESTRUTURA_INVALIDA`, antes da montagem do MAC e sem normalização de tipo.
   - A recoleta permitida que substitui o último vínculo vetado libera a decisão para uma nova verificação. O registro apoiado
     diretamente em recibo marcado segue invalidado. Se o recibo do registro era permitido e o veto vinha de outro vínculo, a
     confirmação histórica pode voltar após a recoleta completa.
9. **Gravação.** A confirmação de decisão exige, na finalização, lista de evidências não vazia e a tripla completa (`capture_id`,
   `sha256`, `url`) em todas; sem isso, `SEM_EVIDENCIA_CAPTURADA`. Dois julgados do mesmo recurso mensal podem compartilhar a tripla.
   `save_capture` recusa (`IdentityConflict`) a reutilização com `final_url` divergente, a URL da evidência vem do recibo persistido
   e a chave HMAC é lida uma vez por gravação.

### Limites

Falha de acesso ao banco na leitura da marca, em registro válido, propaga, como nas demais leituras de `obter_registro`.

- **Parte 3.** O trecho de legislação sustentado só por recibo `/api/` (`buscar_legislacao`, `search_redactions`,
  `captures_for_work`, cache do resolvedor e `indexar_obra`) não é tratado aqui.
- **Snapshot.** O exportado não é filtrado: conserva os registros e o recibo, com a marca recalculada, e a regra de ausência vale na
  leitura. `snapshot._sem_recibo_vetado` só tira os IDs vetados do mapa do manifesto.
- **Home anterior à 022 em somente leitura.** A marca é calculada em memória e o FTS de decisões não é reindexado; a busca textual
  exclui, nesse modo, as decisões com qualquer vínculo vetado.
- **Histórico anterior à 023.** Vínculo já substituído antes da migração não se recupera, e o registro correspondente pode seguir como
  estava. Recibo compartilhado por decisões diferentes não se individualiza.
- **Formato legado de `sem_conteudo`.** O registro não guarda a dimensão de cada compromisso. Um registro forjado pode ter
  `request_json`, `result_json` e compromissos idênticos aos de um legítimo e continuar `verified`. Os testes demonstram essa
  identidade nas cinco posições de evidência examinadas. Recusar indistintamente esses registros também atingiria confirmações
  legítimas do STF e do DataJud. A conferência exige a forma canônica do item 8, mas não valida o valor de `algo_versions`
  nem os valores dos hashes da requisição (variam legitimamente por versão e consulta e não carregam estado). A comparação
  do compromisso do trecho com o HMAC vazio serve apenas para escolher o motivo de texto; não valida o conteúdo consultado.
- **Cobertura.** Em `sem_conteudo`, havendo marca no acervo, confirmação de decisão em formato misto ou com compromisso não
  demonstrado fica `unknown`. Se a fonte permitida nunca
  trouxer a data de um julgado, ele pode ficar vetado por tempo indeterminado: perda de cobertura, sem confirmação indevida.
- **Comportamento da main, fora desta decisão.** O `upsert` comum conserva uma data antiga contra captura que a corrige e não
  preenche depois os campos que ficaram NULL na liberação. Com dois julgados no acervo e só um no índice, a unicidade pode ser
  afirmada indevidamente se o outro tiver UF diferente da citada, número com tabulação ou classe por extenso que o normalizador
  não equipara à sigla. `trava.registrar`, os
  arquivos auxiliares de WAL em `mode=ro` e o descasamento entre texto e recibo de dois recibos permitidos também não mudam.

- Reversível: a marca é tabela própria; o código pode ser revertido sem perda (a tabela fica sem uso).
