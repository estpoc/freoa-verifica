"""Task 6.2: revogação pela ficha, mudança por hash (não por Last-Modified), DOCX consolidado com `w:strike`.

Fixtures: DOCX consolidados reais (`cvm_resol_080_consolid_docx`); páginas de ficha e índice SINTÉTICAS
(geradas em `tests/test_c2_situacao.py::_PAGINA` e `_pagina` abaixo, propósito: situação cadastral e cabeçalhos).
Capturas reais de ficha revogada e de resposta com `Last-Modified` devem vir do instrumento (relatado).
"""

from __future__ import annotations

import hashlib
import io
import zipfile

import pytest

from freoa_verifica import situacao
from freoa_verifica.connectors import cvm_normas
from freoa_verifica.connectors.base import Candidate, Unavailable
from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
from freoa_verifica.transport import Response
from tests.fixture_util import load_fixture
from tests.test_c2_situacao import _PAGINA, _agora, _CvmFake, _indexar_cvm, svc  # noqa: F401

_REVOGADA = "<p>REVOGADA pela Resolução CVM 175, de 23 de dezembro de 2022.</p>"


def _indice(titulo: str) -> bytes:
    return (f'<html><body><div class="orderResults"><span>1 resultados encontrados</span></div>'
            f'<article><h3><a href="/legislacao/resolucoes/resol080.html">{titulo}</a></h3>'
            f'<div class="contentDesc">Dispõe sobre o registro de emissores.</div><b>29/03/2022</b></article>'
            f"</body></html>").encode("utf-8")


def test_catalogo_sem_marca_e_ficha_revogada_resulta_revogada(svc):  # noqa: F811
    rw, _, _ = _indexar_cvm(svc)
    cand = cvm_normas._parse_list_html(_indice("Resolução CVM 80"), source_id="cvm_normas", tipo="resolucoes",
                                       limite=20, q="", itens_pagina=20, pagina=1)[0]
    assert cand.metadata["situacao"] is None  # o catálogo não diz "(Revogada)"
    ficha = _PAGINA.format(titulo="Resolução CVM 80", extra=_REVOGADA).encode()
    ws = situacao.registrar_cvm(svc.conn, svc.home, _CvmFake(ficha), cand, rw)
    assert ws.situacao == "revogada"
    assert situacao.carregar(svc.conn, rw, svc.home).situacao == "revogada"


def test_catalogo_sem_marca_e_ficha_sem_revogacao_nao_e_revogada(svc):  # noqa: F811
    rw, _, _ = _indexar_cvm(svc)
    cand = Candidate("cvm_normas", "cvm:resolucoes:80", "Resolução CVM 80",
                     "https://conteudo.cvm.gov.br/legislacao/resolucoes/resol080.html")
    ficha = _PAGINA.format(titulo="Resolução CVM 80", extra="").encode()
    assert situacao.registrar_cvm(svc.conn, svc.home, _CvmFake(ficha), cand, rw).situacao == "vigente_declarada"


class _FichaComCabecalho:
    id = "cvm_normas"

    def __init__(self, body: bytes, last_modified: str):
        self.body, self.last_modified = body, last_modified

    def fetch_situacao(self, cand):
        return Response(cand.url, cand.url, 200, {"last-modified": self.last_modified}, self.body,
                        hashlib.sha256(self.body).hexdigest(), _agora(), [], "text/html")


def _reler(svc, monkeypatch, body: bytes, last_modified: str) -> dict:
    real = svc._get("cvm_normas")
    monkeypatch.setattr(real, "fetch_situacao", _FichaComCabecalho(body, last_modified).fetch_situacao)
    return svc.ressincronizar_situacao(fontes=("cvm_normas",))


def test_last_modified_diferente_com_hash_igual_e_sem_mudanca(svc, monkeypatch):  # noqa: F811
    _indexar_cvm(svc)
    monkeypatch.delenv("FV_OFFLINE")
    ficha = _PAGINA.format(titulo="Resolução CVM 80", extra=_REVOGADA).encode()
    primeira = _reler(svc, monkeypatch, ficha, "Tue, 29 Mar 2022 12:30:00 GMT")
    assert (primeira["mudadas"], primeira["sem_mudanca"]) == (0, 0)  # primeira leitura: não há anterior
    segunda = _reler(svc, monkeypatch, ficha, "Wed, 30 Mar 2022 08:00:00 GMT")
    assert (segunda["mudadas"], segunda["sem_mudanca"]) == (0, 1)
    assert segunda["revogadas"] == 1


