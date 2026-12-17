# 0146 — Snapshot oficial só com legislação

Titular: 14/12/2026. Forma e regra de vínculo decididas pelo Fable em
15/12/2026 (tsnaplregra11f). Substitui as regras 9 e 11 da especificação snapl.

O snapshot oficial contém legislação. Dado pessoal de parte, para este recorte,
é o de processo e decisão judicial ou administrativa. Nome de autoridade
signatária em ato normativo é texto oficial da norma e permanece.

## Listas fechadas e exportação

Fontes incluídas: `planalto`, `senado`, `normas_leg`, `camara_legin`,
`cvm_normas`, `bcb`. Fontes excluídas: `stj`, `stf`, `datajud`, `tjsp`,
`tjdft`, `tcu`, `cvm_colegiado`. Os identificadores correspondem ao código.
Fonte não classificada impede exportação: `fonte_nao_classificada:<id>`.

A função `export_snapshot` mantém `completo` como padrão. A CLI usa
`legislacao` como padrão e oferece `--recorte completo` explicitamente.
O filtro ocorre na cópia, por captura e suas dependências, nunca pela remoção
posterior de dados judiciais. Blobs compartilhados permanecem quando uma
captura incluída os referencia. Consultas, estado operacional, processos,
decisões, documentos de decisões e temas não são copiados. A restauração de
ementas não roda na exportação de legislação.

Todas as tabelas, inclusive sombras FTS, pertencem às listas fechadas
`COPIADA_FILTRADA`, `VAZIA_OBRIGATORIA` ou `ESTRUTURAL` de
`snapshot_recorte.py`. Tabela desconhecida impede a entrega. Os índices de
decisão e staging ficam vazios; o índice de redações é reconstruído sobre
as redações incluídas. O banco passa por VACUUM.

Antes do sucesso e do empacotamento, `conferir_recorte` lê os bytes do banco
datado, do alias e do compactado descompactado. Confere exclusão, sombras FTS,
blobs, páginas livres, integridade, coerência do manifesto e completude contra
a origem. Sombra de FTS sem a FTS principal, estrutura de sombra ou de FTS
diferente da esperada, byte vivo fora das células, cauda após o banco e arquivo
fora do inventário da Câmara (`camara_evidencias.preparar`) também recusam; a
fabricação zera o espaço livre das páginas (`limpar_espaco_livre`) e o gate
só confere, nunca corrige. Falha ou exceção resulta em `recorte_violado:<item>`, remove a saída
parcial e impede o tar.gz. Os campos de acervo do manifesto são calculados
sobre a cópia filtrada. A completude cobre a passagem do candidato para H0;
a bateria S4 compara H0 com H1 em dois saltos, conforme `docs/RELEASE.md`.

## Instalação vinculada — regras 9.1 a 9.5

1. A exigência incide sempre que `_vincular` devolve `vinculado: True`,
   antes de `_vinculo_acumulado`, independentemente de
   `aceitar_nao_vinculado` ou da proveniência do home preexistente.
2. A opção admite pacotes não vinculados, que continuam `vinculado: False`.
   Ela não dispensa o recorte de um pacote vinculado. A rota sem origem e a
   assinatura de `_download_latest_release` não mudam.
3. A função única `_exigir_recorte_oficial(origem, manifest)` é somente
   leitura. Exige `recorte == "legislacao"`, `decisoes == 0` e a parte de
   exclusão do verificador em todos os bancos e blobs. Ausência de tabela
   significa vazia; tabela desconhecida recusa. Bancos abrem com
   `mode=ro&immutable=1`, sem WAL/SHM; a descompactação ocorre em temporário
   fora do home. Exceção do verificador também recusa.
4. A resposta é `{"status": "erro", "motivo":
   "snapshot_oficial_fora_do_recorte", "detalhe": "<item>"}`.
5. A instalação mantém incondicionais a restauração de ementas, a reconstrução
   dos índices no staging e na mescla, e a mescla dos blobs. Legislação
   instalada sobre home com decisões preserva todas as evidências locais.

Ordem: recusa de origem não publicada; cópia/download privado e checksum;
vínculo antes da extração; extração limitada; manifesto, seu checksum e JSON;
inventário, evidências da Câmara, esquema, localização e integridade do banco;
**exigência do recorte oficial**; criação do staging de instalação; estágios
transacionais existentes; vínculo acumulado e manifesto local. Até a exigência
não se escreve no home nem se cria staging de instalação. A conferência usa a
mesma cópia privada extraída que será instalada; diretórios nunca são vinculados.

