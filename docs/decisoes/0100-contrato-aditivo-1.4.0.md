# 0100 - Contrato aditivo da 1.4.0: identificador LexML, vigência tipada e três ferramentas novas

Status: aprovada. Decisor: Fable (por delegação do titular), 05/12/2026. Cumpre a R3 e a condição D4 do desenho da
1.4.0 final (`docs/superpowers/specs/2026-12-04-1.4.0-final-design.md`, seções 10 e 11) e abre a trilha única de
`service.py` (Tasks 2.3, 5.1, 5.6, 5.7, 5.2, 5.3, 5.4 e 5.5 do plano). Continua a 0091, a 0094, a 0102 e a 0103: na
dúvida, a ferramenta não confirma.

## Problema

A 1.4.0 final precisa entregar ao agente o que hoje ele busca em outra fonte: identificador estável de dispositivo,
estrutura da obra, alterações, remissões e uma vigência que não confunda silêncio com afirmação. Tudo isso toca o
contrato público (`docs/CONTRATO.md`, versão 1, congelado em `tests/contrato/esperado/` sobre a 1.2.0), consumido
pelo plugin Freoa por Python, MCP e REST. Sem um registro único, cada task da trilha decidiria nome, tipo e estado
por conta própria, e o consumidor antigo descobriria a mudança quebrando.

Três riscos são de mérito, não de forma:

1. **Inciso sem caput.** `art. 5º, inciso II` em artigo que tem parágrafos pode ter sido escrito por quem pensava no
   inciso II de um parágrafo. A leitura gramatical é o caput, mas confirmar o caput com o texto de outro dispositivo
   é o `verified` indevido que o projeto existe para impedir.
2. **Vigência por silêncio.** O campo atual `vigencia.status: vigente_na_fonte` descreve texto não riscado na página
   consolidada. Quem lê "vigente" entende mais do que a fonte disse (antimeta do desenho, seção 2).
3. **Lei alteradora.** As Leis 10.303/2001 e 11.638/2007 têm disposições autônomas que não entram na Lei 6.404
   (correção C1 do titular). Tratá-las só como delta do texto alterado esconde direito vigente.

## Decisão

Decisor: Fable (por delegação do titular), 05/12/2026.

### 1. Regra geral

1. **Só aditivo.** Esta decisão autoriza campos novos, ferramentas novas e parâmetros opcionais novos, nos termos da
   regra 1 de `docs/CONTRATO.md`. `CONTRATO_VERSAO` continua `"1"`. Nenhum campo existente muda de nome, tipo,
   nulidade ou significado; nenhum estado é retirado.
2. **Alteração de campo existente exige decisão própria**, com o ciclo `deprecated` do contrato. Em especial,
   `vigencia` e `temporal` não são tocados nem depreciados aqui.
3. **Consumidor antigo não quebra.** `tests/contrato/test_contrato.py` e `test_contrato_c8.py` continuam passando
   sem regravar arquivo de `tests/contrato/esperado/` e sem isenção nova para campo que já existia. Regravar
   arquivo congelado ou isentar campo antigo para acomodar esta trilha é bloqueador de auditoria.
4. **Estágio.** O que esta decisão cria entra como `experimental` (lista `EXPERIMENTAL` de
   `freoa_verifica/contrato.py`) e passa a `stable` na release 1.4.0 final (Task 9.6), por ato do supervisor, se
   cumulativamente: auditoria D5 sem bloqueador em cada task da trilha, Porta L aprovada (Task 9.4) e revisão
   adversarial das saídas MCP (C2) sem achado confirmado em aberto. A promoção documenta os campos em
   `docs/CONTRATO.md` e os retira de `EXPERIMENTAL`; não pede decisão nova. Enquanto `experimental`, mudança de
   forma entra como emenda nesta decisão, no mesmo PR.
5. **As regras de mérito não são experimentais.** Os itens 3 (D4), 4 (vigência) e 6.3 (C1) valem desde o primeiro
   commit da trilha, qualquer que seja o estágio do campo.
6. **Documento e provas.** Cada task atualiza `docs/CONTRATO.md` no PR em que entrega o campo ou a ferramenta e
   fixa a forma em `tests/contrato/test_0100_*.py`. Campo novo em fachada existente é exercitado nos três
   adaptadores. Ferramenta nova entra nas listas que enumeram ferramentas (`tests/test_p2_mcp_instrucoes.py`,
   `tests/test_assistida_0089_fronteiras.py`, `_CARAS` de `service.py`): acrescentar nome e prova a essas listas
   é o que elas pedem, não enfraquecimento de asserção.