def test_hash_diferente_e_mudanca_mesmo_com_last_modified_igual(svc, monkeypatch):  # noqa: F811
    _indexar_cvm(svc)
    monkeypatch.delenv("FV_OFFLINE")
    lm = "Tue, 29 Mar 2022 12:30:00 GMT"
    _reler(svc, monkeypatch, _PAGINA.format(titulo="Resolução CVM 80", extra="").encode(), lm)
    segunda = _reler(svc, monkeypatch, _PAGINA.format(titulo="Resolução CVM 80", extra=_REVOGADA).encode(), lm)
    assert (segunda["mudadas"], segunda["sem_mudanca"]) == (1, 0)
    assert segunda["revogadas"] == 1


def _resp(url: str, body: bytes, mime: str) -> Response:
    return Response(url, url, 200, {}, body, hashlib.sha256(body).hexdigest(), _agora(), [], mime)


def test_docx_consolidado_e_preferido_ao_pdf(monkeypatch):
    docx = load_fixture("cvm_resol_080_consolid_docx")
    pedidas = []

    def falso(url, **kw):
        pedidas.append(url)
        return _resp(url, docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    monkeypatch.setattr(cvm_normas, "connector_fetch", falso)
    c = cvm_normas.CvmNormasConnector()
    resp = c.fetch(c.resolve({"tipo": "resolucoes", "numero": 80}))
    assert pedidas == [pedidas[0]] and pedidas[0].endswith("resol080consolid.docx")
    assert not any(u.endswith(".pdf") for u in pedidas)
    assert resp.body == docx


def test_docx_consolidado_traz_rasuras_que_o_pdf_nao_tem():
    docx = load_fixture("cvm_resol_080_consolid_docx")
    xml = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode()
    assert "<w:strike" in xml
    doc = parse_cvm_docx(docx)
    assert not any(i.code == "PDF_SEM_RASURAS" for i in doc.issues)
    assert any(p.path.startswith("art") for p in doc.provisions)
    # Rasura preservada no resultado: redação histórica (riscada) e corrente, nessa ordem, no dispositivo fixado.
    prov = next(p for p in doc.provisions if p.path == "art3.par5")
    assert [(r.struck, r.order) for r in prov.redactions] == [(True, 0), (False, 1)]
    assert prov.redactions[0].text.startswith("Para fins do disposto neste artigo, o emissor é considerado pré-operacional")
    assert prov.redactions[0].text.endswith("auditada por auditor independente registrado na CVM.")
    assert "demonstração financeira anual" in prov.redactions[0].text
    assert prov.redactions[1].text == (
        "O emissor é considerado pré-operacional enquanto não apresentar receita proveniente de suas operações, "
        "em demonstração financeira auditada por auditor independente registrado na CVM.")
    assert prov.current_text() == prov.redactions[1].text
    assert sum(1 for p in doc.provisions for r in p.redactions if r.struck) == 106


def test_pdf_so_se_o_docx_faltar_explicitamente(monkeypatch):
    pedidas = []

    def falso(url, **kw):
        pedidas.append(url)
        if url.endswith(".docx"):
            raise Unavailable("http_404")
        return _resp(url, b"%PDF-1.4", "application/pdf")

    monkeypatch.setattr(cvm_normas, "connector_fetch", falso)
    c = cvm_normas.CvmNormasConnector()
    c.fetch(c.resolve({"tipo": "resolucoes", "numero": 80}))
    assert [u.rsplit("/", 1)[-1] for u in pedidas] == ["resol080consolid.docx", "resol080consolid.pdf"]

    pedidas.clear()

    def recusa(url, **kw):
        pedidas.append(url)
        raise Unavailable("http_403")

    monkeypatch.setattr(cvm_normas, "connector_fetch", recusa)
    with pytest.raises(Unavailable):
        c.fetch(c.resolve({"tipo": "resolucoes", "numero": 80}))
    assert len(pedidas) == 1  # recusa não autoriza tentar o PDF
