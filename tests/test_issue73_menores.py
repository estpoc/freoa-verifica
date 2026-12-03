"""Issue #73 — itens menores (4a–4c)."""

from __future__ import annotations

import hashlib
import sqlite3
import time

import pytest

from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from freoa_verifica.verify import WorkKey

URL = "https://www.planalto.gov.br/ccivil_03/leis/l9998.htm"
Q = "2026-10-21T00:00:00+00:00"
K = WorkKey("federal", "lei", "9998", 2000)


def _html(meta: str = "") -> str:
    return (
        "<html><head>%s</head><body><p>LEI Nº 9.998, DE 1 DE JANEIRO DE 2000</p>"
        "<p>Art. 1º teste.</p></body></html>"
    ) % meta


def _c1252() -> bytes:
    return _html().encode("cp1252")


@pytest.mark.parametrize("lado_nulo", ["d", "o"])
def test_merge_attach_recusa_codificacao_divergente_na_mesma_tripla(tmp_path, lado_nulo):
    """4a: decisao nula em qualquer lado conflita sem alterar o destino."""
    from freoa_verifica import snapshot

    from freoa_verifica.transport import Response

    root = tmp_path

    corpo = _c1252()
    resposta = Response(URL, URL, 200, {"content-type": "text/html"}, corpo,
                        hashlib.sha256(corpo).hexdigest(), Q, [], "text/html",
                        content_type="text/html", padrao_da_fonte="planalto")
    with Verifica(root / "h") as svc:
        rw = svc.indexar_obra(
            source_id="planalto",
            work_key=K,
            document=parse_planalto(_html(), base_url=URL),
            body=corpo,
            resposta=resposta,
            url=URL,
            fetched_at=Q,
            label="x",
            content_type="text/html",
        )
        cap = svc.conn.execute("SELECT * FROM capture WHERE id=?", (rw.capture_id,)).fetchone()
        assert cap["origem_da_codificacao"] == "padrao_da_fonte_whatwg"
        assert cap["codificacao"] is not None
        svc.conn.commit()
        for nome in ("d", "o"):
            c = sqlite3.connect(str(root / (nome + ".db")))
            svc.conn.backup(c)
            c.close()
    dest = sqlite3.connect(str(root / (lado_nulo + ".db")))
    for (g,) in dest.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='capture'"
    ).fetchall():
        dest.execute(f'DROP TRIGGER "{g}"')
    dest.execute(
        "UPDATE capture SET codificacao=NULL, origem_da_codificacao=NULL"
    )
    dest.commit()
    dest.close()

    with sqlite3.connect(root / "d.db") as conn:
        antes = list(conn.iterdump())
    with pytest.raises(ValueError, match="conflito_recibo_captura"):
        snapshot._merge_attach(root / "d.db", root / "o.db")
    with sqlite3.connect(root / "d.db") as conn:
        assert list(conn.iterdump()) == antes


@pytest.mark.parametrize("cenario", ["orcamento", "circuito", "parametro", "dns", "emitida"])
def test_connector_fetch_observa_somente_requisicao_emitida(tmp_path, monkeypatch, cenario):
    from datetime import datetime, timezone
    from freoa_verifica import limites, transport
    from freoa_verifica.assistida import indicacao
    from freoa_verifica.assistida.perfis import PERFIS
    from freoa_verifica.connectors import httputil
    from freoa_verifica.connectors.base import Unavailable

    op = sorted(PERFIS["planalto"].operacoes)[0]
    pedidos = []
    class Conexao:
        def __init__(self, *a, **kw):
            pass
        def request(self, *a, **kw):
            pedidos.append(1)
            raise transport.TransportError("falha simulada depois da emissao")
        def close(self):
            pass
    breaker = transport.CircuitBreaker()
    if cenario == "circuito":
        breaker.opened_at = time.monotonic()
    monkeypatch.setattr(transport, "_circuit_breaker", lambda host: breaker)
    monkeypatch.setattr(transport, "_rate_limiter", lambda host: transport.TokenBucket(rate=100, capacity=100))
    def validar(*a, **kw):
        if cenario == "dns":
            raise transport.BlockedHost("recusa local antes da emissao")
        return "www.planalto.gov.br", "/x", "93.184.216.34"
    monkeypatch.setattr(transport, "validate_url", validar)
    monkeypatch.setattr(transport, "PinnedHTTPSConnection", Conexao)
    with Verifica(tmp_path / "h") as svc:
        indicacao.atualizar(svc.conn, op, {"planalto": {
            "em": datetime.now(timezone.utc).isoformat(), "prova": "0048", "alvo": URL,
        }})
        antes = tuple(svc.conn.execute("SELECT * FROM tentativa_assistida").fetchone())
        registro = {}
        tok = indicacao.TENTATIVAS.set(registro)
        tp = limites.PRAZO.set(time.monotonic() - 1 if cenario == "orcamento" else None)
        # Contexto externo deve sobreviver tanto a recusas quanto a emissao efetiva.
        marca_var = transport.TENTATIVA_EMITIDA
        externa = {"emitida": False}
        tm = marca_var.set(externa)
        try:
            with pytest.raises(Unavailable):
                httputil.connector_fetch(URL, hosts=frozenset({"www.planalto.gov.br"}),
                    path_prefixes=None, mimes=frozenset({"text/html"}), repeticao=0,
                    **({"max_bytes": 0} if cenario == "parametro" else {}))
            assert marca_var.get() is externa
            assert externa == {"emitida": False}
        finally:
            marca_var.reset(tm)
            indicacao.TENTATIVAS.reset(tok)
            limites.PRAZO.reset(tp)
        if cenario == "emitida":
            assert pedidos == [1]
            assert registro["planalto"]["prova"] is None
        else:
            assert pedidos == []
            assert registro == {}
        indicacao.atualizar(svc.conn, op, registro)
        depois = tuple(svc.conn.execute("SELECT * FROM tentativa_assistida").fetchone())
        if cenario != "emitida":
            assert depois == antes


def test_listar_fontes_sem_terminal_interativo_marca_requer_terminal(
    tmp_path, monkeypatch
):
    """4c: sem TTY, perfis assistidos expõem requer_terminal; habilitado permanece true."""
    monkeypatch.setattr(
        "freoa_verifica.assistida.terminal.interativo", lambda: False
    )
    with Verifica(tmp_path / "h") as svc:
        fontes = {f["id"]: f for f in svc.listar_fontes()["fontes"]}
    assert fontes["planalto"]["sessao_assistida"] == "requer_terminal"
    assert fontes["normas_leg"]["sessao_assistida"] == "requer_terminal"
    assert fontes["planalto"]["cobertura"]["acesso"]["assistido"]["habilitado"] is True
    assert fontes["normas_leg"]["cobertura"]["acesso"]["assistido"]["habilitado"] is True
    assert fontes["stf"]["sessao_assistida"] == "nao_aplicavel"