7. **Adaptadores.** As três ferramentas novas saem por Python e MCP. Rota REST não é exigida na 1.4.0; se vier,
   devolve o mesmo JSON da fachada e é aditiva, sem decisão nova. O mapa de adaptadores do contrato registra a
   ausência.
8. **Nada aqui cria `verified`.** Identificador, estrutura, lista de alterações, remissão e vigência tipada são
   navegação e metadado. `verified` continua exigindo captura oficial, hash, âncora e confronto (regra 1 do
   AGENTS.md); normas.leg.br e Senado nunca o sustentam.

### 2. Identificador LexML (Tasks 2.2 e 2.3)

1. **O caminho interno não muda** (`art5.inc36`, `art5.par1.inc2`, `art2.parunico`, `art3-A.par1`). Não há migração
   de banco. `caminho` e `path` continuam sendo o que são.
2. **Campos novos de saída**, em toda resposta que devolve um dispositivo resolvido (`obter_dispositivo`, inclusive
   cada item de `subdispositivos[]`; `verificar_citacao`; cada citação de `verificar_texto`; `resolver_citacao`;
   `historico_dispositivo`; itens das ferramentas novas):
   - `id_lexml` (string; `null` só quando o caminho não tem correspondente na tabela do normalizador): o
     identificador LexML do dispositivo, com o caput explícito. Exemplos: `art116` → `art116`; `art5.inc36` →
     `art5_cpt_inc36`; `art5.par1.inc2` → `art5_par1_inc2`; `art2.parunico` → `art2_par1u`; `art254-A` →
     `art254-1`. A tabela normativa é a de `tests/test_lexml_ids.py`, escrita a partir do que
     `parsers.paths.label_to_path` produz, nunca o contrário. Conversão sem ida e volta exata devolve `null`;
     não se aproxima.
   - `urn_lexml` (string ou `null`): URN LexML da obra com o fragmento do dispositivo
     (`urn:lex:br:federal:lei:1976-12-15;6404!art116`). A data vem da obra capturada. Sem data conhecida, ou para
     autoridade cujo mapeamento a Task 2.2 não tenha fixado em teste, é `null`. Nunca se compõe data a partir do
     ano, nem URN por analogia.
3. **Entrada.** `citacao` aceita, além do que já aceita, URN LexML com fragmento; `caminho` aceita caminho interno
   ou ID LexML. Identificador malformado, ou URN com elemento de versão, visão ou forma (`@`, `~`), responde
   `formato_invalido`: ignorar a versão pedida serviria a redação corrente no lugar dela. Para redação em data,
   o parâmetro é `data`. Nenhuma forma de entrada é aceita em silêncio com outro sentido.
4. `id_lexml` e `urn_lexml` identificam; não provam. Não entram em critério de `verified` e não substituem
   `capture_id`, `sha256` e `url`.

### 3. Inciso sem caput em artigo com parágrafos (D4; Tasks 2.2, 2.3 e 5.6)

1. **Presunção declarada.** Entrada que nomeia inciso (ou alínea de inciso) diretamente sob o artigo, sem dizer
   "caput", em artigo que na captura servida tem parágrafo (inclusive parágrafo único), resolve para o inciso do
   caput, e a resposta traz `resolucao_presumida: true`. Vale para citação em texto, ID LexML sem `cpt`
   (`art5_inc3`) e caminho interno (`art5.inc3`). A marca diz como a entrada foi lida; não acusa erro.
2. `resolucao_presumida` é bool e acompanha toda resposta que resolveu um dispositivo a partir da entrada, nas
   fachadas do item 2.2 e no bloco `resolucao` do item 7. É `false` quando o caput veio expresso
   (`art5_cpt_inc3`, "inciso III do caput do art. 5º"), quando o artigo não tem parágrafos e quando a entrada não
   desce a inciso. Acompanha também a resposta negativa obtida sob a presunção, para que se saiba que a negativa
   é a da leitura pelo caput. Entra no recibo das execuções novas; recibos antigos não são reescritos.
