"""Índice de cobertura `fts_decision_content_filtros` sobre a tabela de conteúdo do FTS5 `fts_decision`.

No conteúdo do FTS5 (`fts_decision_content`: id, c0..c4 = ementa, inteiro_teor, court, class, official_id) essas
três colunas vêm depois de `inteiro_teor`; lê-las pelas colunas do FTS obriga a percorrer as páginas de overflow do
texto de cada linha casada. O índice `(id, c2, c3, c4)` é mantido pelo próprio SQLite em toda escrita na tabela de
conteúdo (SQL direto, `repo.index_decision`, `rebuild`, qualquer versão do programa), então é consistente por
construção: não há cópia para sair de sincronia. A busca lê `court`, `class` e `official_id` por ele (JOIN por
`id = fts_decision.rowid` com `INDEXED BY`), sem percorrer o overflow do texto para filtrar, ordenar e identificar.

A busca só usa o índice quando `autorizar` confirma: o índice existe em `main` com exatamente esta definição; a
tabela virtual `fts_decision` tem a definição conhecida de conteúdo interno (as cinco colunas na ordem e na grafia
exata, porque a consulta antiga devolve as chaves como foram declaradas; `official_id UNINDEXED`; no máximo a opção
`tokenize=`), sem `content=` ou outra opção; a tabela de conteúdo é ordinária, `id INTEGER PRIMARY KEY, c0..c4`
(conferida por `table_xinfo`, sem colunas geradas ou ocultas); e não há tabela, visão ou índice temporário com o nome
do FTS, da tabela de conteúdo ou do índice (o SQLite resolveria o nome não qualificado no esquema temp). Senão a
consulta é a de antes. A guarda é ligada ao cookie do esquema (`PRAGMA main.schema_version`, que o SQLite incrementa
em toda mudança de esquema confirmada): `autorizar` lê o cookie antes da guarda e `mudou` o relê depois da busca; se
diferirem (DDL de outra conexão no meio), o resultado indexado é descartado e uma falha da consulta indexada vira
fallback. A criação lê o overflow de todas as linhas uma vez; por isso é explícita (`fv acervo
indice-filtros-decisoes`) e não faz parte de migração. O comando nunca apaga índice alheio e recusa-se dentro de
transação aberta (ver `criar`)."""

from __future__ import annotations

import re
import sqlite3
import time
from typing import Any

INDICE = "fts_decision_content_filtros"
SQL_INDICE = f"CREATE INDEX {INDICE} ON fts_decision_content(id, c2, c3, c4)"
LAYOUT_FTS = ["ementa", "inteiro_teor", "court", "class", "official_id"]
LAYOUT_CONTEUDO = ["id", "c0", "c1", "c2", "c3", "c4"]
# Definição do FTS de conteúdo interno (migração 0004), com espaço em branco ASCII; qualquer outra opção
# (`content=`, `content_rowid=`, `columnsize=`, `detail=`...) ou colunas diferentes recusa o caminho novo.
_ESP = "[ \t\r\n]"
_DEF_FTS = re.compile(
    rf"CREATE{_ESP}+VIRTUAL{_ESP}+TABLE{_ESP}+fts_decision{_ESP}+USING{_ESP}+fts5{_ESP}*\({_ESP}*"
    rf"ementa{_ESP}*,{_ESP}*inteiro_teor{_ESP}*,{_ESP}*court{_ESP}*,{_ESP}*class{_ESP}*,{_ESP}*official_id{_ESP}+UNINDEXED"
    rf"({_ESP}*,{_ESP}*tokenize{_ESP}*={_ESP}*'[^']*')?{_ESP}*\)",
    re.IGNORECASE | re.ASCII)


def _compacto(sql: str | None) -> str:
    return " ".join((sql or "").split())


def interrompido(exc: sqlite3.Error) -> bool:
    """SQLITE_INTERRUPT (cancelamento pelo chamador) nunca vira "índice indisponível": propaga."""
    return getattr(exc, "sqlite_errorcode", None) == 9 or "interrupt" in str(exc).lower()


