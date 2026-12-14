# Histórico de versões

## Não lançado

- **Unicidade do julgado, classe completa da citação e tipos do recibo (decisão 0112; relato privado de Estevão).** Sem chave individualizante (data citada; súmula ou tema; acórdão do TCU com colegiado), um único registro local de CVM, TCU ou STJ deixa de bastar para `DECISAO_CONFIRMADA_NA_CAPTURA`: exige prova positiva de unicidade (listagem completa da fonte com um julgado, gravada por acréscimo com data, fonte, total e escopo); sem ela, a fonte é consultada pela chave e, offline ou sem individualização, a resposta é `unknown`/`UNICIDADE_NAO_DEMONSTRADA` com `julgados_locais`. A confirmação múltipla anexa todas as evidências. O leitor preserva a cadeia de recursos internos ("EDcl no REsp N" deixava de ser lido como "REsp N" e saía `verified` contra o acórdão principal), uniformiza no/nos/na/nas e só lê `AR` com o tribunal declarado. O `resolve` do TCU por número e ano deixa de escolher a primeira correspondência. `save_capture` e o snapshot recusam recibo com campo fora do tipo (`fetched_at` em bytes mudava a captura canônica).
- **Testes: servidor local de `tests/test_fix10_amostra_desafio.py::_servidor` lê o pedido inteiro e faz half-close (tflk1).** Eliminava a intermitência de `test_resposta_que_nao_e_envelope_legivel_ou_traz_o_cabecalho_e_um_envio_e_bloqueio` em `windows-latest`/3.13: o servidor lia o pedido com um único `recv`, deixava sem ler o corpo do POST (`http.client` o envia à parte) e fechava o socket; o Windows então emite RST e o cliente perdia a resposta já enviada (`transporte_TransportError`). Só harness de teste; nenhuma mudança em `freoa_verifica/` nem asserção alterada.
- **Diagnóstico Planalto x Câmara por dispositivo, só leitura (#125; `scripts/diagnostico_camara.py`).** Instrumento de medição sem efeito sobre estado: lê pares de fixtures de `tests/fixtures` (Planalto `planalto_lei_*` x Câmara `camara_textos_atualizado_*`; `--fixtures` recusa outro diretório), não usa a rede (falha fechada por gancho de auditoria, código 3), não grava bytecode nem nada no repositório (`--saida` cria um arquivo novo, nunca sobrescreve, num diretório cujo caminho real fica fora do checkout; as fixtures não são lidas por link simbólico nem por diretório intermediário simbólico, e a leitura de arquivos também é recusada quando a raiz das fixtures é simbólica) e não decide nada. Por diploma, informa o denominador (dispositivos do Planalto que o regime atual entregaria como confirmáveis, pela regra de `verify.verificar`: sem impedimento em `_reading_blockers`, não ambíguo e com texto vigente; revogado ou sem redação vigente fica fora), concordantes, divergentes com par (texto, ou Planalto com texto e Câmara com revogação expressa), sem par e não comparáveis, e dois percentuais sempre como `numerador/denominador (x%)`: veto (divergentes com par) e concordância obrigatória (todos os que não concordam). A comparação é por igualdade, com a normalização do `textcmp` (`camara_il1` seguido de `normalizado`), sem contenção, e do trecho que o instrumento identifica como texto próprio da folha. O alinhamento (escolha deste instrumento, não normalização de texto) casa `<art>` com `<art>.caput`, retira da Câmara só o prefixo `<rótulo> ` que o próprio leitor registrou, depois de conferi-lo com o caminho, e corta o que começa no rótulo do primeiro descendente; rótulo incompatível ou ausente, texto próprio não isolável, texto que termina num cabeçalho do documento (o leitor da Câmara não separa `<h5>`/`<h6>`; nunca se retira a rubrica por heurística), texto da Câmara com nota editorial reconhecível ou mais parênteses de abertura que de fechamento (`nota_editorial_no_texto`), folha seguida de parágrafo centralizado que o leitor da Câmara descarta e que a heurística não classifica como cabeçalho estrutural nem como rubrica (`paragrafo_centralizado_descartado`; detecção pelo HTML, limite do instrumento e não garantia) e Câmara sem redação vigente que não seja revogação expressa contam como não comparáveis (falta o texto próprio ou o julgamento), nunca como divergentes. Impedimento do lado da Câmara (`ALVO_NOTA_INCERTO`, `IMPEDIMENTO_DESCENDENTE` e afins) não tira o par da comparação: com os dois textos próprios diferentes pelo comparador o par é divergente, com o impedimento registrado ao lado (informativo); com textos iguais fica não comparável. Diferenças de pontuação que persistem após a normalização contam no veto. A saída informa quantos rótulos foram retirados. Capturas das duas fontes a mais de 7 dias uma da outra saem `nao_medido`, com o motivo, e os números brutos aparecem sob o rótulo "FORA DO CRITÉRIO". Os padrões das divergências descrevem o texto, não atribuem causa. Hoje só a Lei 6.404 tem par entre as fixtures. Não muda `PARSER_VERSION` nem `DERIVED_VERSION`.
- **Planalto: ressalva entre parênteses logo depois de dispositivo sem pontuação final ganha marca restritiva (#103; decisão XXXX).** Só no leitor do Planalto, `(exceto os de pequeno porte).` (ou `(exceto MEI)`, em caixa alta etc.), parágrafo que começa por parêntese (com ou sem texto, pontuação, letra ou dígito depois do fechamento) imediatamente após dispositivo cujo texto não termina em pontuação, passa a acrescentar `UNCERTAIN_CONTINUATION` ao dispositivo. É marca adicional pura: redação, caminhos, anotações e blocos editoriais ficam idênticos aos de antes. O texto servido passa a `unknown` em `verificar_citacao` e `texto: null` em `obter_dispositivo`, no dispositivo, ancestrais e descendentes. Notas editoriais (termo editorial + referência identificável ao ato responsável) e outros leitores ficam como antes. Só restringe. `PARSER_VERSION` 1.2.13, `DERIVED_VERSION` 13.
- **Planalto: cinco fórmulas de anúncio de transcrição passam a marcar `TEXTO_DE_ATO_ALTERADO` (#101; parser 1.2.12, `DERIVED_VERSION` 12).** `fica assim redigido:`, `passa a ter as seguintes modificações:`, `tem nova redação, nos seguintes termos:`, `passa a vigorar assim redigido:` e `passa a vigorar na seguinte forma:` (com plural, gênero, `nova redação nos seguintes termos:` sem vírgula e um complemento curto antes dos dois-pontos) anunciam o texto de outro ato como as demais fórmulas, e só quando seguidas de dois-pontos. Só acrescenta marca restritiva, por construção: as marcas são a união das emitidas com o padrão original e com o ampliado, e um teste de propriedade confere isso em todas as sequências de até 4 parágrafos de um alfabeto pequeno. O parser preserva a redação e os caminhos; quando a nova marca bloqueia a leitura, a fachada pode responder `unknown` com `texto: null`. Limite conhecido: um texto próprio do ato que use uma dessas fórmulas seguida de incisos (`Art. 1º O compromisso fica assim redigido:`) também fica marcado, e com ele os dispositivos seguintes até o fim do documento, como já ocorre com as fórmulas antigas. Regra larga para anúncios aninhados: enquanto houver um anúncio externo ativo (da fórmula até ele se encerrar), qualquer nova ocorrência de fórmula de anúncio (antiga ou nova, com ou sem dois-pontos, dentro ou fora de aspas de qualquer tipo, em `<p>` ou no texto solto de `<blockquote>`, em qualquer nível de recuo) torna a suspeita pegajosa na leitura ampliada: ela nunca mais é limpa no documento e todo dispositivo fora de citação dali em diante recebe `TEXTO_DE_ATO_ALTERADO`, inclusive os de vigência e revogação (marcação em excesso aceita; a fachada não os confirma). O texto solto de recuo é lido por UMA travessia em ordem documental que percorre cada `.text` e cada `.tail` uma só vez (sem `itertext()` de subárvore): o texto em linha contíguo (`b`, `i`, `u`, `font`, `span`, `a`, `sup`, `sub`, `strong`, `em` e afins) forma um só trecho, `<br>` conta como espaço, a cauda de comentário entra no trecho do pai, e `p`, `div`, `blockquote`, `li`, `table` e as demais tags quebram o trecho; os `<p>` seguem sendo os blocos do parser. Cada trecho guarda o recuo mais interno e a profundidade, é lido na sua posição, antes dos `<p>` seguintes, pela mesma entrada da leitura ampliada, e pode abrir ou reforçar o anúncio; a evidência de fim de transcrição é registrada por `<blockquote>`, em qualquer nível, e só um `<p>` que seja início de dispositivo a fornece, pela regra tipográfica do Planalto: depois de `Art. N`, `§ N` ou `Parágrafo único.` o texto normativo começa por letra MAIÚSCULA (`Art. 5º Para obter...`, `§ 1º Esta Lei...`), e remissão em minúscula (`Art. 5º e seguintes`, `§ 1º do art. 2º`, `Art. 2º da Lei`) ou número solto não conta; inciso (`III -`/`III –`), alínea no formato `a)` e item numerado exigem o separador próprio seguido de texto com pelo menos uma letra (`III - ;` e `a)` vazio não contam, ficando como excesso de marca). Limites: caput que comece por número, sigla ou aspas não é reconhecido (pode marcar em excesso), e remissão enumerada como `1. art. 5º da Lei nº 8` pode ser tomada como dispositivo (pode faltar marca). Exceção da elisão: logo depois do rótulo, sequência de pontos (`......`), reticências ou nota entre parênteses (`(VETADO)`) vale como dispositivo omitido, e pode haver texto depois dessa elisão. Texto solto e rubrica, mesmo centralizada em `<p>`, também não encerram, e os parágrafos são lidos pela leitura ampliada com a mesma extração (`<br>` como espaço, comentário ignorado), sem mudar o texto materializado. Esse texto não vira marca própria e não altera texto nem caminhos. Limites: é heurística; a garantia vale só para os casos testados (combinações de fórmula antiga e nova, com e sem `<p>` externo, dois anúncios no mesmo parágrafo, terceiro anúncio depois do recuo, anúncio no texto solto com e sem anúncio anterior, fórmula dividida por tag em linha, `<br>` ou comentário, `div` com texto inicial, recuo aninhado ou inteiro sem `<p>`, rubrica solta curta ou longa e remissão curta solta, dois-pontos em outro parágrafo e aspas simples externas); só a leitura ampliada recebe o texto solto, e a leitura com o padrão original fica como era. Nas 39 fixtures HTML do repositório (inclusive as seis capturas reais do Planalto) a comparação não identificou novos pares (código, caminho) de `TEXTO_DE_ATO_ALTERADO` frente à fa96f4a. `DERIVED_VERSION` 12: acervos montados com o derivado 11 ficam desatualizados e precisam ser reconstruídos (`fv acervo reconstruir`) ou receber snapshot novo. Regressões com HTML sintético inline.
- **Planalto: cabeçalho `ANEXO` depois de artigo do ato marca os dispositivos seguintes (#102; parser 1.2.11, `DERIVED_VERSION` 11).** `ANEXO`, `ANEXO ÚNICO` e `ANEXO I`, `II`… (parágrafo inteiro; com complemento curto, como `ANEXO I – TABELA` ou `ANEXO AO DECRETO Nº 999`. Nos títulos com complemento, o detector normaliza a abreviação de número e rejeita letras minúsculas latinas (a-z, à-ö, ø-ÿ)) passam a ter o efeito do cabeçalho `REGULAMENTO`: os artigos seguintes recebem `REGULAMENTO_ANEXO`. `Artigo único`/`Art. único` passa a contar como artigo para os três gatilhos de `REGULAMENTO_ANEXO` (cabeçalho de anexo, `REGULAMENTO` e fecho do ato). Só acrescenta marca restritiva; o parser preserva a redação e os caminhos; quando a nova marca bloqueia a leitura, a fachada pode responder `unknown` com `texto: null`; frases do corpo (`o Anexo I desta Lei`) não contam. Limites: nos cabeçalhos `ANEXO` e `ANEXO ÚNICO` os caminhos continuam os do corpo do ato, só marcados (`ANEXO I`, `II`… já produziam `anexo-i/…`); cabeçalho em célula de tabela não conta; `ANEXO (Revogado pela Lei nº 9)` marca (perda de cobertura aceita); havendo `DUPLICATE_CURRENT`, o motivo principal na fachada pode passar a ser `REGULAMENTO_ANEXO`; o caminho canônico do `Artigo único` (hoje não vira dispositivo) fica fora do escopo, para discussão separada. Acervos montados com o derivado 10 ficam desatualizados e precisam de `fv acervo reconstruir` ou de snapshot novo.
- **STJ: API do portal de dados abertos vetada pelo robots (defeito 65; decisão 0106).** O `robots.txt` de `dadosabertos.web.stj.jus.br` veta `/api/`; o conector deixa de chamar `package_show` (recusa antes da rede, sem cache, `robots_vetado_api`) e o prefixo `/api/` sai dos caminhos admitidos. `sync` e `health` do STJ ficam indisponíveis até a listagem pelo HTML do portal (Task 0.1 do plano da 1.5.0); a busca no índice local continua. Bloqueador da 1.4.0 final.
- **STJ: recibos de `/api/` do portal ficam marcados e nunca sustentam saída pública de decisão (Task 0.1, parte 2; decisão XXXX, item 3 da 0106).** Migração 022 (`capture_marca`, idempotente; decisões afetadas reindexadas em lotes) marca o recibo de `/api/` de `dadosabertos.web.stj.jus.br` sem apagar nem alterar o recibo imutável; `save_capture` marca na mesma transação. Decisão sem vínculo vetado segue o comportamento anterior (regra de ausência abaixo). O índice do conector é lido só para leitura com filtro antes de contar e paginar (nada é apagado ao abrir); `fetch` revalida candidato anterior à marca; para recurso não vazio e com arquivo de índice presente, o checkpoint só vale se o índice ainda mostra uma entrada do recurso. A marca é recalculada na exportação e na instalação de snapshot. Limites: os caminhos de obra (`buscar_legislacao`, `search_redactions`, `captures_for_work`, cache do resolvedor e `indexar_obra`) ficam para a parte 3; `trava.registrar` e os arquivos auxiliares de WAL abertos em `mode=ro` seguem como na versão anterior; home anterior à 022 em somente leitura calcula a marca em memória e não reindexa o FTS de decisões, então a busca textual exclui nesse modo as decisões com qualquer vínculo vetado; a recoleta permitida sobre decisão com vínculo vetado tem duas fases: enquanto QUALQUER vínculo vetado resta, a identidade gravada não é reescrita (a decisão segue ausente e a identidade guardada continua contando na multiplicidade, de modo que uma recoleta parcial não a apaga do identificador). A decisão só é liberada por captura permitida que ESTABELECE classe e número (não vazios, pelo critério da classe do parser e pela leitura do número do conector); a captura que substituiria o último vínculo vetado sem estabelecer os dois não o substitui: a troca é desfeita, a decisão segue vetada com a identidade intacta e contando na multiplicidade, e o documento permitido fica só na tabela de capturas, sem vínculo com a decisão. Quando estabelece, a troca do vínculo e a reescrita da identidade são uma unidade atômica (SAVEPOINT desfeito antes do tratamento genérico de falha, de modo que falha na reescrita deixa a decisão vetada com o vínculo e a identidade antigos) e a identidade vem inteira da captura (classe, número, UF, data, órgão, relator e publicação; o que ela não traz fica NULL, sem conservar nada do recibo vetado de `/api/`), de modo que nada conhecido só pelo recibo vetado individualiza o julgado liberado nem sustenta confirmação datada, e classe ou número antigos nunca se combinam com os da captura. Correção posterior da fonte não regrava o campo (o `upsert` comum não atualiza), e a confirmação datada fica `unknown`, nunca com o valor antigo de `/api/`. Regra única: decisão com QUALQUER vínculo vetado (inclusive a mista, com ementa permitida e inteiro teor vetado) é AUSENTE em toda saída pública até a recoleta permitida que substitui o último vínculo vetado: a busca, os itens e o MCP não a listam; sem outra correspondência permitida, `obter_decisao` não devolve campo nenhum dela (nem em `candidatos`) e responde `parte_indisponivel` com `OBTENCAO_EM_CAMINHO_VETADO`; `verificar_citacao` dá `unknown` com `OBTENCAO_EM_CAMINHO_VETADO`, também online sem o índice local. Predicados únicos: `Verifica._decisao_vetada` e `repo.NAO_VETADO`. Limite: o snapshot exportado NÃO é filtrado; conserva os registros e o recibo imutável, com a marca recalculada por `marcar_recibos` na exportação e na instalação (`snapshot._sem_recibo_vetado` só tira os IDs vetados do mapa do manifesto), e a regra de ausência vale em toda leitura pública do serviço sobre ele; o descasamento entre texto e recibo de dois recibos permitidos no caminho sem marca é da versão anterior. Migração 023 (`decision_document_historico`, com semeadura a partir dos vínculos atuais, gatilhos após inserção e após alteração de `capture_id`/`decision_id` com `ON CONFLICT DO NOTHING`, e índices por recibo nas duas tabelas de vínculo) guarda os vínculos decisão↔recibo que uma recoleta parcial substitui: o registro anterior à marca segue sem `verified` enquanto a decisão tiver outro vínculo vetado (`invalidado_por: "0106"`; sem a conferência concluir, `conferencia_veto: "indisponivel"`). Limites: o histórico só existe a partir da 023 (vínculo já substituído antes dela não se recupera, e o registro correspondente pode seguir como estava); recibo compartilhado por decisões diferentes não se individualiza; em `sem_conteudo` o registro guarda só a lista achatada dos compromissos, sem a dimensão de cada um, então a conferência não confirma por dimensão. A conferência só roda quando há marca no acervo (sem marca, compromisso divergente segue `verified`) e vale para registros que ainda passam na autenticação por MAC (a rotação de chave dá `MAC_NAO_CONFERE` antes). Com alguma dimensão `verified`, TODO compromisso precisa casar com um recibo conferido como não vetado (candidatos vetados primeiro, depois varredura das demais capturas, com `url` e `final_url`, cada linha decodificada isoladamente: captura ilegível e não candidata é pulada), e dimensão `verified` sem compromisso nenhum é indisponível; se algum compromisso casar com recibo vetado, prevalece `OBTENCAO_EM_CAMINHO_VETADO`, e as hipóteses de indisponibilidade a seguir valem quando a conferência não comprovou o veto: compromisso sem correspondência (URL final divergente da evidência, já que a gravação anterior reutilizava o recibo pela tripla `sha256`, `url` e `fetched_at`; chave diferente, como após troca durante a gravação) sai `unknown` com `CONFERENCIA_DO_VETO_INDISPONIVEL` e `conferencia_veto: "indisponivel"`. Sem dimensão `verified` nada é rebaixado, e podem aparecer `invalidado_por: "0106"` e `conferencia_veto: "indisponivel"`. A confirmação de decisão (`DECISAO_CONFIRMADA_NA_CAPTURA` e `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`, produzidas por STF, DataJud, TCU, CVM e STJ pelo mesmo caminho) deixa texto, vigência e suporte `not_assessed`; registro com essa identidade `verified` e outra dimensão também `verified` é formato que o fluxo ordinário não produz, a atribuição dos compromissos se perdeu e a conferência fica indisponível, mesmo com todos os compromissos casando com recibos não vetados. Custo: registro legado nesse formato misto, ou com compromisso que não se prova, fica `unknown`. A recoleta permitida que substitui o último vínculo vetado libera a decisão para uma NOVA verificação (`verificar_citacao` gera registro novo); o registro histórico apoiado diretamente em recibo marcado segue invalidado, e quando o recibo do registro é permitido e o veto veio só de outro vínculo da decisão, a confirmação histórica pode voltar depois da recoleta completa. Confirmações de STF e DataJud, que não criam `decision_document`, seguem `verified` com marca do STJ no acervo. Limite declarado: a atribuição geral de compromissos a dimensões é impossível no formato legado de `sem_conteudo`, que não guarda a posição dos compromissos, e `persistir_resultado` também os coleta de `evidencia` na raiz, de `ultima_versao_oficial_anterior` e de `cadeia_alteracoes`, fora das quatro dimensões. Um registro forjado pelo persistidor (identidade `verified` com tripla incompleta de recibo vetado e a evidência permitida em qualquer dessas posições, numa dimensão `not_assessed` ou como segunda evidência da identidade) tem `request_json`, `result_json` e compromissos idênticos byte a byte aos de um registro legítimo, mesmo de uma só evidência: não se distingue pelo formato legado e fica `verified`. A implementação também mantém `verified` algumas formas sintéticas distinguíveis pelo formato e fora do padrão ordinário (texto `unknown` ou `unavailable` com evidência). Nas confirmações ordinárias de decisão, `DECISAO_CONFIRMADA_NA_CAPTURA` traz uma evidência na identidade e `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO` traz uma por julgado quando sai da listagem de julgados (decisão 0112; STF e DataJud também produzem o código de processo, com uma só evidência), cada uma com a tripla completa; a conferência não presume uma só evidência, aceita a confirmação múltipla legítima (todos os recibos existentes e não vetados) e recusa a que tem recibo vetado ou irrecuperável; com a finalização acima, nenhum produtor ordinário grava a forma de tripla incompleta; as formas forjadas só vêm do persistidor chamado diretamente. O veto também vale para a unicidade do julgado (0112), no STJ: o espelho do índice de obtenção vetada fica fora do candidato e das evidências, mas conta como multiplicidade conhecida (a classe é lida pelo mesmo critério do parser, `siglaClasse` ou `descricaoClasse`), e a listagem deixa de ser completa e de emitir prova. A prova gravada (inclusive por versão anterior) só é reaproveitada se não há julgado vetado do identificador no acervo e se o índice local, lido também offline e sem consultar a fonte, lista exatamente o julgado da prova; índice ausente não conta como multiplicidade conhecida, e índice presente que não se consegue ler (banco sem a tabela, conteúdo inválido, falha de abertura ou de acesso ao arquivo como EIO ou ELOOP, diretório no lugar do arquivo) impede o reaproveitamento, sem exceção: offline a resposta é `unknown` com `UNICIDADE_NAO_DEMONSTRADA`, online é `unavailable` (`EVIDENCIA_INDISPONIVEL`), pois a fonte é o próprio índice; só a ausência efetiva do arquivo (`FileNotFoundError`) é a exceção deliberada; componente do caminho que não é diretório (ENOTDIR) é indisponibilidade. A prova nova exige listagem completa com um só julgado, cujo identificador documental é fixado antes da resolução individual e confere com o candidato, o resultado do parser e o julgado confirmado; sem julgado local do identificador ausente por veto, e com o índice conferido de novo depois da recoleta. Fonte indisponível não grava prova. Quando resta um único julgado permitido sem prova suficiente, a resposta é `unknown` com `UNICIDADE_NAO_DEMONSTRADA`, sem a evidência do julgado vetado, até a recoleta permitida que substitui o último vínculo vetado. A garantia vale para gravações novas; o limite declarado do formato legado segue. Não cobre o que já existe na main sem relação com o veto (por exemplo, outro julgado do identificador com UF diferente no acervo, ou com a classe gravada só por extenso, como "AGRAVO INTERNO NO RECURSO ESPECIAL" contra "AgInt no REsp", que o normalizador de classes não equipara; isso inclui o julgado liberado cuja captura permitida traz a classe só nessa forma). Testes fixam o comportamento atual. Em `completo`, com marca no acervo, a confirmação de decisão cuja identidade não traz recibo recuperável e existente (lista de evidências vazia, `capture_id` vazio ou inexistente) também sai `unknown` com `CONFERENCIA_DO_VETO_INDISPONIVEL`. Todas as evidências da identidade precisam ter recibo existente; nos casos desta regra (lista vazia, `capture_id` vazio ou inexistente) o veto provado tem precedência sobre a indisponibilidade (`OBTENCAO_EM_CAMINHO_VETADO`). `capture_id` não textual torna a conferência indisponível; uma falha ao ler o histórico também a torna indisponível se ainda não se achou veto. Os recibos são examinados em ordem de id (e os vínculos de cada um em ordem de `decision_id`). Codificação do banco que não se determina na varredura torna a conferência indisponível, nunca exceção. A varredura é uma leitura das capturas (só os campos da tripla) por consulta, linear, com saída antecipada, e só ocorre com marca no acervo e dimensão `verified` (medição local, não garantia: cerca de 60 ms por 10 mil capturas com o casamento no fim). A gravação lê a chave uma vez (a troca de chave durante a gravação deixava compromisso e MAC sob chaves diferentes). A partir desta versão `save_capture` recusa (`IdentityConflict`) a reutilização com `final_url` divergente, e a URL da evidência vem do recibo persistido. Valor ilegível no registro (`capture_id` com substituto Unicode isolado ou não textual) torna a conferência indisponível, nunca exceção; `reason_code` que não é texto não levanta exceção, mas não impede `verified` quando há compromisso válido de captura permitida. A conferência recalcula os compromissos dos candidatos vetados com `url` e com `final_url` quando distintas; captura com campo ilegível (BLOB ou UTF-8 inválido) torna a conferência indisponível, nunca `verified`; o mesmo vale para o `id` da captura candidata. A confirmação de decisão (`DECISAO_CONFIRMADA_NA_CAPTURA`, `PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO`) exige, já na finalização, lista de evidências não vazia e a tripla completa (`capture_id`, `sha256` e `url`) em TODAS as evidências (uma evidência completa não mascara outra incompleta, que a gravação descartaria; compromissos distintos por julgado não se exigem, dois julgados do mesmo recurso mensal podem compartilhar a tripla): sem isso a identidade sai `unknown` (`SEM_EVIDENCIA_CAPTURADA`) e o registro não nasce `verified` sem compromisso. Registro anterior com evidência sem a tripla (que a gravação antiga descartava): em `completo`, o `capture_id` é recuperado de `result_json`; em `sem_conteudo`, havendo marca no acervo e confirmação de decisão sem nenhum compromisso, a conferência fica indisponível (`conferencia_veto: "indisponivel"`). A gravação do registro lê a chave uma única vez para todos os HMACs.
- **STJ: listagem dos conjuntos pelo HTML do portal (Task 0.1, parte da listagem; decisão XXXX, itens 1 a 4 da decisão nova; o item 3 da 0106 fica parcial, a marcação dos recibos em `/api/` é a parte 2, na entrada anterior).** `sync`, `health` e a leitura de precedentes voltam a funcionar sem `/api/`: a lista de recursos vem da página `/dataset/<nome>` (`connectors/stj_portal.py`) e todo pedido do conector ao portal passa pelo `StjPortao` (robots antes, 10 s por host, teto diário); página inesperada (inclusive item desconhecido na lista de recursos) é `stj_listagem_inesperada`, nunca lista vazia ou parcial, e o estado do portão fica no home do serviço, e bloqueio do host, teto ou exceção inesperada interrompem o `sync` sem marcar os recursos seguintes. `package_show` sai; o `sincronizar` comum usa os checkpoints do home (o primeiro `sync` após a atualização revalida cada mês uma vez, pelo portão; depois vale o checkpoint, e URL nova do mesmo conteúdo é registrada); `fetch` recusa `/api/` antes do cache; as sondas do `health` são consulta nova (nunca resposta guardada) e a negativa só vale se foi consultada. Recibos antigos em `/api/` seguem como na versão anterior (tratamento na Parte 2). Item da página sem link de download (recurso do portal sem arquivo) é pulado e registrado (`ListaDeRecursos.pulados`, `StjConnector.last_skipped`, aviso por conjunto, sem virar falha: `avisos` no resultado do `sync` e `pulados=N` nas sondas do `health`; link de download fora da forma canônica recusa a página), sem derrubar a página; dois ou mais downloads no item continuam recusando-a. Fixtures: página inventada (`sintetica`) e recorte da página oficial (`captura_real`, `recorte_de_captura_oficial`).
- **STJ: leitura dos pacotes de íntegras por época e plano de captura (Task J2.3; decisão XXXX).** Porta do ramo `feat/stj-integras-1.4` (a9bcf88) só a leitura (decisão 0044 do ramo: metadados em UTF-8, ZIP estrito, limites) e acrescenta `stj_integras_epocas.ler_pacote`: duas épocas (`atual` e `2022_2023`) por assinatura fechada de chaves e tipos, `epoca_nao_prevista` fora delas e `epoca_mista` (par recusado) quando metadados e ZIP são de épocas diferentes; item recusado com motivo não derruba o pacote. `captura.py` ganha o plano `stj` (GET fechado à página do conjunto e ao download de um recurso, nunca `/api/`, teto de 2 MiB) e `scripts/capturar_stj_integras.py` o roteiro das fixtures. Toda captura `stj` passa por `connectors/stj_portao.py`, sobre o portão da Câmara: `robots.txt` lido, guardado e decisivo; 10 s do fim de um pedido ao início do seguinte, com trava de arquivo durante o pedido inteiro; teto persistente de 8.000 pedidos por dia civil (um pedido que atravessa a meia-noite pode deixar no máximo 1 por host além do teto do dia seguinte); sem redirecionamento, UA identificado. Fixtures: todas `sintetica` (metadados e textos dos ZIP inventados, na disposição dos pacotes oficiais; nenhum texto oficial entra, e a recaptura e a regeneração dos recortes ficam com os mantenedores). Operação em `docs/operacao/stj-integras-captura.md`.
- **STF: coleta da API de jurisprudência por janela de data, DESLIGADA por padrão (Task J3.1; decisão XXXX).** `StfConnector.coletar_janela(inicio, fim)` percorre `acordaos`, `decisoes` e `sumulas` por data (nunca por termo), com paginação, esquema fechado e `unavailable` com motivo para tudo o que não for um envelope legível. A rota só sai para a rede quando a constante `stf_portao.ROTA_QUALIFICADA` for ligada pela decisão 0107 e houver portão de robots conectado em `stf_portao.PORTAO_ROBOTS` (hoje `None`: o robots do host serve o HTML da aplicação; ligada sem portão, a rota recusa antes da rede; conectado, o portão é consultado a cada pedido, sob a trava, depois de reler bloqueio e teto, e veta levantando `Unavailable`); ligada, respeita o teto de 10.000 pedidos por dia UTC e 5 s entre pedidos (também entre processos), e a API passa a ser bloqueada, por estado persistente, ao receber o cabeçalho `x-amzn-waf-action`, 401, 403 ou 429, um 2xx que não seja 200 com envelope válido, uma resposta ilegível ou um erro com marcador de desafio; demais 4xx e 5xx comum, COM resposta HTTP registrada pelo transporte neste pedido, só encerram a janela; sem essa prova positiva qualquer desfecho (falha de rede, DNS ou prazo, 3xx, recusa de política antes do envio (o 302 comum grava `sem_resposta`; o 302 com `x-amzn-waf-action` é desafio provado e grava `ambiental_desafio`; o destino do redirecionamento nunca é consultado), erro interno, falha copiada do cache da guarda, `Unavailable` de qualquer texto) bloqueia o host, categoria `sem_resposta` (falha fechada: o transporte não distingue falha de rede de erro interno), e reabrir é `PortaoApi().liberar_bloqueio()`; sem essa prova o pedido nunca termina normalmente (sucesso do cache da guarda levanta `stf_api_sem_resposta`, sem recibo de sucesso), a categoria gravada é sempre `sem_resposta` e a reentrada na mesma thread é recusada (`stf_api_reentrada`); pedido sem resultado gravado (processo morto, falha de gravação) também a mantém parada até o operador reabrir. `fetch` e captura por URL recusam o host da API. As fixtures são sintéticas; `scripts/capturar_stf_janela.py` é o roteiro das capturas oficiais, gravadas fora do repositório. Exceção inesperada depois do débito, na leitura dos documentos de uma página já entregue (coleta e captura por consulta) ou no portão de robots bloqueia o host e vira `unavailable` (`stf_api_excecao_inesperada`, `stf_api_robots_excecao`). O portão de robots só autoriza com retorno explícito `True`; `None` (função sem `return`) e qualquer outro valor recusam (`stf_api_robots_vetado`) antes da rede e do débito. `connector_fetch` ganha `ao_responder=` (aviso do status da resposta ou da falha de status do transporte, nunca do cache da guarda); o STF o usa para a prova positiva de resposta.
- **Apelidos de uso corrente em segunda passada opt-in, desligada por padrão (#67, #69 parte a; decisão 0103).** `extract`, `parse_one` e `verify.verificar` ganham `apelidos_novos` (padrão `False`, saída idêntica à anterior) para reconhecer `art. 4º do ECA`, `art. 121 do Código Penal`, `art. 5º da CLT` e outros apelidos de `_CODIGOS_E_LEIS`; só a entrada inteira em gramática fechada confirma, o resto sai `provavel` (`apelido_novo_nao_confirma`, `nome_tambem_designou_codigo_anterior`). Nenhuma fachada liga o opt-in: sem efeito observável até a Task 5.7 (parte de `service.py`). Correção do colega estpoc (PR #69).
- **Citação composta e inciso em romano não canônico não confirmam dispositivo (#67, #68; decisão 0102).** `art. 4º e art. 8º, § 2º da Lei X` deixa de sair `art4.par2` exata e `art. 88, inciso IIV` deixa de sair `art88.inc5` exata: ambas passam a `provavel` com as marcas `citacao_composta` e `inciso_nao_canonico`, e a fachada pede conferência (`ASSOCIACAO_REQUER_CONFERENCIA`). Só restringe; nunca produz `verified` a mais. Correção do colega estpoc (PR #68). Os casos que o PR deixa de fora (N1) ficam como `xfail` estrito, para a Task 2.4 da 1.4.0 final.
- Normalização de busca: remove os combinantes presentes com regex, preservando a equivalência com `translate` e evitando seu custo dependente da versão do Python (decisão 0104).

## 1.4.0a13 - 03/12/2026 (issue #73; nota de execução da 0099)

- **Padrão da fonte só na obtenção.** O windows-1252 da 0099 deixa de ser deduzido da fonte em toda leitura: vem de um marcador do `Response`, que nasce na obtenção nova do Planalto (HTTP, navegador da 0098, sessão assistida) ou na releitura de captura cujo recibo já registra `padrao_da_fonte_whatwg`. Bytes antigos sem esse recibo voltam à leitura estrita da 1.4.0a10.
- **Charset declarado e desconhecido.** `<meta>` com `charset` declarado e rótulo não reconhecido impede o padrão: a página é recusada (`charset_declarado_desconhecido`), nunca lida em windows-1252.
- **Recibo do navegador preservado.** A indexação pela fachada grava a captura a partir do próprio `Response` (`indexar_obra(..., resposta=)`), com procedencia, modalidade e recibo da 0098; o `sha256` do recibo é conferido contra o corpo; reindexar a mesma obtenção é idempotente.
- Mescla de snapshot compara também a decisão de interpretação; tentativa assistida só se registra depois de chamada real ao transporte; `listar_fontes` informa `sessao_assistida: requer_terminal` sem terminal interativo.
- `DERIVED_VERSION` 8, inalterada; snapshot próprio exportado do mesmo acervo.

## 1.4.0a12 - 02/12/2026

- Windows: a sentinela da vigilância fica na raiz do perfil efêmero. O observador continua recusando alterações em Extensions, e a própria barreira de sincronização deixa de alterar esse diretório.
- A a12 inclui a coleta automatizada e a interpretação de HTML da a11 (decisões 0098 e 0099). A a11 ficou em rascunho: o instalador recusou o snapshot da a10 com `SNAPSHOT_OUTRA_VERSAO`. A a12 distribui snapshot próprio, exportado do mesmo acervo (DERIVED_VERSION 8).

## 1.4.0a11 - 01/12/2026 (decisões 0098 e 0099)

- **Coleta automatizada do Planalto.** A rota de navegador (0098) deixa de recusar com `ALVO_SEM_PAUSA`: o `Network.policyUpdated` vazio emitido em resposta ao `Network.enable` não é tráfego, e a aba inicial criada depois do snapshot de alvos é aguardada e provada antes da navegação. No Windows com Python 3.11, o pipe de fechamento passa a ser não bloqueante sem `os.set_blocking`.
- `DERIVED_VERSION` 8, inalterada: a tentativa de reutilizar o snapshot da 1.4.0a10 foi recusada pelo instalador (`SNAPSHOT_OUTRA_VERSAO`). A a11 ficou em rascunho.

- **0099 — padrão de codificação do Planalto em captura nova.** HTML com `Content-Type: text/html`, sem
  charset, BOM, meta efetivo ou declaração XML e inválido em UTF-8 admite windows-1252 somente com a fonte
  explicitada pelo conector. Recibo, derivado e `proveniencia.interpretacao` registram `padrao_da_fonte_whatwg`.
  UTF-8 válido e declarações mantêm precedência; releitura legada conserva a conferência da 0065.
- **0098 — captura por Brave headless identificado.** Nova porta `transport.capturar_navegador`, com bytes brutos e
  validações da 0089, perfil efêmero, UA nativo mais identificação do projeto, idioma fixo, robots na própria sessão,
  intervalo mínimo de 2 s por host e nenhuma repetição automática. Proveniência `navegador_automatizado` conservada
  no banco, na evidência e no snapshot; sem migração adicional à 018.
- No modo ativo, `Fetch.enable` pausa somente o documento da URL declarada no estágio de resposta;
  `Fetch.getResponseBody` fornece base64 após Content-Encoding e antes de charset, inclusive em respostas curtas.
  `Fetch.continueResponse` envia somente o ID. Bytes, status, cabeçalhos e contadores continuam confrontados com
  os eventos Network; o observador passivo e sua recusa de streaming tardio permanecem intactos.
- No modo ativo, a saída exige `ActiveProcesses=0` do Job ainda aberto e término do principal;
  nenhum resultado depende de enumeração CIM. Falha de remoção do perfil após essa prova preserva
  a sobra isolada e entrega aviso `LIMPEZA_ASSISTIDA_PENDENTE` no recibo. Sem prova de saída, recusa.
- `FV_0098_DIAGNOSTICO_CDP=1` grava sequência CDP e multiplicidades de cabeçalhos, sem valores,
  em `sessao-0089-*-cdp.jsonl` no home usado pelo ensaio; nomes desconhecidos são agregados e IDs pseudonimizados.
- No modo ativo, robots 404 dispensa Content-Type e descarta o corpo sem interpretação; robots 200 e documentos
  mantêm a matriz. O confronto Fetch × ExtraInfo tolera somente a omissão de `set-cookie`/`set-cookie2` pelo Fetch;
  quando presentes, seus hashes devem concordar. O recibo conserva apenas as contagens vistas no ExtraInfo.
- `fv captura --navegador URL` entrega recibo JSON. `fv config --planalto-navegador ligado|desligado` escolhe a rota
  do Planalto no home, antes da obtenção. Padrão desligado; NPL somente em captura avulsa. Não altera `verified`.
- Aceite real pendente: neste sandbox a proteção ACL do perfil é recusada antes do lançamento do navegador.

## 1.4.0a10 - (decisão 0096)

- **Leitura idêntica no Windows e no Linux.** A lxml traz libxml2 2.11 no Windows e 2.14 no Linux, e as duas liam de
  modo diferente o HTML do Planalto: referências numéricas de 128 a 159 (`&#150;`, o travessão do inciso) viravam
  caracteres de controle no Windows, e `</body></html>` soltos no meio da página mudavam o que era lido. O parser
  1.2.6 normaliza as duas coisas antes da lxml. Corrige a falha da atualização da 1.4.0a9 no Windows sobre home com
  acervo (`reprocessamento falhou em 10 captura(s): interpretacao_indisponivel`).
- **Rito.** Antes da tag, o candidato é instalado no Windows sobre a cópia de um home com histórico.
- `DERIVED_VERSION` 8: acervo reconstruído e snapshot novo.

## 1.4.0a9 - 28/11/2026 (decisão 0094)

- **Parser Planalto 1.2.5: deixa de confirmar texto errado.** Artigo de outro ato dentro de link não vira artigo
  da obra; redação viva vazia depois de riscada e nota editorial cortada no meio não são servidas (os dispositivos
  afetados saem `unknown`). O inciso sem travessão da CF continua pendente (decisão 0095).
- **Citação.** Complemento de dispositivo ou alternativa logo depois da norma ("art. 5º da CF/88, § 2º", "... ou do
  ADCT?", "art. 5º da Lei 6.404/1976, § 2º") não confirma o artigo; data diferente da promulgação da Constituição
  não é exata.
- **Renovação.** A pendência só sai com captura de data posterior à anterior e ao sinal que a abriu; mesmos bytes,
  captura mantida pela monotonia ou intermediária vão para `sem_renovacao`.
- `DERIVED_VERSION` 7: acervo reconstruído e snapshot novo.

## 1.4.0a8 - 27/11/2026 (decisão 0093)

- **Atualizar o pacote não paralisa mais a manutenção.** O recibo persistido do robots.txt (e o do termo da Câmara)
  exigia o User-Agent exato da versão em execução; depois da atualização para a 1.4.0a7, toda obtenção falhava como
  `persistencia_local_falhou`, sem prazo para passar. Os recibos aceitam o User-Agent identificado de qualquer
  versão do pacote; os demais campos continuam conferidos contra os bytes.
- **Reabertura dos bloqueios herdados do parser.** `fv acervo abrir-normas-leg --decisao "…"
  --liberar-recursos-do-parser` libera, com registro, os bloqueios por recurso gravados como `resposta_inesperada`
  antes da publicação da 1.4.0a7, quando a leitura não aceitava `encoding` como objeto único; bloqueios posteriores
  não são tocados.
- Snapshot oficial `freoa-verifica-snapshot-20261127-1.4.0a8.tar.gz` (mesmo acervo da 1.4.0a7).

## 1.4.0a7 - 26/11/2026 (decisão 0092)

- **Instalador do Windows não para mais por aviso em stderr.** Com a saída redirecionada, o aviso de versão nova do
  pip derrubava a etapa "instalar wheel" (visto na instalação da 1.4.0a6). O instalador desliga esse aviso e só o
  código de saída decide a falha de cada etapa.
- **Instalador para Linux e macOS** (`scripts/instalar-freoa-verifica.sh`), com as mesmas etapas e exigências de
  attestation do instalador do Windows.
- **Manutenção do acervo agendada pelos instaladores** (`-SemAgendamento` / `--sem-agendamento` dispensam), com
  `agendamento` gravado em `instalacao.json`. `fv acervo agendar` ganhou LaunchAgent no macOS e, no Linux sem systemd
  de usuário, o crontab do usuário.
- **Correções do teste em Debian 13.** A CF volta a renovar pelo normas.leg.br (escolha da manifestação em
  português); lei com versão única (`encoding` como objeto) deixa de dar `resposta_inesperada`; teto de chamadas
  adia a rodada sem registrar falha (também quando o motivo vem agregado por fonte), `fv acervo manter` sai com 0 em
  resultado parcial e com 1 quando nada foi concluído (`adiado`); o agendamento no systemd
  tenta habilitar lingering e avisa quando não consegue; o instalador sh mostra o motivo da falha do `fv`; mensagem
  informativa do systemd sai em `detalhe`, não em `erro`.

## 1.4.0a6 - 25/11/2026 (decisão 0091)

- **Auditoria r1 (emenda A).** Dez achados do parecer Codex: fronteira no parser, Constituição por ano, reconfirmação estrita, rota normas_leg, cursor de manutenção, metadados, MCP, evidência, manifesto, bateria.
- **Parser do Planalto 1.2.4 (confirmação indevida corrigida).** Dispositivo em fonte órfã fora de `<p>` era
  descartado; artigos inteiros (CF arts. 57, 62, 126, 222; ADCT art. 52) ficavam fora do modelo e seus parágrafos
  sob o artigo anterior. `art. 61, § 3º, da CF` com o texto do art. 62, § 3º saía `verified`; `art. 5º, LXXVIII`
  saía `inexistente`. Também LINDB art. 6º, § 1º, Lei 6.385 art. 21 e DL 1.978/1982. Fonte com mais de um
  dispositivo gera `DISPOSITIVO_FORA_DA_ARVORE` e impede negativa.
- **Derivados 6.** Homes anteriores respondem `ACERVO_DESATUALIZADO` até `fv acervo reconstruir`. Emenda à 0065:
  decisão legada já conferida não exige modelo idêntico quando muda a versão do parser.
- **`obter_dispositivo(abrangencia="integral")`** (MCP, REST, `fv lei --integral`): artigo com incisos, parágrafos e
  alíneas, cada um com vigência própria, e `texto_integral`.
- **Capturas recentes não canônicas** (`capturas_recentes_nao_canonicas`) declaradas em `obter_dispositivo`; reconfirmação retirada na auditoria r2.
  `capturas_recentes_nao_canonicas` explica por que a captura servida é antiga.
- **Citação:** "Constituição Federal de 1988, art. 5º", "CF/88", "CRFB/88" e "CR/88"; Constituições de 1824 a 1969
  como obras próprias (nunca a de 1988); Constituição estadual não vira Federal. Semente e `planalto.work_key`
  deixam de registrar toda `CF` como 1988.
- **`fv acervo renovar`** e aviso `acervo_envelhecendo` (`doctor`, início do MCP); agendamento em
  `docs/operacao/renovacao-do-acervo.md`.
- **Emenda A da 0091:** `fv acervo revalidar` lê os metadados do normas.leg.br (`dateModified` e versão `Current`) e
  marca para renovação o que mudou (gatilho, nunca prova); `fv acervo manter` (revalidar e renovar) e
  `fv acervo agendar` (tarefa diária do usuário, sem administrador); `fv acervo abrir-normas-leg` com escopo
  `metadados_e_renovacao` por home; URL de metadados com URN literal; `doctor` com `acervo_manutencao`.
- **Rodadas r2 a r4 (auditoria Codex).** Fonte órfã ambígua (remissão "Art. 45 da Lei ...", abertura citada sem
  introdução, itens numéricos na mesma fonte) bloqueia o artigo em vez de virar dispositivo; abertura citada órfã
  depois de "...redação:" segue para a máquina de citação, como no `<p>`; alínea só com rótulo é dispositivo próprio,
  servido como `unknown` / `dispositivo_sem_redacao_normativa` e marcado em `texto_integral`; metadados do
  normas.leg.br com qualquer identificador de outra obra são recusados; Constituição estadual só pelo complemento
  sintático da ocorrência; `manter` com guardas independentes.
- **Regra conservadora do titular (rodadas r5 e r6).** Artigo inteiro em fonte órfã só entra se continua a
  numeração do ato; remissão com preposição e determinante vira fronteira. "Constituição" sem Federal, da República,
  do Brasil, ano ou CF/CRFB/CR, ou com qualificador territorial na mesma frase, sai `provavel`
  (`requer_conferencia`), nunca exata. Encerramento: marca de ente estadual ou municipal em qualquer ponto do texto
  (Constituição Estadual, CE/SP, Lei Orgânica, "do Estado de ...") também impede a exata; resíduo do parser
  declarado na 0091.

## 1.4.0a5 - 15/11/2026

Mesmo conteúdo funcional da 1.4.0a4, que foi construída (tag `v1.4.0a4`, rascunho no GitHub) e não
publicada: o wheel não registrava snapshot da própria versão, e a regra de vínculo (snapshot exportado
pela mesma versão do pacote) recusou o da 1.4.0a3 (`SNAPSHOT_OUTRA_VERSAO`), apurado na auditoria dos
bytes antes da publicação. A 1.4.0a5 traz snapshot próprio, exportado por ela a partir do corpus da 1.4.0a3 (mesmo
`derived_version`).

## 1.4.0a4 - não publicada

Decisão 0085. Corrige os erros do `doctor` com rede e acrescenta rota sob demanda para legislação federal.

- BCB: a borda do BCB recusa `querytext` com `="` (HTML "Requisição inválida!", status 200), causa do
  `resposta_invalida` na a2 e na a3. Consulta passa a `Propriedade:"valor"`, com tipo e número
  conferidos no cliente; página filtrada com resultados não examinados é
  `unavailable(resposta_parcial_sem_correspondencia)`, nunca ausência nem total fabricado.
- Conector `normas_leg` (normas.leg.br, Congresso Nacional): metadados por URN e textos `Current`
  (compilação monovigente da Câmara) ou `Original` (publicação no DOU), com hash, versão, valor legal
  declarado (`UnofficialLegalValue`), licença CC BY 4.0 e atribuição. Robots RFC 9309, ritmo de 5 s,
  teto de 12 requisições por chamada e barreiras persistidas, pelo portão da Câmara parametrizado.
- Obra federal: Câmara primeiro; `normas_leg` só por ausência ou por motivo de alcance da Câmara
  (`ativacao_ao_vivo_pendente`, `especie_busca_nao_demonstrada`). Cobre MPs, decretos, decretos-leis,
  leis complementares e normas anteriores a 1970.
- Rota `nao_apurada`: verificação por `normas_leg` é sempre `unknown(rota_nao_qualificada)`, com trecho,
  âncora e evidência; a procedência é reconhecida por rótulo, perfil, metadados ou host.
- Documentos antigos em quarentena no parser (CTN, Decreto-Lei 2.627/1940, decretos com regulamento
  anexo) são capturados sem trecho.
- Instalador detecta pacote MSIX e relança fora do contêiner por `Win32_Process.Create`, sem desvio;
  `doctor` alerta `home_virtualizado`.
- `scripts/ruff_catraca.py` deixa de aceitar Ruff ausente como zero achados.
- Acervo: previa reanexar o snapshot da 1.4.0a3, sem nova exportação; recusado pela regra de vínculo
  (ver 1.4.0a5).

## 1.4.0a3 - 13/11/2026

Pré-release das correções do incremento IL (IL.1 a IL.3-c) sobre a rota Câmara (Legislação Informatizada). **Não é o IL qualificado:** a Porta L não foi aprovada; a matriz de capacidades por rota continua `nao_apurada` e nenhuma capacidade de legislação recebe rótulo de substituição (decisão 0084).

- Rota Câmara (`camara_legin`) com ativação ao vivo registrada (decisões 0080 e 0081), inventário que alimenta o home pelo preflight único da cadeia de descoberta e releitura que reconstrói e reconfere o conjunto de descoberta (decisão 0082).
- Rótulo do dispositivo no texto da rota Câmara pela convenção das demais fontes (parser `camara-legin-5`; modelos anteriores exigem nova captura).
- Falha local do parser isolado (importação, processo, tempo, memória, saída) separada de conteúdo inválido, com causas de lista fechada e sem texto livre do processo filho.
- Recibo gravado da Câmara conferido na mesclagem, na gravação e na reconstrução (modelo de ameaça da decisão 0083).
- Instalação de snapshot: o pacote recebido é conferido relacionalmente antes de qualquer mesclagem (`snapshot_relacoes_invalidas`).
- Executor da Porta L (`scripts/porta_l.py`) e campo aditivo `remissoes[]`.
- Apuração no conjunto de desenvolvimento, rede bloqueada: zero confirmações indevidas (eram 24 antes da IL.3-c); nenhuma capacidade atinge o piso.

## 1.4.0a2 - 04/11/2026

Pré-release do incremento IL.0 (emenda IL do plano 1.4.0 e decisão 0075). Correção da fronteira e estado temporal com data referida a D, tipagem de evidência em eixos, nova ferramenta `obter_registro` com conferência por HMAC, novos metadados em `listar_fontes` e contrato formal do consumidor FREOA.

### IL.0-R, rodada 2

- Campos aditivos (`fundamento_temporal`, `correspondencia_textual`) normalizados no último ponto antes da emissão em todo estado de `verificar_citacao` e `obter_dispositivo`, inclusive `formato_invalido`, `requer_conferencia`, `ambigua`, `indisponivel`, `inexistente`, `unknown` e a recusa pelos derivados incompatíveis; `correspondencia_textual` é nula depois de qualquer rebaixamento da identidade.
- Evidência da situação cadastral pelo construtor comum, com o recibo da captura; `natureza_texto` deduzida do documento, não da autoridade.
- Âncora do registro legado fora do banco (arquivo da chave do home; na conexão gerenciada em banco sem home, sem registro global); reaplicar a migração não a recompõe. `obter_registro` devolve integridade inválida, sem exceção, para qualquer coluna lida com tipo SQLite inesperado (BLOB, número), texto que não é UTF-8, JSON inválido ou âncora malformada.
- IL.0-R, rodada 3: as migrações 17 a 19 do ramo (nunca incorporadas nem publicadas) viram a migração única 17 (`run`, `capture.procedencia` e selo do legado). Consolidação deliberada: nenhum banco real tem estado intermediário; o ponto de partida é o banco da `main` (versão 16), cujos registros viram legado autenticado.
- A recusa por derivados incompatíveis em `verificar_citacao` e `verificar_texto` grava recibo e devolve `run_id` em serviço gravável.
- Contrato do consumidor com variantes por discriminante: a verificação exige as quatro dimensões e seus `status`/`reason_code`; a recusa e a recuperação com integridade inválida têm forma própria.
- Decisões, súmulas e processos dentro de `verificar_texto` e a recusa pelo gate de derivados têm recibo ou declaração de não gravação. Motivo `sem_fundamento_do_periodo` também em `verify.verificar` para revogação sem data.
- Contrato do consumidor com todas as variantes legítimas da fachada.

### Correção de estado com data referida a D (decisão 0075, seção 2)

- Consulta com `data` referida a D anterior à data corrente ("consulta histórica") sem fundamento documental do período retorna `temporal.status == "unknown"` com `reason_code: "sem_fundamento_do_periodo"`. O texto riscado da compilada e a data de ato alterador não constituem fundamento temporal do período.
- Em consulta histórica com trecho, `text.status` retorna `unknown` com `reason_code: "sem_fundamento_do_periodo"`. O resultado do confronto mecânico com as redações conhecidas é exposto no campo aditivo `correspondencia_textual` (`resultado`, `redaction_id`, `riscada`, `origem`), nunca no estado.
- `nao_existia` é restrito a: (a) D anterior à data do próprio ato; (b) D anterior ao ato que incluiu o dispositivo quando a anotação for de inclusão sem questão de juízo pendente.
- A regra prevalece em todas as portas de saída: `verificar_citacao`, `verificar_texto`, `obter_dispositivo` (`vigencia.status` e `vigencia.reason_code`). A situação declarada pela página do ato (`situacao_obra`) não rebaixa abstenção por falta de fundamento temporal em negativa.
- `historico_dispositivo`: itens da linha do tempo ganham `limites_inferidos` (bool) e `fundamento_temporal`.

### Eixos de evidência e metadados de defasagem (decisão 0075, seção 3.2)

- Campos aditivos em `evidence[]` e `evidencia`:
  - `captured_at`: instante da captura (estável para consumo por agentes).
  - `acervo_ate`: data de corte do acervo congelado (`AAAA-MM-DD` em acervos locais como Planalto; `null` em fonte viva).
  - `source_kind`: espécie normativa tipada (`lei`, `resolucao_cvm`, `resolucao_bcb`, etc. ou `nao_identificado`).
  - `natureza_texto`: `publicacao_original`, `consolidacao_oficial`, `reconstrucao_mecanica` ou `nao_identificado`.
  - `procedencia`: `captura_direta`, `snapshot`, `cadeia_de_alteracoes`, `sessao_assistida` ou `nao_identificado`.
  - `esfera`: `federal`, `estadual`, `municipal` ou `nao_identificado`.

### Qualificação e incidentes em `listar_fontes` (decisão 0075, seção 3.3)

- `qualificacao`: lista de qualificações formais por porta e escopo (`porta`, `escopo`, `estado`, `versao`, `manifesto`, `rotulo`).
- `avisos_incidente`: comunicados de incidentes conhecidos (`id`, `data`, `versoes_afetadas`, `acao`, `descricao`, `referencia`), unindo catálogo versionado e `<home>/avisos_incidente.json`.

### Ferramenta `obter_registro` (decisão 0075, seção 3.4)

- Nova ferramenta pública em Python, MCP e REST (`GET /v1/registros/{run_id}` e `POST /v1/registros/{run_id}/conferencia`).
- Permite recuperar registro local de operações de verificação por `run_id`.
- Em modo `sem_conteudo`, protege dados sensíveis através de compromissos HMAC (`hmac-sha256`) canônicos sobre tuplas de evidência e fundamento temporal, permitindo conferência por apresentação externa sem persistência em claro no banco local.
- `registro_mac` garante a integridade de ponta a ponta do registro armazenado.

### IL.0-R: correções do passe final do PR #25 (`docs/auditoria/1.4.0/il0r-especificacao.md`, C1 a C12)

- C1: guarda histórica única. A situação cadastral (CVM, BCB, CMN; `revogada` e `cancelada`) nunca produz negativa para D diferente de hoje, qualquer que seja o estado intermediário (`unknown` com qualquer motivo, `not_assessed`, consulta sem dispositivo), com ou sem data de efeito, inclusive em consulta futura. A mesma guarda se repete na resposta final de `verificar_citacao`, `verificar_texto` e `obter_dispositivo`. Mantêm-se `nao_existia`, `ambiguous` e entradas inválidas.
- C2: removido `fundamento_temporal` de `temporal.select` e de `verify.verificar` (sem resolvedor de versões oficiais, só no IL.2). O campo publicado é sempre `null`.
- C3: a restrição de inclusão e de `redacao_dada` futuras vale só para consulta histórica; a corrente tem a semântica de `430e654`.
- C4: `fundamento_temporal` e `correspondencia_textual` em todo ramo de `verificar_citacao` e `obter_dispositivo`; a correspondência é `null` sempre que a identidade final não for `verified`.
- C5: em consulta histórica sem fundamento, `text.reason_code` é `sem_fundamento_do_periodo` também nos ramos de revogação.
- C6: toda evidência capturada (normas e decisões) sai de um construtor único com os seis eixos. `procedencia` é persistida por captura (migração 17, coluna `capture.procedencia`): `captura_direta`, `snapshot` (instalação de snapshot, inclusive em acervo misto) ou `sessao_assistida`; captura anterior sem marca é `nao_identificado`.
- C7: `acervo_ate` calculado na emissão, sem cache.
- C8: o registro legado é o que o selo autenticado por HMAC do home lista (migração 17 e criação da chave); registro novo sem MAC dá `integridade.confere: false`.
- C9: `obter_registro` não escreve no banco (leitura da chave separada da criação); funciona com `PRAGMA query_only=ON`.
- C10: `obter_registro` entre as operações contadas.
- C11: decisões, súmulas, processos e as saídas antecipadas com conclusão gravam recibo e devolvem `run_id`; em modo somente leitura a resposta traz `registro: {gravado: false, motivo: "somente_leitura"}`.
- C12: `vigencia.status` do consumidor com os literais publicados (`vigente_na_fonte`, `unknown`, `revogado`, `nao_existia`, `ambiguous`) e quatro casos novos no harness (revogação corrente, inexistência documental, obtenção histórica, sem caminho).

### Contrato do consumidor FREOA (decisão 0075, seção 3.5)

- Especificação formal em `tests/contrato/consumidores/freoa.json` definindo os caminhos obrigatórios e estados esperados para `verificar_citacao`, `obter_dispositivo`, `listar_fontes` e `obter_registro`.
- Teste de contrato `test_contrato_consumidor_freoa_satisfeito` validando conformidade em Python, MCP e REST.

## 1.4.0a1 — 28/10/2026

Pré-release do incremento I1 do plano `docs/PLANO-1.4.0.md` (pipeline e preparação das fontes). Decisões 0067 a 0070. Registros em `docs/auditoria/1.4.0/`. O que a versão não entrega vem logo abaixo, e vale mais do que o resto desta seção.

### O que NÃO entra na 1.4.0a1

- **Íntegras do STJ (I1.2): adiadas para o I2.6.** O passe final independente sobre o PR #10 terminou com bloqueador (vínculo entre o texto e o espelho do acórdão não provado com candidato único; graus intermediários do campo `recurso`), e o item inteiro foi adiado, sem incorporar o código. A cobertura do STJ continua a da 1.3.0: espelhos (ementa) de quatro órgãos; sem íntegras. O que o I2.6 precisa resolver está em `docs/auditoria/1.4.0/pr10-adiamento.md`.
- **Regra de robots alinhada ao RFC 9309 e modo POST/sessão no instrumento de sondas (S0b): não implementados.** O instrumento de sondas segue a regra conservadora (4xx no `robots.txt` = permissão indeterminada, e o host para). Sem o modo POST/sessão, nenhuma rota de resultado com contagem foi alcançada, e o volume da seção 4 do plano continua sem medição.
- **Nenhuma ferramenta nem fonte nova no contrato público.** Esta versão não muda o contrato MCP, `service.py` nem `transport.py`. Os requisitos de paridade (abaixo) são documento, não código.
- **A bateria ao vivo da linha de base tem quatro falhas e o p95 do bench viola o piso do D4** (abaixo). A 1.4.0a1 não as corrige.

### Instrumento de sondas (S0) e rodada 1

- Fonte-sonda no instrumento de captura (`freoa_verifica/sondas.py`, `captura.capturar(..., fonte_sonda=...)`, `scripts/capturar_fixture.py --fonte-sonda <id> --sonda`): catálogo imutável de 16 fontes e seus hosts, com nível de confirmação A (página oficial lida) ou B (bloqueado até confirmação documental ou `--confirmado-por-titular`); hosts recusados registrados com o motivo; pedido por transporte comum, com User-Agent identificado, sem repetição, sem redirecionamento e sem sobrescrever captura anterior. O registro leva `fonte_sonda`, e `conector` fica nulo. Só `captura.py` importa `sondas.py`, o que um teste estrutural por AST prova sobre o fecho de imports de `service`, `mcp_server` e `cli`. Roteiro em `docs/S0-SONDAS.md`.
- Decisão 0069: restrição geográfica geral do DJEN (403 a origens fora do Brasil) não é recusa para a regra 3 quando o acesso parte do ambiente normal de operação do produto no Brasil, pelo transporte comum, sem repetição. Proxy, VPN ou qualquer rota que faça origem estrangeira parecer brasileira continua vedado. Vale só para o DJEN; barreira recebida do Brasil leva à sessão assistida (0067) ou a pedido formal de acesso.
- Rodada 1 (28/10/2026, notebook do titular, pelo instrumento): dos hosts de nível A, o `robots.txt` do portal do TST veda tudo (`Disallow: /`); o do CJF veda `/api/`; o da API do DJEN respondeu 200 com regras abertas; o do TJPR permitiu a rota sondada. Seis robots responderam 200 e foram recusados pelo transporte (`transporte_RespostaInvalida`) sem que o registro traga o motivo detalhado, e três responderam 404 (parada pela regra conservadora). TRF2 (bloqueio de host e 503) e TRF3 (timeout) pararam; TJSP manteve a barreira anterior (`desafio_captcha`), sem nova tentativa. Nenhum volume foi medido. Relatório e capturas em `docs/auditoria/1.4.0/s0-rodada1/`, leitura em `s0-rodada1.md`.

### Manifesto de aceite (I1.5, reduzido)

- `release/acceptance_manifest.json`, seu esquema e `scripts/manifesto_aceite.py` (só biblioteca padrão): registram as oito etapas do critério de conclusão (plano, seção 5) por incremento, com recibos tipados (commit, sha256, URLs do repositório, tag, versão), igualdades entre etapas, catálogo fixo de itens do plano e pareceres locais com hash e última linha `SEM BLOQUEADOR`. O teto de rodadas não equivale a aprovação. Decisão 0068.
- Escopo reduzido pelo D5 depois de três rodadas com bloqueador: o validador deixa de pretender conferir o conteúdo da bateria ao vivo e do ambiente (Windows e IP brasileiro), que passam ao auditor por recibo de parecer (`parecer_bateria`, `parecer_instalacao`). O manifesto só prova existência, hash e a linha final do parecer. A decisão 0068 diz o que o código impõe e o que fica a cargo do auditor.
- Decisão 0070: depois do teto do D5, admite-se uma única correção restrita a registro (manifesto, rótulo, notas, histórico, referências), sem código de produção, critério ou escopo, com conferência curta do auditor que não conta como rodada.

### Requisitos de paridade (I2.1)

- `docs/PARIDADE-1.4.md` fixa, antes de qualquer implementação, os requisitos obrigatórios e desejáveis de seis funções (`informativo_juridico`, `timeline_decisoes`, `listar_overruling_por_tema`, `listar_tribunais`, `listar_ramos_direito` e partes em `obter_decisao`), com a prova de aceite de cada um: transporte único, proveniência por item, indisponibilidade tipada, cobertura em resultado vazio, ordenação determinística, sem modelo, mesma resposta pelos três adaptadores, ferramentas novas como `experimental`, p95 e atualização em 72 h. Pela decisão do D5, violação demonstrada de requisito obrigatório bloqueia o merge. Pedidos de autos ficam fora do escopo (plano, seção 9, item 4).
- Redução de escopo pelo D5: o esquema de saída das partes (`parte_idx`, `parte_tamanho`) passa à decisão formal de contrato que precede o código do I2.4; o requisito conserva só a garantia material.

### Linha de base de bench e bateria ao vivo (I1.4)

Medida sobre a 1.3.0 instalada pelo instrumento oficial, no notebook do titular, em 27/10/2026 (`docs/auditoria/1.4.0/i14-bench-e-live.md`).

- Bateria ao vivo: 27 aprovados, 3 xfail e 4 falhas em 128,09 s. Os xfail são o TJSP (`ambiental_desafio:desafio_captcha`). As falhas, classificadas pelo arnês como `regressao` e mantidas assim, são o Planalto (positivo, negativo e documento; `recusa_identificado_planalto`) e o TCU (negativo; `tcu_busca_incompleta_limite_de_varredura`). A execução não isola a causa e não afirma que não sejam regressões; Planalto e TCU ficam fora do escopo do I1, e a cascata do Planalto é o I3.6.
- Bench (44 casos do conjunto-ouro da 1.2.0, sobrajuste declarado): 41 de 44 iguais à 1.2.0 numa projeção declarada, nenhum dos 36 casos não temáticos alterado, três temáticos com top-5 alterado (D8, E4, E5). Nenhum negativo plantado teve confirmação positiva.
- **Tempo por consulta: p50 2,1 s; p95 21,1 s; máximo 31,4 s. O p95 está acima do piso do D4 (p95 de 20 s em consulta federada).** O piso vale para a Porta A, medida sobre a avaliação estratificada, e esta bateria não a substitui; sinaliza o risco. Consultas acima de 20 s: D7, E4 e E5.

### Plano, regras e ressalvas

- Plano `docs/PLANO-1.4.0.md` com a emenda da Porta A pelo uso real (societário, M&A, mercado de capitais) e TRF1 a TRF3 na 1.4 (PR #9 e emenda).
- Decisão 0067: regra invariável 3 com a sessão assistida (captura pela porta única do transporte, `modalidade_acesso: sessao_assistida`, três denominadores de acesso na cobertura) e regra 7 reescrita (nenhum modelo generativo; ranqueamento local só no plano de descoberta e só pelo gate do plano). Sem código nesta versão.
- I1.3: `noqa` por linha, no lugar de `ignore`, em `stj.py` e `derivados.py`, com a consulta paginada do STJ de valor idêntico ao da 1.3.0 (teste por AST e SHA-256 da SQL).
- I1.1 concluído antes: Trusted Publisher cadastrado e a 1.3.0 publicada na PyPI com os hashes do `SHA256SUMS` da release.

### Saúde das fontes

- Correção do arnês live: `inicio` saía `null` no `saude-fontes.json`, porque `pytest_sessionstart` não é chamado em `conftest.py` de subdiretório. `tests/live/conftest.py` marca o início em `pytest_configure` (reenviado ao conftest carregado na coleta) e, por salvaguarda, em `pytest_collection_finish`. A semântica de `completa` e dos estados não muda. Teste de regressão com o conftest em subdiretório (`tests/test_saude_fontes.py`).

### Distribuição

- Versão 1.4.0a1 em `pyproject.toml`, `freoa_verifica/__init__.py` e no padrão de `-Versao` de `scripts/instalar-freoa-verifica.ps1`. Nenhuma outra mudança no instalador.
- O digest do snapshot da 1.4.0a1 consta de `freoa_verifica/data/snapshots-oficiais.json` (acrescentado depois da exportação, pelo procedimento de `docs/RELEASE.md`) e a instalação vinculada foi feita (`docs/auditoria/1.4.0/release-1.4.0a1.md`). O README continua apontando para a última versão estável (1.3.0).
- Vínculo do snapshot por igualdade de versão (decisão 0051, emenda 1.4.0a1): `_da_versao_instalada` compara a versão normalizada (PEP 440) inteira, não só os números iniciais; 1.4.0a2 e 1.4.0 recusam a entrada da 1.4.0a1 (`SNAPSHOT_OUTRA_VERSAO`).
- Notas da release: o workflow publica só a seção da versão da tag (`scripts/notas_da_versao.py`), não o CHANGELOG inteiro; seção ausente falha o job.

## 1.3.0 — 20/10/2026

Origem: plano `docs/PLANO-1.3.0.md` e comparativo com o juscraper (`docs/auditoria/2026-10-19-comparativo-juscraper.md`). Decisões 0045 a 0057.

### Evidência e contrato

- Indisponibilidade classificada (decisão 0045): `Unavailable` ganha `categoria` e `evidencia`; a saída JSON ganha `categoria` e `evidencia_indisponibilidade` (aditivo). Categorias por prova positiva: `ambiental_desafio`, `fonte_fora`, `recusa_identificado`, `resposta_inesperada` e `regressao`; sem prova, `categoria` é `null`. Testes live: desafio ambiental ou fonte fora, com evidência, viram xfail.
- Contrato JSON 1 (`docs/CONTRATO.md`): campos, estados, nulidade e mudanças aditivas. `CONTRATO_VERSAO = "1"` e campo `contrato` em `listar_fontes` (aditivo).
- Respostas da 1.2.0 congeladas em `tests/contrato/esperado/` (Python, MCP e REST), com teste de compatibilidade que normaliza só os campos voláteis documentados.
- Verificador de contrato compara campos por elemento de lista, tipo e nulidade (B2-05, B3-07).
- Captura reproduzível (decisão 0049): a busca do TJDFT tem origem única (`build_search_payload`); `captura.capturar` monta a requisição pelos `build_*` e a envia por `connector_fetch`; `scripts/capturar_fixture.py` é o caminho para nova captura.
- Fixtures com proveniência (decisão 0052): todo arquivo de `tests/fixtures/` consta de `FIXTURES.json`, com categoria `captura_real` ou `sintetica`.
- Bateria do snapshot (decisão 0057): `fv acervo conferir` confere o acervo em modo somente leitura (contagens por fonte, órgão e mês do STJ, recursos CKAN, pendências do `sync_state`, duplicatas, decisões sem captura, datas fora do recorte, derivados antigos) e compara com manifesto congelado (`--gravar-manifesto`, `--manifesto`; `--estrito` inclui pendências). Sai com 1 em qualquer divergência.
- Bateria, conteúdo × sincronização (decisão 0057, emenda): o manifesto separa `conteudo` (o que o snapshot carrega) e `origem` (`recursos_ckan`, do `sync_state` do produtor); `--pos-instalacao` confere só o conteúdo e exige acervo sem `sync_state`; `--manifesto` sem `sync_state` registra `origem: "nao_aplicavel_pos_instalacao"`. Manifesto antigo continua legível. Corrige a falha de `--manifesto` por `recursos_ckan` após `fv snapshot install`.
- Correções da auditoria do bloco 3: `fv acervo conferir` sem datas herda o recorte do manifesto (B3-02); `--gravar-manifesto` recusa destino dentro do acervo auditado e seus aliases, resolvido antes de abrir o banco (B3-03); a bateria confere existência, tamanho e sha256 dos blobs das capturas, e `--sem-blobs` deixa o resultado `parcial` (saída 2) (B3-04).

### Fontes

- TJDFT: texto integral pela API pública com `retornaInteiroTeor: true` (decisão 0046). Acórdãos passam a trazer a íntegra quando o campo vem preenchido; a regra do fecho decisório vale também para acórdãos.
- TJDFT: a íntegra exige o número CNJ do registro isolado e igual, de 20 dígitos, não substring (B3-06).
- TJDFT: data em `termosAcessorios` não é enviada, porque não há fixture da forma aceita (decisão 0053).
- Filtros de data propagados (decisão 0053): TJDFT filtra localmente, TJSP usa `dt_inicio`/`dt_fim`, STJ filtra em SQL. Cada conector declara em `filtros` o que aplica (`remoto` ou `local`); a resposta traz `filtros_nao_aplicados`.
- Comunica CNJ: não sondado nesta versão; conector previsto para a 1.4.0 (decisão 0047).
- Cobertura do STJ continua limitada ao que é adquirido: íntegras do STJ não estão implementadas (`docs/FONTES.md`).
- Auditoria final, rodada 4 (decisão 0059): o progresso de resposta vale para toda a cadeia de redirecionamentos (F-06, `saltos` na evidência); a semente tem guarda única por chave de requisição em todos os caminhos (F-08); `fontes_consultadas` acompanha as saídas de erro, com `categoria: "regressao"` para erro de programação (F-09); a confirmação CNJ reaproveita a resposta capturada e interrompe o TJSP diante de `Unavailable` (F-10).
- Auditoria final, rodada 5 (decisões 0045 e 0059, emendas FIX9): a classificação da falha de transporte é única (`_classificar` sobre `_EstadoChamada` por chamada lógica): qualquer status ou byte recebido em qualquer salto, inclusive em falha de DNS, validação ou prazo de salto posterior, é `resposta_inesperada`, sem repetição (F-06); erro de leitura ao examinar desafio propaga como `RespostaInvalida` em vez de virar "sem marcador" (F-13); falha de DNS é `fonte_fora`, não política. A semente deduplica a requisição pela identidade efetiva (método + URL normalizada + corpo) em todos os caminhos e não consulta de novo a fonte que desafiou ou recusou (F-08, F-11); os itens de uma ata do CVM Colegiado compartilham uma captura. README com instruções da 1.3.0 e a exigência de attestation (F-12).
- Auditoria final, rodada 6 (decisão 0059, emenda FIX10): a guarda usa a canonicalização de URL do transporte (`identidade_requisicao`: host sem ponto final, porta padrão, `%7E`, fragmento) (F-08); o bloqueio por fonte vale para o host de cada salto que desafiou ou recusou e o transporte consulta a guarda antes de cada salto (F-11); a amostra do corpo de erro é lida em laço até 64 KiB, com marcador entre blocos e framing validado (F-13); o indexador propaga sempre `Unavailable` e a pesquisa textual roda sob guarda por pesquisa, declarando a categoria em `cobertura[].indisponivel` e saindo de `ok` (F-14). README com a regra do `snapshot install` da decisão 0051 (F-12).
- Auditoria final, rodada 7 (decisão 0059, emenda FIX11): framing validado por função única em toda resposta, qualquer status, com leitura chunked estrita (F-13); a guarda registra o desfecho final do conector, depois da reclassificação do Planalto (F-11); a captura guardada é revalidada contra a política da chamada atual (host, caminho, MIME, `max_bytes`, redirecionamentos, desafio) antes de ser entregue (F-16).
- Fallback entre fontes (decisão 0058, revista): na mesma fonte só ausência explícita autoriza a requisição seguinte (F-05, F-07); entre fontes oficiais distintas (Planalto → Senado, TJSP → DataJud) qualquer `Unavailable` permite a próxima, com a indisponibilidade das anteriores em `fontes_consultadas` (aditivo, experimental) e proveniência da fonte que respondeu. Cada fonte é consultada uma vez; erro não-`Unavailable` interrompe. No CNJ, a confirmação pelo DataJud vale como confirmação do processo, nunca como texto do TJSP.
- Captura legada sem cabeçalho (decisão 0065 e emenda, FIX19/FIX19b): captura da 1.2.0 sem Content-Type é relida só dos bytes (`legado_sem_cabecalho`), com a decisão registrada no derivado (migração 015); `DERIVED_VERSION` 5 e `compativel` exige decisão registrada para toda captura reprocessável. Emenda: captura legada sem declaração nos bytes e inválida em UTF-8 admite uma codificação alternativa por fonte (`CODIFICACAO_LEGADA_POR_FONTE = {"planalto": "windows-1252"}`) só se o modelo relido for idêntico ao persistido (hash canônico de dispositivos, textos e rótulos); `legado_padrao_da_fonte_conferido`, com os dois hashes em `parsed_document.interpretacao_conferencia` (migração 016). Divergência ou ausência de modelo anterior: `interpretacao_indisponivel`. O relatório por fonte separa `reprocessadas_legadas_conferidas`; `proveniencia.interpretacao` (experimental) distingue os dois valores.
- Decisão de interpretação obrigatória com ou sem Content-Type (decisão 0066, FIX20/F-26): recibo com Content-Type e decisão nula torna os derivados incompatíveis; `indexar_obra` e `persist_parsed_document` recusam gravar modelo de fonte reprocessável sem decisão (`Unavailable("interpretacao_indisponivel")`, nada gravado); a decisão da releitura legada é gravada na mesma transação do modelo.

### Pesquisa e MCP

- `listar_fontes`: capacidade, recorte do acervo instalado e tipos de documento (decisão 0056).
- Instruções do servidor MCP com fluxo em quatro passos e descrições por ferramenta, com estados possíveis e recorte; testes do texto exposto (decisão 0056).
- Bloco `cobertura` em `pesquisar_jurisprudencia`, por tribunal, com truncamento remoto. `CandidateList.total` é `int | None` e `total_exato` declara se o total é exato, cota inferior ou desconhecido (decisão 0055).

### Saúde das fontes

- Os testes live gravam `saude-fontes.json` ao fim da sessão: `commit`, `inicio`, `fim`, `completa` e, por fonte, `estado` (`ok`, `unavailable`, `regressao`, `not_run`), `categoria`, `motivo` e testes (decisão 0054).
- Desafio ambiental ou fonte fora, com evidência, vira xfail; regressão e recusa ao identificado seguem como falha.
- O workflow semanal `saude-das-fontes` não mascara o resultado. A issue viva guarda `run_id` e início; execução posterior não grava sobre a anterior (B2-07, B2-08).

### Transporte

- User-Agent identificado em todos os conectores, sem exceção (decisão 0048): `freoa-verifica/<versão> (+https://github.com/rickfreoa/freoa-verifica)`, de fonte única. A string de navegador da 1.2.0 e o modo `navegador_1_2_0` foram removidos.
- Planalto: falha de transporte anterior a qualquer resposta vira `unavailable(recusa_identificado_planalto)`, categoria `recusa_identificado`, sem nova tentativa com outro UA. Respostas HTTP (5xx etc.) seguem a classificação geral.
- Timeout depois do status ou do primeiro byte do corpo é `resposta_inesperada`, não `fonte_fora` (B3-01). Falha de protocolo com resposta recebida (tipo inválido, framing, tamanho acima do limite) segue o mesmo caminho (decisão 0045, emenda FIX1). Prazo vencido depois do status 200 é `RespostaInvalida` (B3-01).
- `detect_challenge` não infere desafio por 202 com corpo vazio sem cabeçalho de borda ou assinatura (A11).

### Distribuição e CI

- Dependências de CI e de build vêm de locks com hashes (`requirements/ci.lock`, `build.lock`, `lint.lock`), instaladas com `--require-hashes`; a wheel entra com `--no-deps`. `scripts/atualizar_lock.{sh,ps1}` regeram os locks (decisão 0050).
- Matriz de testes em Python 3.11 a 3.14, em Ubuntu e Windows. Testes que leem o checkout são marcados `repositorio`. Ruff com baseline e catraca.
- `release.yml` cria a release como rascunho e não publica na PyPI; `pypi.yml` roda depois da publicação (decisão 0050).
- Instalador Windows: `-Versao` com padrão `1.3.0`; attestation obrigatória. `gh` ausente ou verificação falha aborta a instalação. `-SemAttestation` é explícito e grava `attestation_verificada: false`. Sucesso grava `instalacao.json` com versão, `sha256_wheel`, digest do snapshot e attestation (decisão 0051).
- `fv snapshot install` sem `--arquivo` consulta só a release `v<versão>`. Release ausente, rascunho ou sem o asset da versão falha com motivo explícito, sem busca em releases anteriores (decisão 0051).

### Mudanças incompatíveis e perdas declaradas

- Motivos de indisponibilidade: `desafio_http_403` passa a `http_403` (e `http_401` é novo); `desafio_corpo_vazio` passa a `corpo_vazio`. `desafio_<tipo>` fica só para assinatura identificada (decisão 0045).
- `CandidateList.total` desconhecido sai como `null`, não como o número de itens lidos (decisão 0055).
- **Planalto ao vivo indisponível:** o Planalto encerra a conexão do cliente identificado sem responder (decisão 0048). A atualização ao vivo da legislação federal fica indisponível até o Planalto aceitar o cliente identificado; a captura federal ao vivo passa ao Senado, que aceita o cliente identificado, com a recusa do Planalto declarada em `fontes_consultadas` (decisão 0058). O acervo instalado não foi alterado e continua atendendo consultas sem rede.
- Release passa a rascunho até a auditoria dos bytes publicados; a publicação na PyPI só ocorre depois da publicação da release (decisão 0050).
- Instalador exige attestation; a instalação sem verificação só ocorre com `-SemAttestation` explícito (decisão 0051).

## 1.2.0 (19/10/2026)

Responde à avaliação externa de 18/10/2026 (achados A1–A12; plano em `docs/PLANO-1.2.0.md`).

- A descrição da prova corresponde ao documento entregue (decisão 0038). `obter_decisao` nunca entrega outro documento sob o rótulo da parte pedida (`parte_indisponivel`, `parte_solicitada`, `parte_entregue`, `partes_disponiveis`); identificador oficial repetido em tribunais distintos é `ambiguous` e aceita `tribunal`; ausência no banco é `nao_encontrado_no_acervo` com `escopo: acervo_local`, nunca `inexistente`. Espécie declarada pela fonte prevalece (monocrática nunca rotulada como acórdão, inclusive no filtro `autoridade_min`); inteiro teor só por declaração do perfil, não por comprimento. `DERIVED_VERSION` 4: a reconstrução recalcula a autoridade gravada (Colegiado da CVM estava em D; passa a E) e tira o falso inteiro teor de súmulas.
- Conector TJDFT sobre a API pública oficial de jurisprudência (decisão 0041): ementa capturada de acórdãos; texto integral de decisões monocráticas e da presidência só quando traz o cabeçalho do mesmo processo; segredo de justiça descartado; semente temática societária.
- Parsers em processo isolado com limites em todos os perfis (decisão 0042): Planalto e BCB também passam pelo filho; Job Object no Windows (memória, CPU, sem descendentes), `RLIMIT` no POSIX, tetos de entrada e saída, grupo de processos próprio, `-P`; falha ao instalar limites é quarentena. Rede, sistema de arquivos e privilégios do filho não são contidos: serviço remoto exige contêiner (SECURITY.md).
- Snapshot vinculado ao pacote (decisão 0042): `data/snapshots-oficiais.json`; fora da lista só com `--aceitar-nao-vinculado`, e o acervo fica `vinculado: false` de forma permanente (`fv snapshot info`, `fv doctor`); `latest` escolhe o snapshot vinculado. `fv snapshot install` sai com código 1 em recusa.
- Reconhecimento de consultas (decisão 0043): número citado com UF acha registro sem UF (e declara `uf_citada_nao_conferida`); classe comparada sem acento ("Sumula" casa "Súmula"); número CNJ isolado devolve só o próprio processo, com dígito verificador conferido e consulta à API oficial do TJDFT; "<norma> art. N" sem vírgula, na citação avulsa, é exato; `verificar_citacao` de súmula, julgado ou CNJ usa a confirmação do acervo (antes, `not_found`).
- Busca temática: sigla de tribunal solta na consulta vira filtro (fora de aspas); raridade do termo (IDF) ordena a complementação OR; termos na ementa pesam mais que termos espalhados no inteiro teor; TJDFT pedido explicitamente é consultado ao vivo, com locuções jurídicas entre aspas (`locucoes-1`); resultado sem ementa mostra `trecho_inteiro_teor` em torno do termo, nunca sob o rótulo `ementa`.
- Conjunto-ouro independente de 42 casos (`docs/auditoria/comparativo-120/`): dentro do acervo, 34/35; não temáticos 28/28; resultados temáticos úteis 33/35; nenhuma confirmação indevida. Comparações com outras ferramentas ficam só no artefato de bench, nunca neste histórico.
- Cobertura do STJ declara só o que é adquirido (íntegras não implementadas). README e FONTES descrevem só o estado atual.
- Instalador Windows interrompe na etapa que falhar e só declara sucesso após conferir versão, acervo vinculado e `fv doctor`; verifica a attestation do wheel e do lock com `gh` (workflow de release, tag e runners hospedados) e registra quando não pôde verificar. Release: permissões mínimas na suíte, escrita só no build, tag conferida contra a versão, lock e `SHA256SUMS` atestados.
- Atualização sem limpar checkpoint (decisão 0039): recursos mensais do STJ são revalidados (dois meses mais recentes e capturas com mais de 30 dias; metadado CKAN alterado invalida o checkpoint), `fv doctor` informa `stj_atualizacao`; súmulas e SV do STF são recapturadas após 30 dias.
- REST e MCP HTTP sem token validam `Host` (127.0.0.1, localhost, [::1]) e `Origin` com parsing estrito; `Origin` externo é recusado também com token, salvo `FV_API_ORIGENS` (decisão 0040). Cliente local que envie outro `Host` (proxy, túnel) precisa usar token.
- Registro minimizado por padrão (decisão 0040): `sem_conteudo` passa a ser o padrão (`completo` só com `--registro-completo`/`FV_REGISTRO=completo`); hashes de entrada viram HMAC-SHA256 com segredo por home (`registro.key`, prefixo `hmac1:`); `fv runs purgar --apagar-original`. Execuções antigas gravadas em `completo` ficam até a purga.
- Correções da auditoria da decisão 0040: trava de home entre processos (purga, instalação de snapshot e reconstrução recusam com `HOME_EM_USO_POR_OUTRO_PROCESSO` se outro processo usa o home; checkpoint WAL ocupado também recusa); `access_log` do uvicorn desligado (citação na query string); `FV_API_ORIGENS` normalizada e validada (não é CORS); token não-ASCII responde 401; MCP HTTP e REST aceitam os mesmos `Host`; `registro.key` com cache, criação atômica e `CHAVE_REGISTRO_AUSENTE` em vez de regeneração silenciosa; `--apagar-original` grava o registro antes de apagar e devolve `apagados`/`falhas`; `X-Forwarded-For`/`Forwarded` conferidos em `fronteira.validar`.

## 1.1.0 (18/10/2026)

- Texto coletado é dado, nunca instrução (sanitização de saída): o envelope `DOCUMENTO OFICIAL` é sempre aplicado e os delimitadores que apareçam dentro do próprio documento são neutralizados (antes, um documento que contivesse o delimitador de abertura saía sem envelope e podia "fechá-lo"); toda resposta MCP e REST passa por triagem de padrões de prompt injection (portados do `freoa-document-sanitizer` do FREOA) e de caracteres invisíveis/bidi, sinalizados em `alertas_conteudo` sem alterar o texto oficial. Token REST comparado em tempo constante.
- PDFs de decisões do STF e do TJSP passam a ser lidos no processo isolado (antes, no processo do servidor); falha, excesso ou timeout viram `unavailable(pdf_nao_processado)`, nunca texto vazio.
- Normas da CVM em PDF ganham dispositivos endereçáveis (`cvm-pdf-2`): cabeçalho e rodapé saem por geometria e repetição (só o bloco contíguo a partir da borda da página), sumário é descartado, as notas "• ... com redação dada / incluído / revogado pela Resolução CVM nº X" viram anotações do dispositivo (redação vigente, anterior e revogação), e o texto que outra norma "passa a vigorar com a seguinte redação" até "(N.R.)" fica como citação. Dispositivo junto a margem descartada fica unknown/MARGEM_ADJACENTE; duplicidades remanescentes ficam `ambiguous`, sem `verified`. Issue `ESTRUTURA_INFERIDA_PDF`. Na Resolução CVM 175 (parte geral): 143 artigos, 801 dispositivos, 6 ambíguos.
- Data de efeito declarada pelo BCB (decisão 0035): entrada única "Revogação total a partir de D/M/AAAA" em `Atualizacoes` vira `data_efeito`; antes dela, o ato responde vigente com `REVOGACAO_POSTERIOR`; depois, `OBRA_REVOGADA_NA_FONTE`. Sem data declarada, registra-se só o ato revogador e a data continua desconhecida.
- Situação cadastral: falha de transporte na releitura não apaga leitura autêntica anterior (ela envelhece sozinha em 30 dias); `ressincronizar` informa `falhas_com_leitura_preservada`. Ritmo do BCB reduzido a 0,2 req/s por host (`FV_RATE_LIMIT_BCB`).
- Jurisprudência (decisão 0036): `fv sync` ingere os precedentes qualificados do STJ (Tema e IAC, autoridade B) e as súmulas e súmulas vinculantes do STF (portal oficial, autoridade A), com situação estruturada; precedente cancelado ou superado sai com `PRECEDENTE_NAO_VIGENTE_NA_FONTE`. Semente STJ ampliada a sete órgãos não criminais e 24 meses.
- `fv bench`: o caso pode declarar `data`; toda dimensão declarada em `expectativa` é confrontada sem apagar as obrigações das demais; indisponibilidade só conta como acerto quando esperada na própria dimensão.
- Publicação no PyPI por Trusted Publishing preparada no workflow de release (desligada até o cadastro do publicador e `PYPI_PUBLICAR=true`).

## 1.0.3 (18/10/2026)

- Monotonia estrutural (decisão 0034): captura de texto compilado que perde dispositivos do modelo canônico não é promovida (`PERDA_ESTRUTURAL` em `divergentes` de reprocessar, reconstruir e instalar snapshot); `pode_negar` não nega caminho de captura canônica anterior (`ESTRUTURA_DIVERGENTE_ENTRE_CAPTURAS`).
- ADCT com escopo próprio (`adct/artN`) no parser do Planalto (`parser_version` 1.2.3), sentinela `SCOPE_COLLISION` contra substituição entre escopos e extração de "art. N do ADCT" (decisão 0022).
- Negativa de dispositivo exige estrutura (decisão 0023): `pode_negar` único em todos os consumidores; obra não capturada é `COBERTURA`, documento cortado, em quarentena ou sem dispositivos estruturados (PDF da CVM) é `unknown` com motivo, nunca `inexistente`. "caput" usa a resolução canônica.
- Histórico ausente (decisão 0024): data sem redação selecionada não confronta nem devolve a redação atual como se fosse da data (`HISTORICO_ANTERIOR_AUSENTE`; `texto=null` e `texto_atual` rotulado); `redacoes_anteriores` exclui a vigente; `redacao_anterior_ausente_na_fonte`.
- `verificar_texto` lista remissões anafóricas como `referencia_nao_resolvida` e informa `total_detectado`, `total_processado` e `truncado` acima de 200 citações.
- Recibo final (decisão 0027): o recibo é gravado depois de todos os rebaixamentos e coincide com a resposta; `verificar_citacao` aplica o bloqueio de confiança de extração (corrige "Lei 6.404/1976: art. 117 do contrato" verified).
- Data do ato alterador extraída da epígrafe já capturada quando o Senado não fornece a data; só preenche a data completa, nunca inventa, e data inválida fica sem valor (M8).
- Coluna `rubrica` no índice FTS de redações (migração 006, preserva as linhas existentes); o parser do Planalto captura a rubrica (linha centrada antes do "Art.") em `Provision.rubrica` e ela alimenta a coluna: "dever de lealdade" acha o art. 155 da LSA. Modelos persistidos sem o campo continuam carregando (M11).
- Rótulos CVM com mojibake (UTF-8 lido como latin-1) são corrigidos ao gravar e ao instalar snapshot, só quando a reversão é UTF-8 válido e reduz caracteres suspeitos (M11).
- Situação da obra (C2, decisão 0021): tabela `work_status` alimentada pela página do ato CVM (sempre capturada) e pelos campos `Revogado`/`Cancelado` do BCB/CMN. Ato revogado ou cancelado deixa de sair `vigente_na_fonte` (`OBRA_REVOGADA_NA_FONTE`, inclusive em citação só da obra); data passada sem `data_efeito` é `unknown REVOGACAO_DATA_DESCONHECIDA`; revogação futura preserva a análise e marca `REVOGACAO_POSTERIOR`; situação ilegível ou com mais de 30 dias nunca é vigente. A página do ato CVM deixou de presumir vigência. `Verifica.ressincronizar_situacao()` relê o acervo.
- Busca CVM: decodificação UTF-8 correta (consultas acentuadas), sem exigir a frase literal, `unavailable` quando a fonte informa total > 0 e nada é lido, um item por ato (anexos duplicados descartados) e espécie acompanhando o número ("Instrução CVM 358"). Busca CVM/BCB informa `truncado` pelo total da fonte.
- BCB/CMN: "Resolução CMN 4.966" na consulta aciona o lookup exato por número.
- `fv acervo ressincronizar-situacao` relê a situação dos atos CVM/BCB/CMN. Conectores devolvem `CandidateList` com `total` e `truncado` reais (A9); `buscar_normas_*` e `buscar_legislacao` os repassam. Migrações em sequência: 006 rubrica, 007 `work_status`, 008 `fts_staging`.
- PDF da CVM roda em processo isolado com limites de tempo, memória, páginas e texto (decisão 0029).
- Busca (frente F-D, decisão 0025): consulta que é só classe e número (`REsp 2.210.785`, `Recurso Especial nº ...`) faz lookup exato no acervo; achado traz evidência, incidentes do mesmo processo vão em `relacionados` e ausência devolve `nao_confirmado_no_acervo` com a cobertura (tribunais, órgãos, período), sem outros processos.
- Candidatos de legislação indexados ao vivo ficam em `fts_staging` (migração 008), fora do FTS canônico; só a busca que consulta fontes ao vivo os vê, marcados `candidato_ao_vivo`.
- Fontes não consultadas (offline, limite atingido, sem busca textual como o Planalto) aparecem como `nao_consultada`; `truncado` e `total` por fonte são propagados quando o conector os informa.
- Filtro `fonte` da busca local de legislação é aplicado antes do limite.
- Ranking: MATCH de decisões restrito a ementa e inteiro teor, bm25 ponderado (ementa 5, inteiro teor 1), `pertinencia` e `correspondencia` em cada item, corte de dois terços dos termos e OR completando AND escasso (substitui "OR só com AND vazio" da 0010).
- Tesauro jurídico `tesauro-1` (20 pares determinísticos, `freoa_verifica/data/tesauro-1.json`) expande a consulta por OR; a versão e as expansões saem na resposta.
- Fronteiras remotas (decisão 0026): modo local/remoto explícito na API REST e no MCP HTTP; token obrigatório fora de loopback, verificado em toda requisição, inclusive ao carregar a fábrica ASGI diretamente.
- Validação de entrada compartilhada na fachada (tipos e tetos), corpo HTTP limitado antes da leitura integral, semáforo para operações caras; entrada inválida devolve 422, excesso de corpo 413, sobrecarga 503.
- Âncora textual: o intervalo devolvido é validado contra o trecho casado; sem prova, a âncora é recusada em vez de apontar caracteres errados (NFC, múltiplas composições).
- Conexões SQLite com dono registrado, fechamento coordenado e falhas registradas em log; a instalação de snapshot e a purga esperam as operações ativas.
- MCP: um serviço por home no mesmo processo.
- Política de registro `sem_conteudo` (`--sem-registro`) e `fv runs purgar --antes DATA` (decisão 0030).
- Snapshot publica identificadores das obras e das decisões e `derived_version`; `fv doctor`, o MCP e a API avisam `acervo_incompleto` quando o home está abaixo do manifesto instalado ou do mínimo embutido.
- Release só publica após a suíte completa no mesmo commit, sem substituição de assets, com `requirements-lock.txt` anexado. Actions fixadas por SHA de commit (tag em comentário).

- Derivados versionados (C6, decisão 0028): `DERIVED_VERSION` em `meta` (migração 009); home de versão anterior responde `indisponivel/ACERVO_DESATUALIZADO`; `fv acervo reconstruir [--com-situacao]` refaz modelo, dispositivos, redações e FTS numa cópia e troca o banco atomicamente; a instalação de snapshot com derivados mais novos substitui os modelos locais; o manifesto leva a `derived_version` real. Dispositivos novos de um modelo reprocessado passam a ser gravados e os antigos removidos.

- Purga de execuções em ordem segura (banco novo gravado em disco, original movido, novo instalado) com recuperação automática de troca interrompida (decisão 0030).

- Normas de série única citadas sem ano ("Resolução CMN 4.966", "Resolução BCB 428", "Resolução CVM 80", "Instrução CVM 358") são tratadas como exatas quando o acervo tem exatamente uma obra com o número; com zero ou mais de uma, ou para lei sem ano, seguem exigindo conferência (decisão 0031).

## 1.0.2

- Extração de citações em duas camadas: regras estruturais (numeração decimal de cláusulas, siglas coladas a números, pertença a instrumentos particulares, fronteiras de arquivo e de campo técnico) e confiança explícita `exata`/`provavel`. Em `verificar_texto`, citações `provavel` recebem `requer_conferencia`; só `exata` recebe `encontrada` ou `inexistente`. Nos oito corpora adversariais independentes (779 frases), falsos definitivos caíram de 250 para 0 e o recall subiu de 70,9% para 93,7%.
- Associação de dispositivo posterior exige vírgula ou travessão na mesma oração e rejeita dispositivos de instrumentos particulares; reconhece `Instr. CVM`, `Inst. CVM` e `IN CVM`.
- Corpus literal de 80 frases e controles de fronteira sintática cobrem as regressões de identidade.
- Staging de snapshots fica no diretório de dados, configurável por `FV_STAGING_DIR`, com testes isolados em `tmp_path`.
- Extração em prosa preserva o ponto de aliases como `Lei das S.A.`, aceita quebras de linha e dispositivos abreviados com `inc.` e `al.`.
- Artigos e preposições anteriores à norma não são tratados como alíneas isoladas; dispositivos após a norma, separados por vírgula, são associados corretamente.
- Trechos entre aspas após abreviações são confrontados, e listas de artigos verificam cada dispositivo extraído.
- Corpus independente de 118 frases sintéticas cobre pontuação, abreviações, listas, remissões não resolvidas e controles negativos.
- Instalação de snapshot mantém a seleção da última release que contenha esse asset, mesmo quando releases posteriores só distribuam o pacote.

- `FV_READ_ONLY=1` permite verificar normas no acervo instalado sem gravações no banco ou captura sob demanda.

## 1.0.1

- Pesquisa primeiro no acervo instalado de decisões de todos os tribunais, com FTS reconstruído na exportação/instalação, ranking bm25, desempate por autoridade/data e filtros SQL antes da paginação.

- Instalação de snapshots com download em fluxo, publicação atômica do arquivo e conferência de SHA-256 antes da extração; seleção da release mais recente com snapshot.
- `verificar_texto` preserva `formato_invalido` e exige evidência de negativa oficial para informar `inexistente`.

## 1.0.0

Primeira versão pública.

- Verificação de citações em quatro dimensões (identidade, texto, tempo, suporte), com evidência reproduzível: URL oficial, data de captura, SHA-256, caminho do dispositivo e trecho.
- Legislação federal (Planalto, com datas dos atos alteradores via Senado), normas da CVM (consolidados oficiais com redações anteriores e notas datadas) e do CMN/BCB.
- Jurisprudência e decisões administrativas: STJ (dados abertos), STF (portal de processos, decisões e Repercussão Geral), TJSP, TCU, Colegiado da CVM; metadados processuais pelo DataJud.
- `verificar_texto`: extrai todas as citações de um texto e informa, uma a uma, se existem.
- Motor temporal por eventos, com estados `verified`, `vigente_na_fonte`, `unknown`, `revogado`, `nao_existia` e `ambiguous`.
- Servidor MCP (stdio e streamable HTTP), CLI `fv` e API REST.
- Corpus semente distribuído como snapshot verificável.