3. **`verificar_citacao` com `trecho`.** Aplicada a presunção:
   - o trecho confere com o inciso do caput: segue o confronto normal, `verified` é possível, com
     `resolucao_presumida: true`;
   - o trecho não confere com o inciso do caput (ou esse inciso não existe) e confere com o inciso de mesmo número
     de um ou mais parágrafos do mesmo artigo: `identity.status: "ambiguous"`, `reason_code`
     `INCISO_DO_CAPUT_OU_DE_PARAGRAFO`, **nenhuma dimensão `verified`** (`text` fica `not_assessed`; `temporal`
     não afirma), e `candidatos_dispositivo: [{caminho, id_lexml}]` lista o inciso do caput, se existir, e os dos
     parágrafos que conferem. O confronto é o mesmo de `text` (modo `literal` ou `normalizado`), sem busca
     aproximada e só dentro do artigo citado;
   - o trecho confere com os dois: prevalece o caput, com a marca;
   - o trecho não confere com nenhum: resposta de hoje, com a marca.
4. Nas demais fachadas o mesmo caso sai no estado de ambiguidade que cada uma já publica: `ambigua` na citação de
   `verificar_texto` (que já deriva de `identity.status`). `ambigua` passa a cobrir também mais de um dispositivo
   para a mesma citação, o que amplia o emprego do literal sem lhe mudar o sentido (a ferramenta não escolhe).
5. Esta é a única regra da decisão que troca um resultado existente, e só restringe: o que sairia `verified` na
   identidade com texto divergente passa a `ambiguous`. Apoia-se na regra 3 de `docs/CONTRATO.md` (estado que
   afirma o que a fonte não sustenta não se perpetua por compatibilidade). `ambiguous` já pertence ao conjunto
   fechado de `identity`; `reason_code` é aberto.

### 4. Vigência tipada (Tasks 5.1 e 5.1a)

1. **Campo novo** `vigencia_tipada` (string) em `obter_dispositivo` e `verificar_citacao`, e em cada nó de artigo
   de `obter_estrutura`. Acompanha toda resposta que traz `vigencia` (ou `temporal`); sem dispositivo resolvido,
   sai `nao_informada`. Conjunto fechado de cinco literais:

   | Literal | Quando |
   |---|---|
   | `revogada` | há registro de revogação do dispositivo ou da obra (texto riscado com nota, nota de revogação do cabeçalho, ficha da CVM ou do BCB) |
   | `vigente_segundo_a_fonte` | uma fonte declara expressamente que o ato ou o dispositivo está em vigor; a resposta diz qual |
   | `sem_revogacao_registrada` | a fonte foi lida e não registra revogação, mas também não declara vigência |
   | `nao_informada` | não há evidência utilizável (fonte não lida, captura parcial, motor temporal sem decisão) |
   | `conflitante` | duas capturas oficiais afirmam o contrário uma da outra |

2. **Precedência** de `freoa_verifica.vigencia.combinar`: `conflitante` quando duas fontes oficiais divergem; senão
   `revogada` > `vigente_segundo_a_fonte` > `sem_revogacao_registrada` > `nao_informada`.
3. **`sem_revogacao_registrada` não é `vigente_segundo_a_fonte`.** Ausência de marca, texto não riscado e a fórmula
   "não consta revogação expressa" são ausência de registro. Só declaração positiva da fonte produz
   `vigente_segundo_a_fonte`, e cada mapeamento de declaração positiva é fixado em teste com captura real da fonte.
4. **Oficial e derivada.** "Oficial", para o `conflitante`, é a fonte capaz de sustentar `verified` (Planalto, CVM,
   BCB). normas.leg.br e o catálogo do Senado são derivadas: quando divergem da oficial, a oficial prevalece e a
   resposta traz o aviso `divergencia_fonte_derivada` em `avisos_vigencia` (array de string, conjunto aberto,
   presente só quando há aviso). Revogação registrada só em fonte derivada sai `revogada` com o aviso
   `revogacao_so_em_fonte_derivada`: a precedência não deixa o silêncio da oficial virar vigência.
5. **Nunca afirma mais do que o motor temporal.** Se `vigencia.status` (ou `temporal.status`) da mesma resposta é
   `revogado`, a tipada é `revogada` ou `conflitante`. Se é `unknown`, `unavailable`, `ambiguous`, `nao_existia`
   ou `not_assessed`, a tipada não é `vigente_segundo_a_fonte` nem `sem_revogacao_registrada`. A tipada descreve a
   data de referência da resposta (`data`, se informada; senão a da captura).
