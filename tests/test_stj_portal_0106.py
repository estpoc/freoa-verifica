"""Task 0.1 (decisão 0106, itens 2 e 3): listagem do portal de dados abertos do STJ pelo HTML, sempre pelo `StjPortao`.

Sem rede: o transporte do portão é falso e o relógio também (nada dorme). A página do conjunto é INVENTADA
(`stj_portal_conjunto_sintetico`, categoria `sintetica`); a conferência do molde com o portal real fica com os mantenedores.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from types import SimpleNamespace

import pytest

from freoa_verifica.connectors import stj as stj_mod
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.stj import StjConnector
from freoa_verifica.connectors.stj_portal import (
    HOST, LISTAGEM_INESPERADA, ROBOTS_VETA_API, RecursoPortal, recursos_da_pagina)
from freoa_verifica.semente import SyncState
from freoa_verifica.service import Verifica
from freoa_verifica.store.db import apply_migrations
from tests import stj_portal_helper as ph
from tests.fixture_util import load_fixture

_CRIAR_PORTAO_REAL = stj_mod._criar_portao  # a fábrica de produção, antes do `conftest` trocá-la em cada teste
PAGINA = f"https://{HOST}/dataset/{ph.CONJUNTO}"
OUTRO = "outro-conjunto-ficticio"


def _pagina(corpo=None, mime="text/html", status=200):
    return ph.resposta(PAGINA, load_fixture("stj_portal_conjunto_sintetico") if corpo is None else corpo, mime, status)


def _recursos(corpo=None, **kw):
    return recursos_da_pagina(_pagina(corpo, **kw), ph.CONJUNTO)


def _montar(monkeypatch, tmp_path, *, falhas=None, paginas=None, **kw):
    """Portal inventado atrás do portão: anota os pedidos na ordem (`robots` e `conteudo`) e as esperas do relógio."""
    falhas = falhas or {}
    paginas = paginas or {PAGINA: load_fixture("stj_portal_conjunto_sintetico")}

    def conteudo(url, **opcoes):
        if url in falhas:
            raise falhas[url]
        if url in paginas:
            return ph.resposta(url, paginas[url], "text/html")
        nome = url.rsplit("/", 1)[-1]
        if nome.endswith(".csv"):
            return ph.resposta(url, load_fixture(f"stj_precedentes_{nome[:-4].lower()}"), "text/csv")
        corpo = json.dumps([{"id": f"{nome}-a", "ementa": f"Ementa inventada de {nome}"}]).encode()
        return ph.resposta(url, corpo, "application/json")

    pedidos: list[tuple[str, str]] = []
    relogio = ph.instalar(monkeypatch, tmp_path / "portao-do-teste", conteudo=conteudo, pedidos=pedidos, **kw)
    return SimpleNamespace(pedidos=pedidos, relogio=relogio, conector=StjConnector(tmp_path / "stj.sqlite"),
                           conteudos=lambda: [u for t, u in pedidos if t == "conteudo"])


# ---- a listagem a partir da fixture inventada -------------------------------------------------------------------------------
def test_fixture_inventada_e_reproduzivel_pelo_gerador():
    assert load_fixture("stj_portal_conjunto_sintetico") == ph.pagina_sintetica()


def test_listagem_da_fixture_traz_recursos_nomes_e_uuids():
    recursos = _recursos()
    assert [(r.id, r.nome, r.formato) for r in recursos] == list(ph.ITENS)
    assert all(isinstance(r, RecursoPortal) and r.tamanho is None and r.data_declarada is None for r in recursos)
    for r in recursos:
        assert r.url == f"https://{HOST}/dataset/{ph.PACOTE}/resource/{r.id}/download/{r.nome}"
    assert not any("/api/" in r.url for r in recursos)  # os links de API da página (dentro e fora dos itens) são ignorados


# ---- falha fechada: página inesperada é indisponibilidade com motivo, nunca lista vazia -----------------------------
_URL = f"https://{HOST}/dataset/p/resource/00000000-0000-4000-8000-000000000009/download/a.json"
_URL_B = _URL.replace("a.json", "b.json")


def _item(*hrefs):
    return '<li class="resource-item">' + "".join(f'<a href="{h}">x</a>' for h in hrefs) + "</li>"


def _html(*itens):
    return ('<html><body><ul class="resource-list">' + "".join(itens) + "</ul></body></html>").encode()


_RUINS = {
    "sem_itens": _html(),
    "pagina_de_manutencao": b"<html><body><h1>Em manutencao</h1></body></html>",
    "item_sem_download": _html(_item("/dataset/p/resource/x")),
    "item_com_dois_downloads": _html(_item(_URL, _URL_B)),
    "download_em_outro_host": _html(_item(_URL.replace(HOST, "outro.exemplo"))),
    "download_com_consulta": _html(_item(_URL + "?x=1")),
    "download_em_http": _html(_item(_URL.replace("https:", "http:"))),
    "link_so_de_api": _html(_item(f"https://{HOST}/api/3/action/resource_show")),
    "recurso_repetido": _html(_item(_URL), _item(_URL)),
    "download_uuid_invalido": _html(_item(_URL.replace("00000000-0000-4000-8000-000000000009", "xyz"))),
    "download_sem_nome": _html(_item(_URL.rsplit("/", 1)[0] + "/")),
    "download_caminho_alterado": _html(_item(_URL.replace("/resource/", "/recurso/"))),
    "href_malformado": _html(_item("http://[::1/x")),
    "html_vazio": b"",
}


@pytest.mark.parametrize("nome", sorted(_RUINS))
def test_pagina_inesperada_e_unavailable_com_motivo_e_nunca_lista_vazia(nome):
    with pytest.raises(Unavailable) as exc:
        _recursos(_RUINS[nome])
    assert exc.value.reason == LISTAGEM_INESPERADA and exc.value.evidencia.get("motivo")


@pytest.mark.parametrize("mime,status", [("text/plain", 200), ("application/json", 200), ("text/html", 404), ("text/html", 503)])
def test_resposta_que_nao_e_a_pagina_html_e_unavailable(mime, status):
    with pytest.raises(Unavailable) as exc:
        _recursos(mime=mime, status=status)
    assert exc.value.reason == LISTAGEM_INESPERADA


# ---- `/api/` recusado antes de qualquer rede ------------------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    f"https://{HOST}/api/3/action/package_show?id=x", f"https://{HOST}/API/3/action/package_show", f"https://{HOST}/api",
    f"https://{HOST}/dataset/%2e%2e/api/3/action/x", f"https://{HOST}/dataset/x%2Fapi%2F3", f"https://{HOST}/dataset/../api/x"])
def test_url_api_recusada_antes_da_rede(monkeypatch, tmp_path, url):
    p = _montar(monkeypatch, tmp_path)
    with pytest.raises(Unavailable) as exc:
        p.conector._obter(url)
    assert exc.value.reason == ROBOTS_VETA_API
    assert p.pedidos == []  # nem o robots foi pedido


@pytest.mark.parametrize("conjunto", ["api/3/action/package_show", "../api/x", "x/api/y", "%2Fapi%2Fx", "API/x"])
def test_conjunto_com_api_recusado_antes_da_rede(monkeypatch, tmp_path, conjunto):
    p = _montar(monkeypatch, tmp_path)
    with pytest.raises(Unavailable) as exc:
        p.conector.listar_recursos(conjunto)
    assert exc.value.reason == ROBOTS_VETA_API and p.pedidos == []


@pytest.mark.parametrize("conjunto", ["", "Maiusculas", "com espaco", "x?y=1", "x#y", "-comeca-com-hifen", "a" * 200])
def test_nome_de_conjunto_invalido_nao_chega_a_rede(monkeypatch, tmp_path, conjunto):
    p = _montar(monkeypatch, tmp_path)
    with pytest.raises(Unavailable):
        p.conector.listar_recursos(conjunto)
    assert p.pedidos == []


# ---- a listagem passa pelo StjPortao: robots antes, intervalo, teto -----------------------------------------------------
def test_listagem_le_o_robots_antes_da_pagina_e_espera_o_intervalo(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path)
    recursos = p.conector.listar_recursos(ph.CONJUNTO)
    assert [r["name"] for r in recursos] == [n for _, n, _ in ph.ITENS]
    assert p.pedidos == [("robots", f"https://{HOST}/robots.txt"), ("conteudo", PAGINA)]
    assert p.relogio.dormidos == [10.0]  # do fim do robots ao início da página
    p.conector.listar_recursos(ph.CONJUNTO)  # robots guardado e válido: não é lido de novo; o intervalo vale outra vez
    assert [t for t, _ in p.pedidos] == ["robots", "conteudo", "conteudo"] and p.relogio.dormidos == [10.0, 10.0]


def test_crawl_delay_maior_que_dez_segundos_prevalece(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, robots=b"User-agent: *\nDisallow: /api/\nCrawl-Delay: 15\n")
    p.conector.listar_recursos(ph.CONJUNTO)
    assert p.relogio.dormidos == [15.0]


def test_teto_diario_do_portao_vale_para_a_listagem(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, teto_diario=2)  # robots + página esgotam o dia
    p.conector.listar_recursos(ph.CONJUNTO)
    with pytest.raises(Unavailable) as exc:
        p.conector.listar_recursos(ph.CONJUNTO)
    assert exc.value.reason == "teto_diario" and len(p.pedidos) == 2


def test_robots_que_veta_dataset_recusa_a_listagem_sem_pedir_a_pagina(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, robots=b"User-agent: *\nDisallow: /dataset/\n")
    with pytest.raises(Unavailable) as exc:
        p.conector.listar_recursos(ph.CONJUNTO)
    assert exc.value.reason == "robots_recusa" and p.conteudos() == []


def test_robots_com_resposta_4xx_e_inconclusivo_e_fecha_a_listagem(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, robots_status=404)
    with pytest.raises(Unavailable) as exc:
        p.conector.listar_recursos(ph.CONJUNTO)
    assert exc.value.reason.startswith("robots") and p.conteudos() == []


def test_pagina_inesperada_pelo_portao_e_unavailable(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, paginas={PAGINA: b"<html><body>nada</body></html>"})
    with pytest.raises(Unavailable) as exc:
        p.conector.listar_recursos(ph.CONJUNTO)
    assert exc.value.reason == LISTAGEM_INESPERADA


# ---- sync pela listagem ---------------------------------------------------------------------------------------------
def test_sync_pela_listagem_nao_pede_api_e_espera_dez_segundos_entre_pedidos(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path)
    assert p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False) == 3  # só os JSON mensais: o zip e o csv ficam de fora
    assert p.pedidos[0] == ("robots", f"https://{HOST}/robots.txt") and p.pedidos[1] == ("conteudo", PAGINA)
    baixados = p.conteudos()[1:]
    assert sorted(u.rsplit("/", 1)[-1] for u in baixados) == ["20260731.json", "20260831.json", "20260930.json"]
    assert not any("/api/" in u for _, u in p.pedidos)
    assert p.relogio.dormidos == [10.0] * (len(p.pedidos) - 1)  # toda requisição ao host, a 10 s da anterior


def test_sync_para_apos_desafio_sem_pedir_o_resto(monkeypatch, tmp_path):
    primeiro = f"https://{HOST}/dataset/{ph.PACOTE}/resource/{ph.ITENS[0][0]}/download/{ph.ITENS[0][1]}"
    p = _montar(monkeypatch, tmp_path, falhas={primeiro: Unavailable("desafio", "ambiental_desafio", {"status": 403})})
    db = sqlite3.connect(":memory:")
    apply_migrations(db)
    p.conector.sync_state = SyncState(db)
    with pytest.raises(Unavailable) as exc:
        p.conector.sync(orgaos=[ph.CONJUNTO, OUTRO], precedentes=True)
    assert exc.value.categoria == "ambiental_desafio"
    assert p.conteudos() == [PAGINA, primeiro]  # nem os outros meses, nem o outro conjunto, nem os precedentes


def test_sync_para_quando_o_portao_bloqueia_o_host(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, robots=b"User-agent: *\nDisallow: /dataset/\n")
    db = sqlite3.connect(":memory:")
    apply_migrations(db)
    p.conector.sync_state = SyncState(db)
    with pytest.raises(Unavailable):
        p.conector.sync(orgaos=[ph.CONJUNTO, OUTRO], precedentes=True)
    assert p.conteudos() == [] and [k for k, _ in p.conector.last_failures] == [f"package:{ph.CONJUNTO}"]


def test_health_pela_listagem_pede_a_pagina_e_o_documento_sem_api(monkeypatch, tmp_path):
    pagina = load_fixture("stj_portal_conjunto_sintetico")
    urls = {f"https://{HOST}/dataset/{nome}": pagina for nome in (stj_mod._ESPELHOS[0], stj_mod._ESPELHOS[4])}
    inexistente = f"https://{HOST}/dataset/fv-pacote-inexistente-xyz"
    p = _montar(monkeypatch, tmp_path, paginas=urls, falhas={inexistente: Unavailable("http_404")})
    sondas = {s.name: (s.status, s.detail) for s in p.conector.health().probes}
    assert [s[0] for s in sondas.values()] == ["ok", "ok", "ok"], sondas
    assert not any("/api/" in u for _, u in p.pedidos)
    assert p.conteudos()[-1] == inexistente  # a sonda negativa vai por último (a recusa da fonte bloquearia o resto)
    assert p.relogio.dormidos and set(p.relogio.dormidos) == {10.0}
    p.conector.listar_recursos(stj_mod._ESPELHOS[0])  # a recusa da sonda negativa não bloqueia o portão do conector


def test_health_nao_declara_ok_o_que_o_portao_recusou(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, robots=b"User-agent: *\nDisallow: /dataset/\n")
    relatorio = p.conector.health()
    assert all(s.status != "ok" for s in relatorio.probes), relatorio.probes
    assert p.conteudos() == []


# ---- rodada 2: transição CKAN -> HTML, precedentes, escopo do portão ------------------------------------------------------
def _com_estado(p):
    db = sqlite3.connect(":memory:")
    apply_migrations(db)
    p.conector.sync_state = SyncState(db)
    return db


def _json_da_pagina():
    return [r for r in recursos_da_pagina(_pagina(), ph.CONJUNTO) if r.formato == "JSON"]


def test_checkpoint_de_metadados_ckan_nao_causa_recarga_na_transicao_para_html(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path)
    _com_estado(p)
    ckan = [{"id": r.id, "name": r.nome, "format": r.formato, "url": r.url, "last_modified": "2026-09-01T00:00:00",
             "size": 123, "hash": "abc"} for r in _json_da_pagina()]
    html, epoca = p.conector.listar_recursos, {"ckan": True}
    monkeypatch.setattr(p.conector, "listar_recursos",
                        lambda pid, portao=None: ckan if epoca["ckan"] else html(pid, portao))  # CKAN, depois HTML
    assert p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False) == 3 and len(p.conteudos()) == 3
    p.pedidos.clear()
    epoca["ckan"] = False  # agora pelo HTML, que não declara esses metadados
    base = f"https://{HOST}/dataset/{ph.PACOTE}/resource"
    assert p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False) == 0  # mesmos bytes: só carimba a revalidação
    # só a página e as duas revalidações obrigatórias (2 meses recentes); o terceiro mês é preservado
    assert p.conteudos() == [PAGINA, f"{base}/{ph.ITENS[0][0]}/download/20260930.json",
                             f"{base}/{ph.ITENS[1][0]}/download/20260831.json"]


def test_metadado_que_o_html_declara_e_mudou_invalida_o_checkpoint(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path)
    _com_estado(p)
    r0 = [{"id": r.id, "name": r.nome, "format": r.formato, "url": r.url, "size": 1} for r in _json_da_pagina()]
    monkeypatch.setattr(p.conector, "listar_recursos", lambda pid, portao=None: r0)
    p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    p.pedidos.clear()
    r1 = [dict(r, size=2) for r in r0]  # a fonte passa a declarar outro tamanho: nada é preservado
    monkeypatch.setattr(p.conector, "listar_recursos", lambda pid, portao=None: r1)
    p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    assert len(p.conteudos()) == 3


def _pagina_precedentes(nomes):
    itens = tuple((f"00000000-0000-4000-8000-0000000000{i:02d}", n, "CSV") for i, n in enumerate(nomes, 10))
    return {f"https://{HOST}/dataset/precedentes-qualificados": ph.pagina_sintetica(itens)}


@pytest.mark.parametrize("nomes", [("temas.csv", "processos.csv"), ("Temas.csv", "Processos.csv")])
def test_precedentes_da_pagina_html_ao_indice_sem_mock_da_listagem(monkeypatch, tmp_path, nomes):
    p = _montar(monkeypatch, tmp_path, paginas=_pagina_precedentes(nomes))
    assert p.conector.sync(orgaos=["precedentes-qualificados"]) == 4
    assert [h.key for h in p.conector.search("Cancelado")] == ["tema:479"]
    assert not any("/api/" in u for _, u in p.pedidos)


def test_precedentes_com_nome_duplicado_ambiguo_e_unavailable(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, paginas=_pagina_precedentes(("temas.csv", "Temas.csv", "processos.csv")))
    with pytest.raises(Unavailable, match="stj_precedentes_recurso_ambiguo"):
        p.conector.sync(orgaos=["precedentes-qualificados"])
    assert len(p.conteudos()) == 1  # só a página; nenhum CSV foi pedido


def _urls_json():
    return [r.url for r in sorted(_json_da_pagina(), key=lambda r: r.nome, reverse=True)]


@pytest.mark.parametrize("falha", [Unavailable("http_404"), OSError("disco")], ids=["residual_do_escopo", "falha_local_terminal"])
def test_sync_encerra_a_rodada_na_primeira_condicao_terminal_e_preserva_os_checkpoints_seguintes(monkeypatch, tmp_path, falha):
    urls = _urls_json()
    p = _montar(monkeypatch, tmp_path, falhas={urls[0]: falha})
    db = _com_estado(p)
    with pytest.raises(Unavailable):
        p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    assert p.conteudos() == [PAGINA, urls[0]]
    chaves = [r[0] for r in db.execute("SELECT chave FROM sync_state WHERE fonte='stj_resource'")]
    assert not any(str(i) in c for c in chaves for i in (ph.ITENS[1][0], ph.ITENS[2][0]))  # os seguintes nem foram marcados


def test_cada_operacao_abre_o_proprio_escopo_do_portao_com_o_limite_certo(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path)
    original, criados = stj_mod._criar_portao, []

    def espiao(conector, max_bytes=30 * 1024 * 1024):
        criados.append(max_bytes)
        return original(conector, max_bytes)

    monkeypatch.setattr(stj_mod, "_criar_portao", espiao)
    p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    p.conector.listar_recursos(ph.CONJUNTO)
    p.conector._obter(f"https://{HOST}/dataset/x/resource/00000000-0000-4000-8000-000000000001/download/a.json")
    assert criados == [40 * 1024 * 1024] * 2 + [30 * 1024 * 1024] * 2 and p.conector._portao is None


def test_sonda_negativa_so_aceita_a_ausencia_oficial(monkeypatch, tmp_path):
    inexistente = f"https://{HOST}/dataset/fv-pacote-inexistente-xyz"
    p = _montar(monkeypatch, tmp_path, paginas={inexistente: b"<html><body>qualquer coisa</body></html>"})
    negativa = {s.name: s.status for s in p.conector.health().probes}["negativo"]
    assert negativa == "unavailable"  # HTML inesperado não é "não encontrado"


# ---- rodada 3 ---------------------------------------------------------------------------------------------------------
def _itens_do(slug):
    h = hashlib.sha256(slug.encode()).hexdigest()
    nomes = (("temas.csv", "CSV"), ("processos.csv", "CSV")) if slug == "precedentes-qualificados" else \
        tuple((n, f) for _, n, f in ph.ITENS)
    return tuple((f"{h[:8]}-0000-4000-8000-{i:012d}", n, f) for i, (n, f) in enumerate(nomes, 1))


def _pagina_de(slug):
    pacote = "00000000-0000-4000-8000-" + hashlib.sha256(slug.encode()).hexdigest()[:12]  # recursos próprios por conjunto
    return ph.pagina_sintetica(_itens_do(slug), pacote=pacote)


_SEM_ARQUIVO_INVENTADO = ('<li class="resource-item" data-id="00000000-0000-4000-8000-0000000000{n:02d}">'
                          '<a class="heading" href="#">Recurso sem nome</a></li>\n')


def _servidor(pedidos_json, pulados=None, pagina_ruim=None):
    """Portal inventado para qualquer conjunto: página própria, JSON/CSV conforme o nome; anota os downloads.
    `pulados` {conjunto: n} acrescenta n itens sem download à página; `pagina_ruim` é um conjunto cuja página não é HTML."""
    def conteudo(url, **kw):
        caminho = url.split(HOST, 1)[1]
        if "/download/" not in caminho:
            slug = caminho.rsplit("/", 1)[-1]
            if slug == pagina_ruim:
                return ph.resposta(url, b"manutencao", "text/plain")
            html = _pagina_de(slug).decode("utf-8")
            extra = "".join(_SEM_ARQUIVO_INVENTADO.format(n=i) for i in range((pulados or {}).get(slug, 0)))
            return ph.resposta(url, html.replace("    </ul>\n  </section>", extra + "    </ul>\n  </section>", 1).encode("utf-8"), "text/html")
        nome = caminho.rsplit("/", 1)[-1]
        pedidos_json.append(nome)
        if nome.endswith(".csv"):
            return ph.resposta(url, load_fixture(f"stj_precedentes_{nome[:-4].lower()}"), "text/csv")
        return ph.resposta(url, json.dumps([{"id": f"{caminho}-a", "ementa": f"Ementa de {caminho}"}]).encode(), "application/json")
    return conteudo


def test_sync_comum_pela_fachada_em_processo_novo_nao_recarrega_os_meses(monkeypatch, tmp_path):
    baixados: list[str] = []
    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=_servidor(baixados), pedidos=pedidos)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path / "home")
    antigo = svc._get("stj")

    def ckan(pkg, portao=None):  # época do CKAN: os checkpoints guardam metadados que o HTML não traz
        return [{"id": r.id, "name": r.nome, "format": r.formato, "url": r.url, "size": 10, "last_modified": "2026-09-01T00:00:00"}
                for r in recursos_da_pagina(ph.resposta(f"https://{HOST}/dataset/{pkg}", _pagina_de(pkg), "text/html"), pkg)]

    monkeypatch.setattr(antigo, "listar_recursos", ckan)
    antigo.sync_state, antigo.resource_dir = SyncState(svc.conn), svc.home / "stj-resources"  # como a semente da época
    antigo.sync(precedentes=False)
    assert not antigo.last_failures, antigo.last_failures
    orgaos = len([p for p in stj_mod._ESPELHOS if p != stj_mod._PRECEDENTES])
    assert orgaos > 1 and len([n for n in baixados if n.endswith(".json")]) == 3 * orgaos
    svc.conn.commit()
    baixados.clear()
    svc2 = Verifica(tmp_path / "home")  # processo novo: conector novo, sem estado injetado à mão
    assert svc2._get("stj") is not antigo and svc2._get("stj").sync_state is None
    out = svc2.sincronizar(fontes=["stj"])
    assert out["fontes"][0]["status"] in ("ok", "parcial"), out
    # por órgão só as duas revalidações obrigatórias (2 meses recentes); o terceiro mês é preservado
    assert sorted(n for n in baixados if n.endswith(".json")) == sorted(["20260930.json", "20260831.json"] * orgaos)
    assert _paginas_de_espelhos(pedidos) == orgaos  # uma página por órgão, nenhuma a mais


def _paginas_de_espelhos(pedidos):
    return len([u for k, u in pedidos if k == "conteudo" and "/download/" not in u and not u.endswith(stj_mod._PRECEDENTES)])


def _candidato(sha, url, quando="2026-12-11T12:00:00+00:00"):
    from freoa_verifica.connectors.base import Candidate
    return Candidate(source_id="stj", key="k", title="t", snippet=None, metadata={
        "_resource_sha256": sha, "_resource_kind": "json", "_resource_url": url, "_resource_fetched_at": quando})


@pytest.mark.parametrize("ordem", ["permitido_depois_vetado", "vetado_depois_permitido"])
def test_fetch_com_o_mesmo_corpo_recusa_url_em_api_antes_do_cache_e_nao_troca_a_obtencao(monkeypatch, tmp_path, ordem):
    p = _montar(monkeypatch, tmp_path)
    c = p.conector
    c.resource_dir = tmp_path / "recursos"
    c.resource_dir.mkdir()
    corpo = b'[{"id": 1}]'
    sha = hashlib.sha256(corpo).hexdigest()
    (c.resource_dir / f"{sha}.json").write_bytes(corpo)
    ok = _candidato(sha, f"https://{HOST}/dataset/p/resource/r/download/20260101.json")
    ok2 = _candidato(sha, f"https://{HOST}/dataset/p/resource/s/download/20260102.json", "2026-12-12T12:00:00+00:00")
    vetado = _candidato(sha, f"https://{HOST}/api/3/action/x.json")
    if ordem == "vetado_depois_permitido":
        with pytest.raises(Unavailable):
            c.fetch(vetado)
    primeiro = c.fetch(ok)
    assert primeiro.url == ok.metadata["_resource_url"]
    with pytest.raises(Unavailable) as exc:
        c.fetch(vetado)  # mesmo SHA em cache, URL vetada: recusa, não devolve o recibo permitido nem constrói um vetado
    assert exc.value.reason == "robots_vetado_api"
    outro = c.fetch(ok2)  # mesmo SHA, outra obtenção (URL e instante): recibo próprio
    assert (outro.url, outro.fetched_at) == (ok2.metadata["_resource_url"], ok2.metadata["_resource_fetched_at"])
    assert c.fetch(ok).url == ok.metadata["_resource_url"]


def test_precedentes_sem_um_dos_csv_nao_baixa_o_outro(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, paginas=_pagina_precedentes(("temas.csv",)))
    with pytest.raises(Unavailable, match="stj_precedentes_recurso_ausente"):
        p.conector.sync(orgaos=["precedentes-qualificados"])
    assert [u for k, u in p.pedidos if k == "conteudo" and u.endswith(".csv")] == []


def test_excecao_inesperada_com_estado_ativo_encerra_a_rodada(monkeypatch, tmp_path):
    urls = _urls_json()
    p = _montar(monkeypatch, tmp_path, falhas={urls[0]: RuntimeError("inesperado")})
    db = _com_estado(p)
    with pytest.raises(RuntimeError):
        p.conector.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    assert p.conteudos() == [PAGINA, urls[0]]  # nenhum recurso seguinte foi pedido
    chaves = [r[0] for r in db.execute("SELECT chave FROM sync_state WHERE fonte='stj_resource'")]
    assert not any(ph.ITENS[1][0] in c or ph.ITENS[2][0] in c for c in chaves)


# ---- rodada 4 ---------------------------------------------------------------------------------------------------------


def _probes(rel):
    return {s.name: (s.status, s.detail) for s in rel.probes}


@pytest.mark.parametrize("falha", ["404", "excecao"])
def test_health_encerra_sem_novo_pedido_e_sonda_nao_feita_nunca_e_ok(monkeypatch, tmp_path, falha):
    baixados: list = []
    base = _servidor(baixados)
    positiva = f"https://{HOST}/dataset/{stj_mod._ESPELHOS[0]}"

    def conteudo(url, **kw):
        if url == positiva:
            if falha == "excecao":
                raise RuntimeError("inesperado")
            return ph.resposta(url, b"", "text/html", 404)
        return base(url, **kw)

    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=conteudo, pedidos=pedidos)
    sondas = _probes(StjConnector(tmp_path / "stj.sqlite").health())
    assert [u for k, u in pedidos if k == "conteudo"] == [positiva] and baixados == []
    assert sondas["negativo"] == ("unavailable", "nao_consultada") and sondas["documento"][0] == "unavailable"


def test_sonda_negativa_ok_so_quando_a_pagina_inexistente_foi_pedida_e_deu_404(monkeypatch, tmp_path):
    inexistente = f"https://{HOST}/dataset/fv-pacote-inexistente-xyz"
    base = _servidor([])
    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", pedidos=pedidos,
                conteudo=lambda url, **kw: ph.resposta(url, b"", "text/html", 404) if url == inexistente else base(url, **kw))
    sondas = _probes(StjConnector(tmp_path / "stj.sqlite").health())
    assert sondas["negativo"][0] == "ok" and inexistente in [u for _, u in pedidos]


def test_sonda_negativa_nao_consultada_apos_bloqueio_do_escopo_nunca_e_ok(monkeypatch, tmp_path):
    documento = f"https://{HOST}/dataset/{stj_mod._ESPELHOS[4]}"
    inexistente = f"https://{HOST}/dataset/fv-pacote-inexistente-xyz"
    base = _servidor([])
    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", pedidos=pedidos,
                conteudo=lambda url, **kw: ph.resposta(url, b"", "text/html", 404) if url == documento else base(url, **kw))
    sondas = _probes(StjConnector(tmp_path / "stj.sqlite").health())
    assert sondas["documento"][0] == "unavailable" and sondas["negativo"] == ("unavailable", "nao_consultada")
    assert inexistente not in [u for _, u in pedidos]


def test_health_qualquer_excecao_encerra_sem_novo_pedido(monkeypatch, tmp_path):
    documento = f"https://{HOST}/dataset/{stj_mod._ESPELHOS[4]}"
    base = _servidor([])

    def conteudo(url, **kw):
        if url == documento:
            raise RuntimeError("inesperado")
        return base(url, **kw)

    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=conteudo, pedidos=pedidos)
    sondas = _probes(StjConnector(tmp_path / "stj.sqlite").health())
    assert sondas["documento"][0] == "unavailable" and sondas["negativo"] == ("unavailable", "nao_consultada")
    assert not any("fv-pacote-inexistente" in u for _, u in pedidos)


def test_health_404_persistido_da_url_negativa_nao_e_ok_no_segundo_health(monkeypatch, tmp_path):
    inexistente = f"https://{HOST}/dataset/fv-pacote-inexistente-xyz"
    base = _servidor([])
    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", pedidos=pedidos,
                conteudo=lambda url, **kw: ph.resposta(url, b"", "text/html", 404) if url == inexistente else base(url, **kw))
    assert _probes(StjConnector(tmp_path / "a.sqlite").health())["negativo"][0] == "ok"
    pedidos.clear()
    segundo = _probes(StjConnector(tmp_path / "b.sqlite").health())  # mesmo home do portão: o 404 está persistido
    assert inexistente not in [u for _, u in pedidos]
    assert segundo["negativo"] == ("unavailable", "nao_consultada")


def test_health_erro_de_leitura_do_indice_encerra_sem_pedido_nem_download(monkeypatch, tmp_path):
    base = _servidor([])
    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=lambda url, **kw: base(url, **kw), pedidos=pedidos)
    indice = tmp_path / "stj.sqlite"
    indice.write_bytes(b"isto nao e um banco sqlite" * 50)  # índice ilegível: antes virava zero e disparava download
    sondas = _probes(StjConnector(indice).health())
    positiva = f"https://{HOST}/dataset/{stj_mod._ESPELHOS[0]}"
    assert [u for k, u in pedidos if k == "conteudo"] == [positiva]  # só a sonda positiva; nenhum JSON, nenhuma negativa
    assert sondas["documento"][0] == "unavailable" and sondas["negativo"] == ("unavailable", "nao_consultada")


def test_sonda_negativa_consultada_com_erro_que_nao_e_ausencia_nao_e_ok(monkeypatch, tmp_path):
    inexistente = f"https://{HOST}/dataset/fv-pacote-inexistente-xyz"
    base = _servidor([])
    ph.instalar(monkeypatch, tmp_path / "portao",
                conteudo=lambda url, **kw: ph.resposta(url, b"", "text/html", 503) if url == inexistente else base(url, **kw))
    assert _probes(StjConnector(tmp_path / "stj.sqlite").health())["negativo"] == ("unavailable", "http_503")


def test_home_sem_checkpoints_revalida_cada_mes_uma_vez_e_depois_vale_o_checkpoint(monkeypatch, tmp_path):
    baixados: list[str] = []
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=_servidor(baixados))
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path / "home")
    antigo = svc._get("stj")  # CLI anterior: índice e bytes, mas sem checkpoints (sem SyncState)
    antigo.sync(precedentes=False)
    orgaos = len([p for p in stj_mod._ESPELHOS if p != stj_mod._PRECEDENTES])
    assert len(baixados) == 3 * orgaos
    baixados.clear()
    assert Verifica(tmp_path / "home").sincronizar(fontes=["stj"])["fontes"][0]["status"] in ("ok", "parcial")
    assert len([n for n in baixados if n.endswith(".json")]) == 3 * orgaos  # custo único: cada mês uma vez, pelo portão
    baixados.clear()
    assert Verifica(tmp_path / "home").sincronizar(fontes=["stj"])["fontes"][0]["status"] in ("ok", "parcial")
    assert sorted(n for n in baixados if n.endswith(".json")) == sorted(["20260930.json", "20260831.json"] * orgaos)


def test_checkpoint_com_url_nova_do_mesmo_recurso_e_mesmo_conteudo_guarda_a_url_nova(monkeypatch, tmp_path):
    baixados: list[str] = []
    versao = {"pacote": ph.PACOTE}

    def conteudo(url, **kw):
        if "/download/" not in url:
            return ph.resposta(url, ph.pagina_sintetica(pacote=versao["pacote"]), "text/html")
        nome = url.rsplit("/", 1)[-1]
        baixados.append(nome)
        return ph.resposta(url, json.dumps([{"id": f"{nome}-a", "ementa": f"Ementa de {nome}"}]).encode(), "application/json")

    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=conteudo)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path / "home")
    c = svc._get("stj")
    c.sync_state, c.resource_dir = SyncState(svc.conn), svc.home / "stj-resources"
    c.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    assert sorted(baixados) == ["20260731.json", "20260831.json", "20260930.json"]
    versao["pacote"] = "00000000-0000-4000-8000-0000000000bb"  # mesmo UUID de recurso, mesmo conteúdo, outra URL permitida
    baixados.clear()
    c.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    assert "20260731.json" in baixados  # URL mudou: uma conferência
    baixados.clear()
    c.sync(orgaos=[ph.CONJUNTO], precedentes=False)
    assert sorted(baixados) == ["20260831.json", "20260930.json"]  # só as revalidações obrigatórias: o checkpoint guarda a URL nova


def test_health_nao_aproveita_resposta_em_cache_da_guarda(monkeypatch, tmp_path):
    from freoa_verifica.connectors import httputil
    from freoa_verifica.connectors.guarda import GuardaExecucao

    chamadas: list[str] = []

    def rede(url, **kw):
        chamadas.append(url)
        return ph.resposta(url, ph.pagina_sintetica(), "text/html")

    monkeypatch.setattr(httputil, "_connector_fetch", rede)
    ph.instalar(monkeypatch, tmp_path / "portao")  # conteúdo pelo connector_fetch real, sob a guarda
    positiva = f"https://{HOST}/dataset/{stj_mod._ESPELHOS[0]}"
    c = StjConnector(tmp_path / "stj.sqlite")
    with GuardaExecucao().ativar():
        c.listar_recursos(stj_mod._ESPELHOS[0])  # a guarda guarda a página positiva
        assert chamadas.count(positiva) == 1
        c.health()
        assert chamadas.count(positiva) == 2  # a sonda foi consulta nova, não o desfecho guardado


def test_health_sem_tabela_auxiliar_do_indice_encerra_sem_pedido_nem_download(monkeypatch, tmp_path):
    base = _servidor([])
    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=lambda url, **kw: base(url, **kw), pedidos=pedidos)
    indice = tmp_path / "stj.sqlite"
    con = sqlite3.connect(str(indice))
    con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts_stj USING fts5(a)")
    con.execute("INSERT INTO fts_stj(a) VALUES ('x')")
    con.execute("DROP TABLE fts_stj_content")  # a tabela auxiliar some: erro que não é a ausência da própria fts_stj
    con.commit()
    con.close()
    sondas = _probes(StjConnector(indice).health())
    positiva = f"https://{HOST}/dataset/{stj_mod._ESPELHOS[0]}"
    assert [u for k, u in pedidos if k == "conteudo"] == [positiva]
    assert sondas["documento"][0] == "unavailable" and sondas["negativo"] == ("unavailable", "nao_consultada")


def test_mesmo_uuid_sob_duas_urls_na_pagina_e_listagem_inesperada(monkeypatch, tmp_path):
    rid = ph.ITENS[0][0]
    itens = (ph.ITENS[0], (rid, "20260831.json", "JSON"))  # mesmo UUID, nomes (logo URLs) diferentes
    pagina = ph.pagina_sintetica(itens)
    p = _montar(monkeypatch, tmp_path, paginas={PAGINA: pagina})
    with pytest.raises(Unavailable) as exc:
        p.conector.listar_recursos(ph.CONJUNTO)
    assert exc.value.reason == LISTAGEM_INESPERADA and exc.value.evidencia.get("motivo") == "recurso_repetido"
    assert not any("/download/" in u for u in p.conteudos())


def test_portao_de_fabrica_real_grava_so_no_home_do_servico_e_nao_no_do_ambiente(tmp_path, monkeypatch):
    """Sem trocar `_criar_portao`: com `FV_HOME` apontando para A, o serviço de home B guarda o estado do portão em B."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    monkeypatch.setenv("FV_HOME", str(a))
    monkeypatch.setattr(stj_mod, "_criar_portao", _CRIAR_PORTAO_REAL)  # desfaz a troca automática do `conftest`
    monkeypatch.setattr(stj_mod, "_novo_relogio", ph.RelogioFalso)

    def transporte(url, **kw):
        if url.endswith("/robots.txt"):
            return ph.resposta(url, ph.ROBOTS, "text/plain")
        return ph.resposta(url, ph.pagina_sintetica(), "text/html")

    monkeypatch.setattr(stj_mod, "connector_fetch", transporte)
    with Verifica(b) as svc:
        assert [r["name"] for r in svc._get("stj").listar_recursos(ph.CONJUNTO)][0] == "20260930.json"
    assert (b / "stj_integras").is_dir() and any((b / "stj_integras").iterdir())
    assert not (a / "stj_integras").exists() and not [f for f in a.rglob("*") if "stj" in f.name]
    outro = StjConnector(tmp_path / "solto" / "stj.sqlite")  # sem home do serviço: a pasta do próprio índice, nunca `FV_HOME`
    outro.listar_recursos(ph.CONJUNTO)
    assert (tmp_path / "solto" / "stj_integras").is_dir() and not (a / "stj_integras").exists()


