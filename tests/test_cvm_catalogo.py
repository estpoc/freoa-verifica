"""Task 6.1: catálogo CVM conferido (contador × enumerado, laço de paginação).

Fixtures SINTÉTICAS (geradas por `_pagina`, propósito: contador e paginação do índice por GET/POST paginado).
O índice real capturado (`cvm_index_resolucoes`) é a página estática sem `<article>` nem contador; uma captura
real da página paginada deve ser feita pelo instrumento (`scripts/capturar_fixture.py`) e relatada.
"""

from __future__ import annotations

import pytest

from freoa_verifica.connectors import cvm_normas
from freoa_verifica.connectors.base import CandidateList


@pytest.mark.parametrize("paginas", [
    [([10, 11], 4), ([12], 3)],
    [([10, 11], 3), ([12, 13], 4)],
    [([10, 11], 4), ([12, 13], None)],
    [([10, 11], None), ([12], 3)],
    [([10, 11], 6), ([12, 13], 5), ([14, 15], 6)],
], ids=["diminui", "aumenta", "desaparece", "aparece", "retorna"])
def test_contador_instavel_entre_paginas_nunca_completa(paginas):
    corpos = [_pagina(numeros, total) if total is not None else _pagina_texto(numeros, "")
              for numeros, total in paginas]
    # Cada página confere isoladamente: só a comparação entre páginas detecta a falha.
    assert all(_ler(corpo, itens_pagina=2, pagina=i).parcial_motivo is None
               for i, corpo in enumerate(corpos, 1))
    c = _Conector(corpos)
    out = c.listar_catalogo("resolucoes", itens_pagina=2, max_paginas=len(corpos))
    assert out.parcial_motivo == "contador_divergente"


def test_catalogo_guarda_get_post_e_restaura_contexto(monkeypatch):
    from freoa_verifica.connectors import guarda

    class Sess:
        def has_cookie(self, name):
            return True

    chamadas = []

    def fetch(url, **kw):
        chamadas.append((kw.get("method", "GET"), guarda.ativa()))
        pagina = sum(method == "POST" for method, _ in chamadas)
        return _pagina([10, 11] if pagina < 2 else [12], 3)

    monkeypatch.setattr(cvm_normas, "Session", Sess)
    monkeypatch.setattr(cvm_normas, "connector_fetch", fetch)
    monkeypatch.setattr(cvm_normas, "texto_do_response", lambda r: r)
    anterior = guarda.ativa()
    out = cvm_normas.CvmNormasConnector().listar_catalogo("resolucoes", itens_pagina=2)
    assert len(out) == 3
    assert [method for method, _ in chamadas] == ["GET", "POST", "GET", "POST"]
    assert all(g is not None for _, g in chamadas)
    assert all(g is chamadas[0][1] for _, g in chamadas)
    assert guarda.ativa() is anterior


def _pagina(numeros, total) -> bytes:
    """Página do índice: contador `total` e um `<article>` por número de resolução."""
    arts = "".join(
        f'<article><h3><a href="/legislacao/resolucoes/resol{n:03d}.html">Resolução CVM {n}</a></h3>'
        f'<div class="contentDesc">Ementa {n}</div><b>01/01/2022</b></article>' for n in numeros)
    html = f'<html><body><div class="orderResults"><span>{total} resultados encontrados</span></div>{arts}</body></html>'
    return html.encode("utf-8")


def _ler(body, **kw):
    return cvm_normas._parse_list_html(body, source_id="cvm_normas", tipo="resolucoes", limite=kw.pop("limite", 20),
                                       q="", **kw)


def test_contador_maior_que_enumerado_e_parcial_contador_divergente():
    out = _ler(_pagina([10, 11], 3), itens_pagina=20, pagina=1)
    assert out.parcial_motivo == "contador_divergente"