6. **Convivência.** `vigencia.status: vigente_na_fonte` continua saindo como hoje, e a mesma resposta pode trazer
   `vigencia_tipada: sem_revogacao_registrada`. Não é contradição: o campo antigo descreve o texto consolidado; o
   novo, o que a fonte declara. Consumidor novo usa o novo. Depreciar o antigo é assunto de decisão própria.
7. `vigencia_tipada` é o que a fonte registra, não juízo de vigência jurídica, e não é dimensão de `verified`.

### 5. Efeito observável da Task 5.7 (apelidos de uso corrente, decisão 0103)

1. Quando a Task 5.7 ligar o opt-in da 0103, `resolver_citacao`, `verificar_citacao` e `verificar_texto` passam a
   reconhecer os apelidos da tabela `_CODIGOS_E_LEIS` (`art. 4º do ECA`, `art. 121 do Código Penal`), que hoje
   respondem `CITACAO_NAO_RECONHECIDA`. A forma das respostas não muda.
2. `flags` da citação parseada (`citation.flags`, `parseada.flags`) é conjunto aberto e ganha
   `apelido_novo_nao_confirma` e `nome_tambem_designou_codigo_anterior`, ao lado de `citacao_composta` e
   `inciso_nao_canonico` (0102). Citação com essas marcas sai `provavel` e leva a
   `ASSOCIACAO_REQUER_CONFERENCIA`, nunca a `verified`.
3. Em `verificar_texto`, `total_detectado` soma as duas passadas (a de sempre e a dos apelidos). Texto sem citação
   por apelido novo tem resposta idêntica à de hoje, inclusive na ordem.
4. `Citation.apelido_novo` continua interno: fora de resposta, recibo e hash (0103, item 7).
5. **Pré-condições bloqueantes**, sem as quais nenhuma fachada liga o opt-in: issue #76 fechada (`_cite` e `_path`
   internos de `verificar_citacao` vinculados à referência efetivamente verificada, com as regressões da decisão
   do Fable em `docs/auditoria/1.4.0/final/0.2-pr69a.md`) e as 14 epígrafes de `_CODIGOS_E_LEIS` conferidas por
   captura oficial da própria obra, com hash e registro; linha divergente é corrigida ou retirada antes; não se
   liga em parte. A 5.7 executa o contrato por MCP e REST e demonstra ou afasta a exposição do `_cite` por esses
   adaptadores.
6. Cumpridas as pré-condições, a 5.7 não pede outra decisão para o efeito descrito aqui. Apelido novo na tabela
   pede.

### 6. Ferramentas novas (Tasks 5.2, 5.3 e 5.4)

Estados, datas, voláteis e delimitadores seguem `docs/CONTRATO.md`. Falha de fonte é `indisponivel` com `motivo`,
nunca lista vazia. Lista vazia com `status` positivo só afirma o que o acervo capturado contém.

1. **`obter_estrutura(citacao: str | None = None, work_id: str | None = None, data: str | None = None)`** →
   `{status, obra: object, arvore: [No], capture_id: string}`.
   - `status`: `encontrada`, `parcial`, `indisponivel`, `inexistente` (mais `ambigua` e `formato_invalido` da
     resolução da obra, como em `resolver_citacao`). `parcial` é a obra sem captura integral: devolve o que há e
     não sugere que o resto não exista.
   - `No`: `{tipo, rotulo, caminho, id_lexml, vigencia_tipada, filhos}`. Agrupador (parte, livro, título,
     capítulo, seção) tem `caminho`, `id_lexml` e `vigencia_tipada` nulos; as folhas são artigos. Incisos e
     parágrafos não entram: para eles, `obter_dispositivo` com `abrangencia: "integral"`.
   - `rotulo` é o rótulo estrutural (`Capítulo I`, `Art. 116`). Denominação ou rubrica tirada do documento, se
     servida, vem em campo próprio e delimitada em MCP como documento oficial (regra 5 do AGENTS.md).
   - A árvore vem da captura oficial; estrutura do normas.leg.br serve de sinal e não preenche nó.
   - Não há paginação na 1.4.0. Se o tamanho pedir corte, ele entra por parâmetro opcional e sai declarado
     (`truncado: true`); corte calado é defeito.