@pytest.mark.parametrize("troca", [
    ('<li class="resource-item"', '<li class="resource-novo"'),
    ('<li class="resource-item"', '<div class="resource-item"'),
])
def test_item_desconhecido_na_lista_de_recursos_e_listagem_inesperada(troca):
    html = ph.pagina_sintetica().decode("utf-8")
    antigo, novo = troca
    html = html.replace(antigo, novo, 1)
    with pytest.raises(Unavailable) as exc:
        _recursos(html.encode("utf-8"))
    assert exc.value.reason == LISTAGEM_INESPERADA


# ---- página real recortada: item do portal sem arquivo é pulado e registrado (revisão do mantenedor) ----------------------
_REAL = "espelhos-de-acordaos-primeira-turma"
_PAGINA_REAL = f"https://{HOST}/dataset/{_REAL}"
_SEM_ARQUIVO = "8a7fac9f-3f11-44ba-8c3b-a8e060f78a32"
_NORMAIS = ["20250831.json", "20250930.json", "20251031.json", "20251130.json"]


def _real(corpo=None):
    html = load_fixture("stj_portal_conjunto_oficial_recortado") if corpo is None else corpo
    return recursos_da_pagina(ph.resposta(_PAGINA_REAL, html, "text/html"), _REAL)


def _real_html() -> str:
    return load_fixture("stj_portal_conjunto_oficial_recortado").decode("utf-8")