def versao_do_esquema(conn: sqlite3.Connection) -> int:
    """Cookie do esquema de `main`: cresce a cada mudança de esquema confirmada (de qualquer conexão)."""
    linha = conn.execute("PRAGMA main.schema_version").fetchone()
    if linha is None:  # autorizador com SQLITE_IGNORE: sem linha; é falha de leitura do catálogo
        raise sqlite3.OperationalError("leitura do catálogo ignorada (schema_version sem resultado)")
    return linha[0]


def layout_compativel(conn: sqlite3.Connection) -> bool:
    """`fts_decision` é a tabela virtual de conteúdo interno conhecida, com as colunas na grafia exata (a consulta
    antiga devolve as chaves como foram declaradas), e `fts_decision_content` é a tabela ordinária `id INTEGER
    PRIMARY KEY, c0..c4`, sem colunas geradas ou ocultas (c2, c3 e c4 = court, class, official_id). Erros de leitura do
    catálogo chegam ao chamador (não são "incompatível")."""
    fts = conn.execute("SELECT sql FROM main.sqlite_master WHERE type='table' AND name='fts_decision'").fetchone()
    if fts is None or _DEF_FTS.fullmatch(fts[0] or "") is None:
        return False
    visiveis = [r[1] for r in conn.execute("PRAGMA main.table_xinfo(fts_decision)") if r[6] == 0]
    if visiveis != LAYOUT_FTS:
        return False
    if conn.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='fts_decision_content'").fetchone() is None:
        return False
    colunas = [(r[1], (r[2] or "").upper(), r[5], r[6]) for r in conn.execute("PRAGMA main.table_xinfo(fts_decision_content)")]
    return colunas == [("id", "INTEGER", 1, 0)] + [(c, "", 0, 0) for c in LAYOUT_CONTEUDO[1:]]


def indice_como_esperado(conn: sqlite3.Connection) -> bool:
    linha = conn.execute("SELECT sql FROM main.sqlite_master WHERE type='index' AND name=? AND tbl_name='fts_decision_content'",
                         (INDICE,)).fetchone()
    return linha is not None and _compacto(linha[0]) == SQL_INDICE


def nome_do_indice_ocupado(conn: sqlite3.Connection) -> bool:
    """Existe em `main` algo com o nome do índice (sem caixa) que não é o índice esperado: outro índice, em outra
    tabela ou com outra definição, ou uma tabela ou visão."""
    achados = conn.execute("SELECT type, tbl_name, sql FROM main.sqlite_master WHERE name = ? COLLATE NOCASE", (INDICE,)).fetchall()
    return bool(achados) and not (len(achados) == 1 and achados[0][0] == "index" and achados[0][1] == "fts_decision_content"
                                  and _compacto(achados[0][2]) == SQL_INDICE)


def interferencia(conn: sqlite3.Connection) -> bool:
    """Tabela, visão ou índice temporário com o nome do FTS, da tabela de conteúdo ou do índice (sem caixa): a
    consulta não qualifica esses nomes e o SQLite os resolveria no esquema temp."""
    return conn.execute(
        "SELECT 1 FROM sqlite_temp_master WHERE type IN ('table', 'view', 'index') AND name COLLATE NOCASE IN "
        "('fts_decision', 'fts_decision_content', ?) LIMIT 1", (INDICE,)).fetchone() is not None


def _guarda_completa(conn: sqlite3.Connection) -> bool:
    return layout_compativel(conn) and indice_como_esperado(conn) and not interferencia(conn)


def autorizar(conn: sqlite3.Connection) -> int | None:
    """Cookie do esquema lido ANTES da guarda, se o índice for utilizável; senão None. É uma otimização opcional:
    erro de leitura do catálogo (por exemplo, um autorizador que nega os PRAGMAs) dispensa o caminho novo em
    silêncio; só a interrupção (`SQLITE_INTERRUPT`) chega ao chamador."""
    try:
        versao = versao_do_esquema(conn)
        return versao if _guarda_completa(conn) else None
    except sqlite3.Error as exc:
        if interrompido(exc):
            raise
        return None


def mudou(conn: sqlite3.Connection, versao: int) -> bool:
    """O esquema de `main` mudou desde `versao` (ou não foi possível conferir)? Como o cookie só cresce, igual antes
    e depois significa que nenhum DDL foi confirmado entre a guarda e o fim da busca."""
    try:
        return versao_do_esquema(conn) != versao
    except sqlite3.Error as exc:
        if interrompido(exc):
            raise
        return True