2. **`listar_alteracoes(work_id: str | None = None, fonte: str | None = None, desde: str, ate: str | None = None,
   limite: int = 50, cursor: str | None = None)`** → `{status, itens: [Item], cursor: string | null}`.
   - `Item`: `{caminho, id_lexml, evento, ato, data_declarada, fonte, capture_id}`; `evento` fechado em
     `alteracao`, `inclusao`, `revogacao`.
   - Sem `work_id` e sem `fonte`: `formato_invalido`. `limite` até 200.
   - `data_declarada` é a data que a fonte declara para o evento, ou `null`. **A data do ato alterador nunca a
     preenche e nunca vira início de vigência.**
   - Ordem do mais recente para o mais antigo, com desempate determinístico documentado no contrato. Evento que
     fique fora da janela por falta de data não some calado: a resposta declara quantos.
3. **`obter_remissoes(citacao: str)`** → `{status, saida: [...], entrada: [...], nao_resolvidas: [...]}`.
   - `saida`: os itens que `remissoes.remissoes` já produz (`{texto, alvo: {obra, caminho}, resolvida}`), com
     `texto` delimitado em MCP como em `obter_dispositivo`. `NormasVinculadas` do BCB entra aqui com
     `tipo: "normas_vinculadas_bcb"` (Task 6.4).
   - `entrada`: `{origem, caminho, id_lexml, capture_id}`, calculada no acervo capturado, ordenada por obra e
     caminho. Sem ranking de relevância.
   - `entrada` vazia não diz que nenhum dispositivo remete ao citado: vale só para o acervo local. Nota editorial
     não é remissão.
4. **Lei alteradora é obra própria (C1).** `obter_dispositivo`, `obter_estrutura` e `buscar_legislacao` servem os
   artigos da lei alteradora como os de qualquer obra: `art. 3º da Lei 11.638` devolve o artigo da 11.638, não um
   dispositivo da 6.404. `listar_alteracoes` da obra alterada lista a alteradora em `ato` e nunca a substitui pelo
   delta no texto alterado nem oculta os artigos autônomos dela.

### 7. Bloco `resolucao` em `buscar_legislacao` (Task 5.5)

1. Quando `q` é citação reconhecível (`art. 116 da Lei 6.404`), a resposta ganha, no topo, a chave `resolucao`: o
   objeto que `resolver_citacao` devolveria para a mesma entrada, com os campos do item 2 e `resolucao_presumida`.
   Os estados são os de `resolver_citacao`; não há estado novo.
2. `itens`, `resultados`, `total`, `status` e a ordem são os mesmos que a busca devolveria sem o atalho. Falha da
   resolução não muda o `status` da busca.
3. Quando `q` não é citação (`acordo de acionistas`), a chave não existe (ausente, não `null`).
4. O bloco é candidato, como todo resultado de busca: identifica, não prova. Respeita `fonte` e o modo offline da
   chamada e não consulta rede que a busca não consultaria.

## Fundamento

1. **Regra 8 do AGENTS.md e restrição 3 do desenho**: mudança de contrato público exige decisão formal antes do
   código. Uma decisão só, antes da trilha, evita que oito tasks fixem o contrato por partes (R3).
2. **O contrato já prevê o caminho**: campo, ferramenta e parâmetro opcional novos são aditivos (regra 1 de
   `docs/CONTRATO.md`), e `h.incompatibilidades` aceita campo novo e reprova campo removido, tipo mudado e estado
   diferente. O teste congelado é o guarda da promessa ao consumidor antigo.
3. **D4.** O caput é a única leitura gramatical de "art. N, inciso X" (desenho, 5.1), e por isso a resolução não
   é recusada. Mas leitura gramatical não é prova do que o autor quis: a marca torna a presunção visível, e o
   texto que só confere em parágrafo mostra que a presunção falhou naquele caso. Recusar é preferível a confirmar
   dispositivo errado.
4. **Vigência.** O Planalto consolida texto e registra revogação; não declara vigência. Tratar o silêncio dele
   como "vigente" é a antimeta do desenho. A precedência põe a revogação acima de tudo porque o erro grave é
   servir como vigente o que foi revogado.
5. **C1** é correção do titular: a lei alteradora tem direito próprio, que só existe nela.
6. **Estágio experimental com regra firme.** A forma pode precisar de ajuste até a Porta L; as regras de mérito
   não dependem da forma e por isso não esperam.