def test_pagina_real_devolve_os_normais_e_registra_o_item_sem_download():
    recursos = _real()
    assert [r.nome for r in recursos] == _NORMAIS and all(r.formato == "JSON" for r in recursos)
    assert _SEM_ARQUIVO not in {r.id for r in recursos}
    assert recursos.pulados == ({"data_id": _SEM_ARQUIVO, "motivo": "item_sem_download"},)


def test_pagina_sem_item_pulado_tem_pulados_vazio():
    assert _recursos().pulados == ()


def test_dois_downloads_no_item_recusam_a_pagina_inteira_mesmo_com_item_pulado():
    html = _real_html()
    extra = (f'<a href="https://{HOST}/dataset/x/resource/00000000-0000-4000-8000-000000000009/download/segundo.json">Baixar</a>\n'
             '</li>')
    html = html.replace("</li>", extra, 1)  # o primeiro item ganha um segundo link de download
    with pytest.raises(Unavailable) as exc:
        _real(html.encode("utf-8"))
    assert exc.value.reason == LISTAGEM_INESPERADA and exc.value.evidencia == {"motivo": "item_sem_download_unico", "downloads": 2}


def test_pagina_so_com_itens_sem_download_nao_e_lista_vazia_valida():
    html = _html('<li class="resource-item" data-id="a"><a class="heading" href="#">Recurso sem nome</a></li>')
    with pytest.raises(Unavailable) as exc:
        _recursos(html)
    assert exc.value.reason == LISTAGEM_INESPERADA and exc.value.evidencia["motivo"] == "sem_recursos_na_pagina"