def test_contador_menor_que_enumerado_tambem_diverge():
    out = _ler(_pagina([10, 11, 12], 2), itens_pagina=20, pagina=1)
    assert out.parcial_motivo == "contador_divergente"


def test_contador_coerente_nao_marca_parcial():
    out = _ler(_pagina([10, 11], 2), itens_pagina=20, pagina=1)
    assert out.parcial_motivo is None


def test_pagina_cheia_de_um_total_maior_nao_diverge():
    out = _ler(_pagina([10, 11], 5), itens_pagina=2, pagina=1)
    assert out.parcial_motivo is None
    assert out.truncado  # mais páginas existem; isso é truncamento, não divergência


def test_ultima_pagina_espera_o_resto():
    assert _ler(_pagina([14], 5), itens_pagina=2, pagina=3).parcial_motivo is None
    assert _ler(_pagina([14, 15], 5), itens_pagina=2, pagina=3).parcial_motivo == "contador_divergente"


def test_anexos_contam_como_enumerados_embora_um_so_item_por_ato():
    arts = [("Resolução CVM 232 - Anexo A", "anexos/200/resol232A.html"), ("Resolução CVM 232", "resol232.html")]
    html = ('<html><body><div class="orderResults"><span>2 resultados encontrados</span></div>' + "".join(
        f'<article><h3><a href="/legislacao/resolucoes/{h}">{t}</a></h3></article>' for t, h in arts)
        + "</body></html>").encode()
    out = _ler(html, itens_pagina=20, pagina=1)
    assert len(out) == 1 and out.parcial_motivo is None


def test_sem_paginacao_informada_nao_confere_o_contador():
    # compatibilidade: chamadores antigos (total 175, 2 lidos) seguem só truncados
    assert _ler(_pagina([10, 11], 175)).parcial_motivo is None


class _Conector(cvm_normas.CvmNormasConnector):
    def __init__(self, paginas):
        super().__init__()
        self.paginas = paginas
        self.pedidas = []

    def _search_index(self, q, *, tipo, limite, pagina=1):
        self.pedidas.append(pagina)
        corpo = self.paginas[min(pagina, len(self.paginas)) - 1]
        return _ler(corpo, itens_pagina=limite, pagina=pagina, limite=limite)


def test_pagina_repetida_e_laco_de_paginacao():
    p1, p2 = _pagina([10, 11], 6), _pagina([12, 13], 6)
    c = _Conector([p1, p2, p2])  # a página 3 repete a 2
    out = c.listar_catalogo("resolucoes", itens_pagina=2)
    assert out.parcial_motivo == "laco_paginacao"
    assert [x.key for x in out] == [f"cvm:resolucoes:{n}" for n in (10, 11, 12, 13)]
    assert c.pedidas == [1, 2, 3]


def test_catalogo_completo_percorre_todas_as_paginas_sem_marca():
    c = _Conector([_pagina([10, 11], 5), _pagina([12, 13], 5), _pagina([14], 5)])
    out = c.listar_catalogo("resolucoes", itens_pagina=2)
    assert out.parcial_motivo is None
    assert len(out) == 5 and out.total == 5 and not out.truncado


def test_divergencia_de_uma_pagina_propaga_ao_catalogo():
    c = _Conector([_pagina([10, 11], 4), _pagina([12], 4)])  # página 2 deveria ter 2
    assert c.listar_catalogo("resolucoes", itens_pagina=2).parcial_motivo == "contador_divergente"


def test_limite_de_paginas_e_parcial_nunca_completo():
    c = _Conector([_pagina([10, 11], 100), _pagina([12, 13], 100), _pagina([14, 15], 100)])
    out = c.listar_catalogo("resolucoes", itens_pagina=2, max_paginas=2)
    assert out.truncado and len(out) == 4


