"""0106 (item 3): recibo de captura com URL em `/api/` do portal de dados abertos do STJ é marcado, nunca apagado.

A marca fica numa tabela própria (`capture_marca`), sem tocar na linha do recibo: a captura, o `sha256` e o MAC do
recibo continuam os mesmos. Quem lê evidência de decisão ignora o recibo marcado (o `verified` que dependa dele cai para
`unknown` até a recoleta pelo HTML). Idempotente: homes de teste rebaixados de versão reaplicam a migração, e banco sem
recibo em `/api/` só ganha a tabela vazia. `marcar_recibos` é a regra única: a migração e a instalação de snapshot a usam.
"""
import posixpath
import re
from urllib.parse import unquote, urlsplit

_MARCA = "obtencao_em_caminho_vetado"  # igual a `stj_portal.OBTENCAO_EM_CAMINHO_VETADO` (teste confere)
_HOST = "dadosabertos.web.stj.jus.br"


def _em_api(url) -> bool:
    """O caminho decodificado e normalizado COMEÇA em `/api` (`/dataset/api/x` não é API)."""
    try:
        partes = urlsplit(url or "")
        caminho = posixpath.normpath(re.sub(r"/+", "/", unquote(partes.path))).lower()
        return (partes.hostname or "").lower().rstrip(".") == _HOST and (caminho == "/api" or caminho.startswith("/api/"))
    except ValueError:
        return False


def marcar_recibos(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS capture_marca ("
        "capture_id TEXT NOT NULL REFERENCES capture(id), "
        "marca TEXT NOT NULL, "
        "marcado_em TEXT NOT NULL DEFAULT (datetime('now')), "
        "PRIMARY KEY (capture_id, marca))"
    )
    novas: list[str] = []
    # filtro grosso no SQL (só recibos de URL do STJ); a decisão é do host e do caminho decodificado
    for id_, url, final in conn.execute(
            "SELECT id, url, final_url FROM capture WHERE LOWER(url) LIKE '%stj.jus.br%' "
            "OR LOWER(final_url) LIKE '%stj.jus.br%'").fetchall():
        if (_em_api(url) or _em_api(final)) and conn.execute(
                "INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, ?)", (id_, _MARCA)).rowcount:
            novas.append(id_)
    if novas and conn.execute("SELECT 1 FROM sqlite_master WHERE name='fts_decision'").fetchone():
        # reindexa só as decisões afetadas (com documento no recibo recém-marcado): o texto vetado sai do índice por parte
        from freoa_verifica.store.repo import rebuild_decision_index
        afetadas = sorted({r[0] for i in range(0, len(novas), 500) for r in conn.execute(
            "SELECT DISTINCT decision_id FROM decision_document WHERE capture_id IN ("  # noqa: S608 (só placeholders)
            + ",".join("?" for _ in novas[i:i + 500]) + ")", novas[i:i + 500])})
        rebuild_decision_index(conn, afetadas)


def marcar_captura(conn, capture_id, url, final_url) -> None:
    """Mesma regra de `marcar_recibos`, para o recibo recém-gravado: marca na mesma transação, e o erro propaga."""
    if not (_em_api(url) or _em_api(final_url)):
        return
    conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, ?)", (capture_id, _MARCA))  # mesma transação


def migrar(conn):
    marcar_recibos(conn)