@pytest.mark.parametrize("troca", [
    (f'<li class="resource-item" data-id="{_SEM_ARQUIVO}"', f'<li data-id="{_SEM_ARQUIVO}"'),  # li sem classe
    (f'<li class="resource-item" data-id="{_SEM_ARQUIVO}"', f'<li class="resource-novo" data-id="{_SEM_ARQUIVO}"'),  # classe trocada
    (f'<li class="resource-item" data-id="{_SEM_ARQUIVO}"', f'<div class="resource-item" data-id="{_SEM_ARQUIVO}"'),  # não é li
])
def test_o_item_pulado_nao_afrouxa_a_guarda_da_lista(troca):
    antigo, novo = troca
    html = _real_html().replace(antigo, novo, 1)
    with pytest.raises(Unavailable) as exc:
        _real(html.encode("utf-8"))
    assert exc.value.reason == LISTAGEM_INESPERADA


def test_lista_aninhada_dentro_do_item_recusa_a_pagina():
    html = _real_html()
    lista = html[html.index('<ul class="resource-list">'):html.index("</ul>", html.index(_SEM_ARQUIVO)) + 5]
    html = html.replace("</li>", lista + "</li>", 1)
    with pytest.raises(Unavailable) as exc:
        _real(html.encode("utf-8"))
    assert exc.value.reason == LISTAGEM_INESPERADA