## O que não muda

Critério de `verified`; `vigencia`, `temporal` e os estados fechados existentes; caminho interno e banco;
transporte e regra 3 (0097); `CONTRATO_VERSAO`; os arquivos de `tests/contrato/esperado/`; `Citation.apelido_novo`
como campo interno. Nenhum modelo generativo em caminho algum (regra 7).

## Fica de fora

1. **Negativa sob presunção.** Caput sem o inciso X e parágrafo com ele, sem `trecho`: a resposta continua a
   negativa da leitura pelo caput (`inexistente`, `DISPOSITIVO_INEXISTENTE`), agora com
   `resolucao_presumida: true`. Bloquear essa negativa, como a 0094 fez no inciso sem travessão, muda resultado
   existente em três fachadas e pede decisão própria, com medição no acervo.
2. Depreciação de `vigencia.status: vigente_na_fonte` em favor de `vigencia_tipada`.
3. Rotas REST das três ferramentas novas; paginação de `obter_estrutura`.
4. URN LexML de obra da CVM, do BCB e do CMN, enquanto a Task 2.2 não fixar o mapeamento em teste.
5. URN com versão, visão ou forma como seletor de redação.

## Desvios em relação ao plano, por fidelidade ao código real

- Os exemplos de caminho interno do plano (`art5.incXXXVI`, `art5.par3.alia`) não são o que `label_to_path`
  produz (`art5.inc36`, `art5.par1.inc2`); valem os do código, como o próprio plano manda.
- O teste da Task 5.6 no plano fala em `status == "ambiguous"`. `verificar_citacao` não tem `status` no topo: o
  estado é `identity.status`.
- A Task 2.3 dá `id_lexml: str`; aqui admite `null` para caminho sem correspondente, para não aproximar.

## Precisões de implementação da Task 2.3

- Rodada D5-2: a regra D4 do §3.3 integra esta task, sem adiamento para a 5.6.
  O confronto usa o modo solicitado e a redação selecionada para a data, sem
  aproximação, limitado aos filhos homólogos dos parágrafos do artigo.
  `resolver_citacao` e os itens de `verificar_texto` recebem os aditivos do §2.2.
  URN e `work_id` simultâneos precisam identificar a mesma obra.

- A comparação da URN de entrada com a obra capturada conserva a data completa,
  inclusive mês e dia. Reduzi-la ao ano do `WorkKey` não autoriza confirmar uma
  URN de outra data. Sem correspondência, obtenção e histórico recusam a entrada;
  verificação não confirma a identidade.
- URN sem conversão exata não é entregue ao extrator de citações em prosa. Um
  fragmento malformado contendo uma citação reconhecível não pode adquirir outro
  sentido e produzir `verified`.
- Na conversão de URN para prosa, o inciso fica no intervalo romano canônico
  de 1 a 3999 já empregado pelo parser (0102). A recusa ocorre antes da expansão
  numérica, evitando alocação proporcional a um número arbitrário da entrada.
  O normalizador puro e a aceitação de caminho interno não mudam.
- O recibo novo em política `sem_conteudo` preserva `resolucao_presumida`, que é
  booleana; `id_lexml` e `urn_lexml` continuam omitidos nessa política. Em política
  `completo`, os três campos presentes na resposta integram o recibo.

## Testes

`tests/test_lexml_ids.py` (2.2); `tests/contrato/test_0100_lexml.py` (2.3); `test_0100_vigencia.py` (5.1);
`test_0100_d4.py` (5.6); `test_0100_estrutura.py` (5.2); `test_0100_alteracoes.py` (5.3, com o caso C1);
`test_0100_remissoes.py` (5.4); `test_0100_busca_citacao.py` (5.5); `tests/test_apelidos_de_uso_corrente_fachada.py`
(5.7, hoje com `skip`). Em toda task da trilha: `tests/contrato/test_contrato.py` e `test_contrato_c8.py` sem
alteração dos arquivos congelados.

Foco de auditoria: `verified` em citação cujo trecho só confere com inciso de parágrafo; `vigente_segundo_a_fonte`
sem declaração positiva; `data_declarada` preenchida pela data do ato; `urn_lexml` com data composta; arquivo
congelado regravado; `itens` de `buscar_legislacao` alterados pelo atalho.
