"""Issue #73 — itens menores (4a–4c)."""

from __future__ import annotations

import sqlite3
import tempfile
import time
from pathlib import Path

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


def test_merge_attach_recusa_codificacao_divergente_na_mesma_tripla(tmp_path):
    """4a: destino com decisão nula × pacote com interpretação 0099 → conflito_recibo_captura."""
    from freoa_verifica import snapshot

    root = Path(tempfile.mkdtemp(dir=tmp_path))
    with Verifica(root / "h") as svc:
        svc.indexar_obra(
            source_id="planalto",
            work_key=K,
            document=parse_planalto(_html(), base_url=URL),
            body=_c1252(),
            url=URL,
            fetched_at=Q,
            label="x",
            content_type="text/html",
        )
        svc.conn.commit()
        for nome in ("d", "o"):
            c = sqlite3.connect(str(root / (nome + ".db")))
            svc.conn.backup(c)
            c.close()
    dest = sqlite3.connect(str(root / "d.db"))
    for (g,) in dest.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='capture'"
    ).fetchall():
        dest.execute(f'DROP TRIGGER "{g}"')
    dest.execute(
        "UPDATE capture SET codificacao=NULL, origem_da_codificacao=NULL"
    )
    dest.commit()
    dest.close()

    with pytest.raises(ValueError, match="conflito_recibo_captura"):
        snapshot._merge_attach(root / "d.db", root / "o.db")


def test_connector_fetch_sem_transporte_nao_observa_tentativa(tmp_path):
    """4b: Unavailable(orcamento) antes do transporte não registra nem apaga prova 0048."""
    from freoa_verifica.assistida import indicacao
    from freoa_verifica.assistida.perfis import PERFIS
    from freoa_verifica.connectors import httputil
    from freoa_verifica.connectors.base import Unavailable
    from freoa_verifica import limites

    op = sorted(PERFIS["planalto"].operacoes)[0]
    chamadas: list[int] = []
    orig = httputil.transport_fetch
    httputil.transport_fetch = lambda *a, **k: chamadas.append(1) or orig(*a, **k)
    try:
        with Verifica(tmp_path / "h") as svc:
            agora = __import__("datetime").datetime.now(
                __import__("datetime").timezone.utc
            ).isoformat()
            indicacao.atualizar(
                svc.conn,
                op,
                {
                    "planalto": {
                        "em": agora,
                        "prova": "0048",
                        "alvo": "https://www.planalto.gov.br/ccivil_03/leis/l6404.htm",
                    }
                },
            )
            antes = dict(
                svc.conn.execute(
                    "SELECT em,prova,alvo FROM tentativa_assistida WHERE fonte='planalto' AND operacao=?",
                    (op,),
                ).fetchone()
            )
            registro: dict = {}
            tok = indicacao.TENTATIVAS.set(registro)
            tp = limites.PRAZO.set(time.monotonic() - 1)
            try:
                with pytest.raises(Unavailable, match="orcamento"):
                    httputil.connector_fetch(
                        "https://www.planalto.gov.br/ccivil_03/leis/l6404.htm",
                        hosts=frozenset({"www.planalto.gov.br"}),
                        path_prefixes=None,
                        mimes=frozenset({"text/html"}),
                    )
            finally:
                indicacao.TENTATIVAS.reset(tok)
                limites.PRAZO.reset(tp)
            assert chamadas == []
            assert registro == {}
            indicacao.atualizar(svc.conn, op, registro)
            depois = dict(
                svc.conn.execute(
                    "SELECT em,prova,alvo FROM tentativa_assistida WHERE fonte='planalto' AND operacao=?",
                    (op,),
                ).fetchone()
            )
            assert depois["prova"] == "0048"
            assert indicacao.indicacao("planalto", op, depois) is not None
            assert antes["prova"] == "0048"
    finally:
        httputil.transport_fetch = orig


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