def test_conector_registra_os_pulados_no_resultado_sem_quebrar_o_contrato(monkeypatch, tmp_path):
    p = _montar(monkeypatch, tmp_path, paginas={_PAGINA_REAL: load_fixture("stj_portal_conjunto_oficial_recortado")})
    recursos = p.conector.listar_recursos(_REAL)
    assert [r["name"] for r in recursos] == _NORMAIS and all(isinstance(r, dict) for r in recursos)
    assert p.conector.last_skipped == [{"conjunto": _REAL, "data_id": _SEM_ARQUIVO, "motivo": "item_sem_download"}]
    p.conector.listar_recursos(_REAL)  # pedir de novo não acumula
    assert len(p.conector.last_skipped) == 1


def test_as_fixtures_da_listagem_nao_dependem_de_api_nem_da_forma_do_menu():
    for chave in ("stj_portal_conjunto_oficial_recortado", "stj_portal_conjunto_sintetico"):
        assert b"/api/" not in load_fixture(chave).lower()
    assert [r.nome for r in _real()] == _NORMAIS and [r.id for r in _recursos()] == [i[0] for i in ph.ITENS]


def test_item_sem_menu_so_com_o_link_de_download_e_lido():
    assert [r.nome for r in _recursos(_html(_item(_URL)))] == ["a.json"]