Pacote oficial antigo com jurisprudência não volta a instalar vinculado.
Por arquivo ou URL, sem a opção, retorna `SNAPSHOT_OUTRA_VERSAO`; com a opção,
pode instalar não vinculado, e a proveniência acumulada permanece não vinculada.
A rota sem origem só seleciona entradas da versão instalada. Digest oficial da
versão instalada com conteúdo fora do recorte é release defeituosa e é recusado.

Nada desta decisão autoriza publicação, registro de digest ou instalação no home real.

## Forma canônica

Rodada snapl r5, 16/12/2026, por determinação do Fable. Esta seção prevalece
sobre a admissão anterior de tabelas ausentes e sobre a descrição de uma mera
conferência de exclusão na instalação. Cada elemento é regenerado e comparado,
casado com uma forma fechada, ou pertence expressamente ao limite R4.8.
Elemento sem regra recusa. As conferências da r3 permanecem.

- **R4.1 — Esquema fechado.** Um banco de referência é criado pelo mesmo
  `connect()` do exportador, em temporário fora do home. Em cada banco recebido,
  a lista ordenada `(type, name, tbl_name, sql)` de `sqlite_master`, `user_version`
  e `application_id` devem ser iguais à referência. Inclui índices, gatilhos,
  views, colunas e SQL. Diferença: `esquema:<nome>`.
- **R4.2 — Estruturas fechadas.** `meta` só admite as chaves da referência
  depois de `derivados.definir`: atualmente `derived_version`. Seu valor é texto
  com `[0-9]{1,6}`; na exportação, a versão é igual à da origem. A chave pode
  faltar para conservar o estado de derivados antigos exercido por
  `test_pinned_legacy_rebuild_before_publish`; isso não dispensa esquema atual.
  `schema_version` tem exatamente as versões da referência, com tipo inteiro;
  `applied_at` é texto de forma `AAAA-MM-DD HH:MM:SS` (dígitos ASCII).
- **R4.3 — Fechamento autônomo.** `filtros(conn)` é aplicado ao próprio pacote.
  Para cada tabela filtrada, `COUNT(*)` total deve igualar o `COUNT(*) WHERE
  filtro`. Não se usa `NOT filtro`, que esconderia linhas diante de `NULL`.
  Diferença: `fora_do_fechamento:<tabela>`. Completude contra a origem continua
  adicional e exclusiva da exportação. A FTS de redações é comparada à junção
  que o exportador usa: mesmos textos, rótulos e caminhos, `rubrica` nula e
  rowids sequenciais. A FTS não pertence às colunas livres inventariadas.
  Colunas não exportadas também não são livres: a única atual,
  `capture.procedencia`, deve ser nula, como na cópia nova do exportador.
  Coluna não inventariada que venha a surgir sem regra própria recusa.
- **R4.4 — Três bancos idênticos.** Depois das conferências por banco da r3,
  os hashes do datado, do alias e do descompactado devem ser iguais entre si
  e a `db_sha256`. Igualdade lógica de linhas não substitui igualdade de bytes.
- **R4.5 — Invólucro interno.** `.zst` contém exatamente um quadro Zstandard,
  magic `28 B5 2F FD`, sem dicionário; o objeto descompressor deve atingir fim
  de quadro sem entrada restante. `.gz` contém exatamente um membro, `FLG=0`
  ou `FLG=FNAME`; neste caso o nome é o basename do banco datado, como grava
  `gzip.open`. Após deflate restam exatamente CRC32 e ISIZE válidos (8 bytes).
  Extras, comentários, FHCRC, quadros ignoráveis, segundo membro/quadro, caudas,
  truncamento e extensão desconhecida recusam com `involucro:<arquivo>`.
- **R4.6 — Arquivos e caminhos.** Só são admitidos banco datado, alias
  `verifica.sqlite3`, um compactado, os três arquivos de manifesto/lacres,
  evidências validadas por `camara_evidencias.preparar` e blobs conferidos de
  capturas incluídas em `blobs/<hash[:2]>/<hash[2:4]>/<hash>`. Só os diretórios
  necessários e `blobs/` vazio são admitidos; symlinks recusam. Segundo banco,
  blob deslocado ou arquivo/diretório extra: `arquivo_fora_do_recorte:<nome>`.
- **R4.7 — Manifesto e lacres.** A tabela abaixo é fechada e corresponde a
  `MANIFEST_RULES`. Valores e tipos JSON são comparados. `MANIFEST.json` deve
  ter exatamente os bytes de `serializar_manifesto`; duplicação de chave,
  espaços ou outra ordenação recusam. `MANIFEST.sha256` e `SHA256SUMS` devem
  ser iguais byte a byte a `serializar_lacres`, a mesma rotina do exportador.
  Diferença: `manifesto:<chave>` ou `lacre:<arquivo>`.