def criar(conn: sqlite3.Connection) -> dict[str, Any]:
    """Cria o índice com um único `CREATE INDEX IF NOT EXISTS` em autocommit, sem BEGIN, SAVEPOINT nem COMMIT
    nossos: um DDL isolado é atômico e o SQLite sempre encerra a transação implícita dele, inclusive se for
    interrompido (o índice fica inteiro ou não existe). Com transação aberta na conexão o comando recusa
    (`transacao_aberta`), porque uma interrupção ou um erro dentro de transação alheia poderia desfazê-la inteira;
    o módulo `sqlite3` não abre transação implícita para DDL (`isolation_level` legado ou `None`) e, em
    `autocommit=False` (Python 3.12+), a conexão tem transação aberta, salvo logo depois de um `COMMIT` SQL explícito.

    Depois do DDL a guarda inteira e o cookie do esquema são conferidos de novo: se outra conexão mudou o esquema
    no meio (o índice poderia ter caído numa tabela homônima), o resultado NÃO é `ok`: a guarda e a contagem vêm antes
    da última leitura do cookie, então tudo o que o comando leu fica entre as duas leituras. Se outra conexão criar
    exatamente o índice esperado um instante antes do nosso `CREATE INDEX`, o comando só confirma (`ok`, sem DDL
    nosso): o resultado é verdadeiro. Nunca apaga nada.

    Resultado: `ok` (com `linhas` e `segundos`), `transacao_aberta`, `layout_incompativel` (definição do FTS ou da
    tabela de conteúdo diferente da conhecida), `interferencia` (o nome do índice, do FTS ou da tabela de conteúdo
    em uso por outro objeto, inclusive temporário, ou esquema alterado durante o comando) ou `indisponivel` (o
    SQLite recusou a leitura do catálogo ou o DDL, por exemplo conexão só leitura, autorizador ou banco travado por
    outro escritor, com `detalhe`). Interrupção (`SQLITE_INTERRUPT`), inclusive durante o `CREATE INDEX`, chega ao
    chamador como exceção (a CLI a responde como `erro`)."""
    inicio = time.monotonic()
    if conn.in_transaction:
        return {"status": "transacao_aberta",
                "detalhe": "há transação aberta nesta conexão; confirme ou desfaça (em autocommit=False use "
                "execute('COMMIT'): conn.commit() abre outra transação logo em seguida) e rode de novo"}
    try:
        v0 = versao_do_esquema(conn)
        if not layout_compativel(conn):
            return {"status": "layout_incompativel", "detalhe": "a definição de fts_decision ou de fts_decision_content "
                    "não é a de conteúdo interno conhecida"}
        if interferencia(conn):
            return {"status": "interferencia", "detalhe": "há tabela, visão ou índice temporário com o nome de "
                    f"fts_decision, fts_decision_content ou {INDICE}; nada foi apagado"}
        if nome_do_indice_ocupado(conn):
            return {"status": "interferencia", "detalhe": f"o nome {INDICE} já é usado por outro objeto; "
                    "o comando não apaga objetos alheios"}
        existia = indice_como_esperado(conn)
        conn.execute(SQL_INDICE.replace("CREATE INDEX ", "CREATE INDEX IF NOT EXISTS main.", 1))
        # Guarda final e contagem ANTES da última leitura do cookie: tudo o que o comando leu fica entre v0 e v1.
        guarda = _guarda_completa(conn)
        linhas = conn.execute("SELECT COUNT(*) FROM main.fts_decision_content").fetchone()[0] if guarda else None
        v1 = versao_do_esquema(conn)
        if not guarda or v1 - v0 != (0 if existia else 1):
            return {"status": "interferencia", "detalhe": "o esquema mudou durante o comando (outra conexão); "
                    "o índice não foi confirmado, rode o comando de novo; nada foi apagado"}
    except sqlite3.Error as exc:
        if interrompido(exc):
            raise
        return {"status": "indisponivel", "detalhe": str(exc)}
    return {"status": "ok", "linhas": linhas, "segundos": round(time.monotonic() - inicio, 3)}