@pytest.mark.parametrize("ruim", ["download_uuid_invalido", "download_sem_nome", "download_caminho_alterado"])
def test_download_malformado_numa_pagina_com_itens_validos_recusa_e_nunca_vira_pulado(ruim):
    html = _real_html().replace(
        "</ul>\n</section>", '<li class="resource-item" data-id="x"><a href="' + _RUINS_HREF[ruim] + '">Baixar</a></li></ul>\n</section>', 1)
    with pytest.raises(Unavailable) as exc:
        _real(html.encode("utf-8"))
    assert exc.value.evidencia["motivo"] == "download_malformado"


_RUINS_HREF = {
    "download_uuid_invalido": f"https://{HOST}/dataset/p/resource/xyz/download/a.json",
    "download_sem_nome": f"https://{HOST}/dataset/p/resource/00000000-0000-4000-8000-000000000009/download/",
    "download_caminho_alterado": f"https://{HOST}/dataset/p/recurso/00000000-0000-4000-8000-000000000009/download/a.json",
}


def test_lista_aninhada_so_com_item_sem_download_recusa_so_pelo_aninhamento():
    interna = ('<ul class="resource-list"><li class="resource-item" data-id="y"><a class="heading" href="#">Recurso sem nome</a>'
               '</li></ul>')
    html = _real_html().replace(_SEM_ARQUIVO + '">', _SEM_ARQUIVO + '">' + interna, 1)
    sem_aninhar = _real_html()  # controle: a mesma página, sem a lista interna, é lida
    assert [r.nome for r in _real(sem_aninhar.encode("utf-8"))] == _NORMAIS
    with pytest.raises(Unavailable) as exc:
        _real(html.encode("utf-8"))
    assert exc.value.evidencia == {"motivo": "lista_aninhada"}