| Chave | Regra única | Objeto da conferência |
|---|---|---|
| `recorte` | constante | `legislacao` |
| `formato` | constante | `freoa-verifica-snapshot-1` |
| `versao_pacote` | constante | versão instalada do produto |
| `tabelas` | constante | lista ordenada de `SNAPSHOT_TABLE_COLUMNS` |
| `atribuicoes` | constante | mapa padrão de `load_corpus`; o exportador atual grava o mapa integral |
| `licenca_metadados` | constante | `CC-BY-4.0` |
| `autenticidade` | constante | `AUTHENTICITY_NOTE` |
| `gerado_em` | forma | ISO UTC: `AAAA-MM-DDTHH:MM:SS[.ffffff]+00:00`, dígitos ASCII |
| `fontes_incluidas` | recomputada | fontes das capturas, ordenadas |
| `esquema` | recomputada | versões do banco |
| `esquema_minimo` | recomputada | maior versão, ou zero |
| `capturas` | recomputada | contagem de capturas |
| `obras` | recomputada | contagem de obras |
| `decisoes` | recomputada | contagem de decisões (zero) |
| `derived_version` | recomputada | metadado do banco; `null` se ausente |
| `obras_ids` | recomputada | `acervo.manifest_fields` |
| `obras_ids_sha256` | recomputada | `acervo.manifest_fields` |
| `decisoes_ids_sha256` | recomputada | `acervo.manifest_fields` |
| `hashes_blobs` | recomputada | hashes distintos das capturas, ordenados |
| `blob_sha256` | recomputada | hash de cada captura incluída |
| `blobs_completos` | recomputada | tamanhos por hash contra `BLOB_SIZE_LIMIT` |
| `blob_refs` | recomputada | mesmos campos da junção captura/extração do exportador |
| `db_sha256` | recomputada | bytes dos três bancos |
| `db_arquivo` | recomputada | único arquivo `freoa-verifica-corpus-AAAAMMDD.db` (o stamp precede a exportação) |
| `db_compactado` | recomputada | único arquivo com nome do datado e extensão `.gz` ou `.zst` |
| `inventario_colunas` | recomputada | colunas de `SNAPSHOT_TABLE_COLUMNS` das tabelas filtradas |
| `parser_version_por_capture` | recomputada | `_parser_versions` sobre o pacote |
| `cobertura_por_fonte` | recomputada | `_cobertura` sobre o pacote |
| `camara_evidencias` (opcional) | recomputada | arquivos, termos e ativações das evidências validadas; só presente se houver evidência |
| `arquivos_sha256` | recomputada | inventário exato e hashes de bancos, compactado, blobs e evidências |

**R4.8 — Limite declarado, lista fechada.** Não se procura resíduo semântico:

- no valor de célula de coluna inventariada em `SNAPSHOT_TABLE_COLUMNS`, em
  linha fechada por captura incluída; na exportação a completude exige igualdade
  à origem;
- nos bytes de blob cujo hash é o de captura incluída;
- nos bytes de evidência da Câmara inventariada e validada;
- na codificação interna de deflate ou Zstandard válido que descompacta
  exatamente para o banco;
- em `MTIME`, `XFL` e `OS` do gzip;
- no invólucro externo do asset (tar e gzip do `.tar.gz` e seu `.sha256`),
  coberto pelo digest oficial e pela varredura de publicação da matriz 3.

As regras valem com e sem origem, na exportação e no gate oficial. A assinatura,
a posição e a resposta de `_exigir_recorte_oficial` permanecem iguais, assim
como as chamadas incondicionais da instalação (regras 9.1 a 9.5).


### Regravação canônica

R6 substitui as permissões anteriores de `.zst`, `blobs/` vazio e qualquer
interpretação de disposição física livre do banco. As demais conferências e
os detalhes anteriores de recusa permanecem.

- **R6.1 — Construção única.** `snapshot.construir_banco_recorte` é chamada pelo
  exportador com filtros e pelo verificador. Executa `connect`, `derivados.definir`,
  limpeza, cópia filtrada nas colunas de `SNAPSHOT_TABLE_COLUMNS`, regeneração
  de `fts_redaction`, commit, VACUUM, fechamento e canonização. Os valores passam
  pelo Python coluna a coluna: não há backup, VACUUM INTO ou cópia de registro cru.
  A cópia usa ORDER BY pela chave primária (rowid na ausência); a FTS usa
  `redaction.id`. A mudança de bytes no recorte está autorizada; o ramo completo
  conserva sua construção. Do pacote são copiados somente linhas inventariadas,
  chaves de `meta` admitidas por R4.2 (inclusive ausência legada de
  `derived_version`) e `schema_version.applied_at` depois de casar R4.2.
  Todo o resto é regenerado. As novas tabelas da main `capture_marca` e
  `decision_document_historico` são obrigatoriamente vazias no recorte; mantém-se
  a proteção 0106 que recalcula as marcas dos recibos no exportador.