def test_servico_declara_parcial_com_motivo(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica

    monkeypatch.setenv("FV_OFFLINE", "1")
    svc = Verifica(home=tmp_path)
    try:
        monkeypatch.delenv("FV_OFFLINE")
        cands = _ler(_pagina([10, 11], 3), itens_pagina=20, pagina=1)
        assert isinstance(cands, CandidateList)

        class C:
            id = "cvm_normas"

            def search(self, q, **f):
                return cands

        monkeypatch.setattr(svc, "_get", lambda _id: C())
        monkeypatch.setattr(svc, "_index_candidate_legis",
                            lambda c, cand: {"capture_id": "x", "trecho": ""})
        out = svc._buscar_normas("cvm_normas", "x", None)
        assert out["status"] == "parcial"
        assert out["motivo_parcial"] == "contador_divergente"
    finally:
        svc.close()


# --- Rodada 2 (auditoria D5) ---

def _pagina_texto(numeros, texto) -> bytes:
    arts = "".join(
        f'<article><h3><a href="/legislacao/resolucoes/resol{n:03d}.html">Resolução CVM {n}</a></h3></article>'
        for n in numeros)
    return (f'<html><body><div class="orderResults"><span>{texto}</span></div>{arts}</body></html>').encode()


def test_zero_declarado_com_artigos_e_divergente_nunca_zero_falso():
    for corpo in (_pagina([10, 11], 0), _pagina_texto([10, 11], "Nenhum resultado encontrado")):
        for kw in ({"itens_pagina": 20, "pagina": 1}, {}):
            out = _ler(corpo, **kw)
            assert out.parcial_motivo == "contador_divergente"
            assert [c.key for c in out] == ["cvm:resolucoes:10", "cvm:resolucoes:11"]


def test_zero_declarado_sem_artigos_segue_vazio_sem_marca():
    assert list(_ler(_pagina([], 0), itens_pagina=20, pagina=1)) == []
    out = _ler(_pagina_texto([], "Nenhum resultado encontrado"), itens_pagina=20, pagina=1)
    assert list(out) == [] and getattr(out, "parcial_motivo", None) is None


def test_mesmas_chaves_em_outra_ordem_e_laco_de_paginacao():
    c = _Conector([_pagina([10, 11], 4), _pagina([11, 10], 4)])
    out = c.listar_catalogo("resolucoes", itens_pagina=2)
    assert out.parcial_motivo == "laco_paginacao"
    assert len(out) == 2


def test_search_index_real_repassa_itens_e_pagina_ao_parser(monkeypatch):
    """Liga `_search_index` real (transporte dublado) à conferência: itens_pagina e pagina chegam ao parser."""
    from freoa_verifica.transport import Response  # noqa: F401

    class Sess:
        def has_cookie(self, name):
            return True

    posts = []

    class R:
        def __init__(self, body):
            self.body = body
            self.content = body
            self.final_url = "https://conteudo.cvm.gov.br/x"
            self.mime = "text/html"

    def fake_fetch(url, **k):
        if k.get("method") == "POST":
            posts.append(k["body"])
            return R(_pagina([14], 5))  # página 3 de itens=2 deveria ter 1 (ok)
        return R(b"<html><body><input name='dataInicioBound' value=''/></body></html>")

    monkeypatch.setattr(cvm_normas, "Session", lambda: Sess())
    monkeypatch.setattr(cvm_normas, "connector_fetch", fake_fetch)
    monkeypatch.setattr(cvm_normas, "texto_do_response", lambda r: r.body)
    conn = cvm_normas.CvmNormasConnector()
    ok = conn._search_index("", tipo="resolucoes", limite=2, pagina=3)
    assert ok.parcial_motivo is None  # esperado = 5 - 4 = 1
    assert b"searchPage=3" in posts[0] and b"itensPagina=2" in posts[0]
    # mesma resposta pedida como página 1: esperado 2, enumerado 1 -> diverge (prova que pagina é repassada)
    div = conn._search_index("", tipo="resolucoes", limite=2, pagina=1)
    assert div.parcial_motivo == "contador_divergente"