def test_pulados_geram_aviso_por_conjunto_nas_duas_sondas_do_health_com_contagens_diferentes(monkeypatch, tmp_path):
    c0, c4 = stj_mod._ESPELHOS[0], stj_mod._ESPELHOS[4]
    inexistente = f"https://{HOST}/dataset/fv-pacote-inexistente-xyz"
    base = _servidor([], pulados={c0: 1, c4: 3})
    p = _montar_com(monkeypatch, tmp_path, base, falhas={inexistente: Unavailable("http_404")})
    sondas = _probes(p.conector.health())
    assert sondas["positivo"][1].endswith("; pulados=1") and sondas["documento"][1].endswith("; pulados=3"), sondas


def _montar_com(monkeypatch, tmp_path, conteudo, falhas=None):
    falhas = falhas or {}

    def atende(url, **kw):
        if url in falhas:
            raise falhas[url]
        return conteudo(url, **kw)

    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao-do-teste", conteudo=atende, pedidos=pedidos)
    return SimpleNamespace(conector=StjConnector(tmp_path / "stj.sqlite"), pedidos=pedidos)


def _fachada(monkeypatch, tmp_path, **servidor):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=_servidor([], **servidor))
    return Verifica(tmp_path / "home")


def test_so_pulados_sync_fica_ok_com_aviso_visivel_e_a_semente_nao_marca_indisponivel(monkeypatch, tmp_path):
    from freoa_verifica.semente import SementeSync

    pulados = {stj_mod._ESPELHOS[0]: 2, stj_mod._ESPELHOS[4]: 1, stj_mod._PRECEDENTES: 1}  # precedentes também propaga
    with _fachada(monkeypatch, tmp_path, pulados=pulados) as svc:
        fonte = svc.sincronizar(fontes=["stj"])["fontes"][0]
        assert fonte["status"] == "ok" and "falhas" not in fonte, fonte
        avisos = {a["chave"]: a["aviso"] for a in fonte["avisos"]}
        assert avisos == {f"package:{k}": f"itens_sem_download={n}" for k, n in pulados.items()}
    with _fachada(monkeypatch, tmp_path / "s", pulados=pulados) as svc:
        motor = SementeSync(svc, max_itens=2, rate_delay=0)
        motor.sync_stj()
        assert not motor._failed, motor._failed
        assert svc._get("stj").last_failures == [] and len(svc._get("stj").last_warnings) == len(pulados)