- **R6.2 — Canonização.** Apenas no arquivo fabricado ou regravado: depois de
  fechado e sem WAL, `limpar_espaco_livre`; depois, 1 nos campos 24–27, 40–43 e
  92–95, e 0 em 96–99. O arquivo abre por `abrir()` e tem `integrity_check=ok`.
  Nunca se corrigem bytes recebidos para aceitá-los.
- **R6.3 — Cabeçalho fechado.** `HEADER_RULES` cobre cada um dos 100 bytes
  exatamente uma vez, conforme a tabela abaixo. Constantes medidas no `connect`
  real e banco exportado, SQLite 3.50.4. A conferência vale nos três bancos,
  junto da verificação física anterior, preservando `formato_fisico_nao_admitido`.
  Diferença na nova conferência: `cabecalho:<offset inicial>`.
- **R6.4 — Regravação.** Depois das conferências por banco e da igualdade R4.4,
  regrava-se uma vez o datado em temporário fora do home e compara-se seu SHA-256
  com `db_sha256`. Diferença ou falha (texto indecodificável, conflito de chave,
  erro SQLite) recusa `forma_canonica:banco`, no gate e na exportação. Não se
  mascaram bytes nem se admitem exceções na comparação.
- **R6.5 — Gzip exclusivo.** No recorte, sempre `.gz`, mesmo com Zstandard
  importável. Extensão diferente recusa `involucro:<item>` antes de descompactar.
  Zstandard sai porque a biblioteca não é declarada no projeto e seu ramo não
  tinha ambiente de prova. `_compress` e `_decompress_to` não mudam nos demais
  fluxos.
- **R6.6 — Arquivos regulares.** Somente arquivos regulares previstos por R4.6
  e seus diretórios ancestrais. Diretório vazio, diretório sem arquivo previsto,
  symlink e junção recusam `arquivo_fora_do_recorte:<nome>`.
- **R6.7 — Limite.** Nenhum byte físico do banco é conteúdo livre. Continua
  livre o valor lógico de célula inventariada, em linha fechada por captura
  incluída, sujeito à completude na exportação. Continuam os limites R4.8 de
  blobs, evidências da Câmara, codificação deflate válida, MTIME/XFL/OS do gzip
  e invólucro externo do asset. Sai o fluxo Zstandard. Pacote legítimo exportado
  por SQLite cuja regravação local difira é recusado: recusa em excesso admitida,
  sem prova entre versões.

| Offset | Campo | Regra / valor literal |
|---|---|---|
| 0–15 | cadeia mágica | `SQLite format 3\0` |
| 16–17 | tamanho de página | 4096 |
| 18 | versão de escrita | 2 |
| 19 | versão de leitura | 2 |
| 20 | espaço reservado | 0 |
| 21 | fração máxima de carga | 64 |
| 22 | fração mínima de carga | 32 |
| 23 | fração de folha | 32 |
| 24–27 | contador de alterações | canônico: 1 |
| 28–31 | tamanho em páginas | recomputado: tamanho do arquivo ÷ 4096 |
| 32–35 | primeira página livre | 0 |
| 36–39 | quantidade de páginas livres | 0 |
| 40–43 | cookie de esquema | canônico: 1 |
| 44–47 | formato de esquema | 4 |
| 48–51 | cache padrão | 0 |
| 52–55 | maior raiz (auto-vacuum) | 0 |
| 56–59 | codificação de texto | 1 (UTF-8) |
| 60–63 | user_version | 0 |
| 64–67 | vacuum incremental | 0 |
| 68–71 | application_id | 0 |
| 72–91 | reservado | todos 0 |
| 92–95 | version-valid-for | canônico: 1 |
| 96–99 | versão SQLite | canônico: 0 |

O campo 96–99 varia por versão da SQLite; 24–27, 40–43 e 92–95 variam por
histórico. A disposição do corpo pode variar por versão. Só os quatro campos
expressos são canonizados na fabricação; o corpo é reconstruído da lógica e
comparado integralmente. A publicação oficial requer prova entre versões no CI.
A assinatura, posição e forma de recusa de `_exigir_recorte_oficial` não mudam
(R6.9), inclusive quando uma proteção anterior recusa antes de alcançar o gate.