def test_pulado_mais_falha_real_mantem_a_falha_real_como_primeira_e_o_desfecho_de_hoje(monkeypatch, tmp_path):
    from freoa_verifica.semente import SementeSync

    ruim = stj_mod._ESPELHOS[1]
    pulados = {stj_mod._ESPELHOS[0]: 1}
    with _fachada(monkeypatch, tmp_path, pulados=pulados, pagina_ruim=ruim) as svc:
        fonte = svc.sincronizar(fontes=["stj"])["fontes"][0]
        assert fonte["status"] == "parcial" and [f["chave"] for f in fonte["falhas"]] == [f"package:{ruim}"]
        assert fonte["avisos"] == [{"chave": f"package:{stj_mod._ESPELHOS[0]}", "aviso": "itens_sem_download=1"}]
    with _fachada(monkeypatch, tmp_path / "s", pulados=pulados, pagina_ruim=ruim) as svc:
        motor = SementeSync(svc, max_itens=2, rate_delay=0)
        motor.sync_stj()
        assert svc._get("stj").last_failures[0][0] == f"package:{ruim}"
        assert set(motor._failed) >= {("stj_resource", f"package:{ruim}")}
        assert not any("itens_sem_download" in m for m in motor._failed.values())


@pytest.mark.parametrize("href", ["/baixar/a.json", "/dataset/p/resource/00000000-0000-4000-8000-000000000009/baixar/a.json"])
def test_link_baixar_fora_da_forma_recusa_a_pagina_sozinho_ou_ao_lado_de_um_valido(href):
    ruim = f"https://{HOST}{href}"
    for itens in (_html(_item(ruim)), _html(_item(_URL, ruim)), _html(_item(_URL), _item(ruim))):
        with pytest.raises(Unavailable) as exc:
            _recursos(itens)
        assert exc.value.evidencia["motivo"] == "download_malformado"


def test_link_com_texto_baixar_e_href_sem_a_palavra_recusa_a_pagina():
    html = _html('<li class="resource-item"><a href="' + _URL + '">x</a><a href="/arquivos/a.json">Baixar</a></li>')
    with pytest.raises(Unavailable) as exc:
        _recursos(html)
    assert exc.value.evidencia["motivo"] == "download_malformado"


def test_toggle_real_href_cardinal_continua_aceito():
    assert [r.nome for r in _real()] == _NORMAIS  # a página real traz `href="#"` no toggle e é lida


@pytest.mark.parametrize("ruim", ['<a href="#download">x</a>', '<a href="/dataset/p/resource/x">Download</a>'])
def test_fragmento_download_e_texto_download_recusam_sozinhos_e_ao_lado_de_um_valido(ruim):
    for item in (f'<li class="resource-item">{ruim}</li>', f'<li class="resource-item"><a href="{_URL}">x</a>{ruim}</li>'):
        with pytest.raises(Unavailable) as exc:
            _recursos(_html(item))
        assert exc.value.evidencia["motivo"] == "download_malformado"


@pytest.mark.parametrize("ruim", ["<a>Baixar</a>", '<a href="">Download</a>', '<a href="  ">Baixar</a>', "<a download>arquivo</a>",
                                  '<a href="#" download="">arquivo</a>'])
def test_ancora_com_cara_de_download_sem_href_util_recusa_a_pagina_e_nunca_vira_pulado(ruim):
    html = _real_html().replace(
        "</ul>\n</section>", f'<li class="resource-item" data-id="defeito">{ruim}</li></ul>\n</section>', 1)
    assert "defeito" in html
    with pytest.raises(Unavailable) as exc:
        _real(html.encode("utf-8"))
    assert exc.value.reason == LISTAGEM_INESPERADA and exc.value.evidencia["motivo"] == "download_malformado"


def test_ancora_sem_href_sem_cara_de_download_continua_item_pulado():
    html = _real_html().replace(
        "</ul>\n</section>", '<li class="resource-item" data-id="sem"><a>Mais informações</a></li></ul>\n</section>', 1)
    assert {"data_id": "sem", "motivo": "item_sem_download"} in _real(html.encode("utf-8")).pulados
