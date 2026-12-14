"""Task 0.1 (decisão 0106, itens 2 e 3): listagem do portal de dados abertos do STJ pelo HTML, sempre pelo `StjPortao`.

Sem rede: o transporte do portão é falso e o relógio também (nada dorme). A página do conjunto é INVENTADA
(`stj_portal_conjunto_sintetico`, categoria `sintetica`); a conferência do molde com o portal real fica com os mantenedores.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import sqlite3
from types import SimpleNamespace

import pytest

from freoa_verifica.connectors import stj as stj_mod
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.stj import StjConnector
from freoa_verifica.connectors.stj_portal import (
    HOST, LISTAGEM_INESPERADA, OBTENCAO_EM_CAMINHO_VETADO, ROBOTS_VETA_API, RecursoPortal, recursos_da_pagina)
from freoa_verifica.semente import SementeSync, SyncState
from freoa_verifica.service import Verifica, _campos_do_registro
from freoa_verifica.store import blobs, repo
from freoa_verifica.store.db import apply_migrations, connect
from freoa_verifica.transport import Response
from tests import stj_portal_helper as ph
from tests.fixture_util import load_fixture
from tests.test_p5_precedentes_sumulas import _PKG, _fake_stj_fetch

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
# ---- parte 2: marcação dos recibos em /api/ (decisão 0106, item 3) ----------------------------------------------------
def _migracao():
    return importlib.import_module("freoa_verifica.store.migrations.022_caminho_vetado")


def _banco(tmp_path):
    conn = connect(tmp_path / "v.sqlite3")
    conn.execute("INSERT INTO source(id, authority, profile, hosts_json) VALUES ('stj', 'STJ', 'stj', '[]')")
    return conn


def _captura(conn, cid, url, final=None):
    conn.execute("INSERT INTO capture(id, source_id, url, final_url, fetched_at, status, headers_json, redirects_json, "
                 "sha256, size) VALUES (?, 'stj', ?, ?, '2026-12-01T00:00:00+00:00', 200, '{}', '[]', ?, 1)",
                 (cid, url, final or url, cid.ljust(64, "0")))


def _remigrar(conn):
    """Reexecuta a 022 (idempotente) sem mexer em `schema_version`: o banco migrado nunca é rebaixado por este auxiliar."""
    conn.commit()
    _migracao().migrar(conn)
    conn.commit()


def _marcadas(conn):
    return sorted(r[0] for r in conn.execute("SELECT capture_id FROM capture_marca WHERE marca=?", (OBTENCAO_EM_CAMINHO_VETADO,)))


API = f"https://{HOST}/api/3/action/package_show?id=x"
LIMPOS = {
    "ok1": f"https://{HOST}/dataset/p/resource/r/download/20260101.json",
    "ok2": f"https://{HOST}/dataset/api-de-teste/resource/r/download/a.json",  # "api" no nome, não no caminho
    "dataset_api": f"https://{HOST}/dataset/api/resource/r/download/a.json",  # `api` dentro do caminho não é a API
    "dataset_api2": f"https://{HOST}/dataset/p/api/x",
    "dataset_api_cod": f"https://{HOST}/dataset/%2Fapi%2Fx",
    "outro_host": "https://www.stj.jus.br/api/x",
    "outra_fonte": "https://www.bcb.gov.br/api/search/x",
}


def test_migracao_marca_recibo_em_api_e_nao_toca_nos_outros(tmp_path):
    conn = _banco(tmp_path)
    _captura(conn, "a1", API)
    _captura(conn, "a2", f"https://{HOST}/dataset/p", API)  # só a URL final em /api/
    _captura(conn, "a3", f"HTTPS://{HOST.upper()}/API/3/action/x")
    for cid, url in LIMPOS.items():
        _captura(conn, cid, url)
    conn.commit()
    antes = [tuple(r) for r in conn.execute("SELECT * FROM capture ORDER BY id")]
    _remigrar(conn)
    assert _marcadas(conn) == ["a1", "a2", "a3"]
    assert [tuple(r) for r in conn.execute("SELECT * FROM capture ORDER BY id")] == antes  # nada apagado nem alterado
    primeira = [tuple(r) for r in conn.execute("SELECT * FROM capture_marca")]
    assert len(primeira) == 3
    _remigrar(conn)  # idempotente
    assert [tuple(r) for r in conn.execute("SELECT * FROM capture_marca")] == primeira


def test_banco_sem_recibo_em_api_fica_intacto(tmp_path):
    conn = _banco(tmp_path)
    for cid, url in LIMPOS.items():
        _captura(conn, cid, url)
    conn.commit()
    antes = [tuple(r) for r in conn.execute("SELECT * FROM capture ORDER BY id")]
    _remigrar(conn)
    assert _marcadas(conn) == [] and [tuple(r) for r in conn.execute("SELECT * FROM capture ORDER BY id")] == antes
    assert conn.execute("SELECT 1 FROM schema_version WHERE version=22").fetchone()


def test_a_marca_da_migracao_e_a_do_conector():
    assert _migracao()._MARCA == OBTENCAO_EM_CAMINHO_VETADO == "obtencao_em_caminho_vetado"


def _acervo_stj(tmp_path, monkeypatch):
    """Acervo local com o Tema 14 capturado pelo CSV de precedentes (fixtures do P5), como numa instalação antiga."""
    monkeypatch.setattr(stj_mod, "connector_fetch", _fake_stj_fetch)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path)
    monkeypatch.setattr(svc._get("stj"), "listar_recursos", lambda pkg, portao=None: _PKG["resources"])
    SementeSync(svc, rate_delay=0, fontes=["stj"]).sync_stj()
    monkeypatch.setenv("FV_OFFLINE", "1")
    return svc


def _recibo_api(svc):
    """Recibo dos mesmos bytes do primeiro recibo permitido, obtido pela URL da API."""
    antigo = svc.conn.execute("SELECT * FROM capture WHERE url NOT LIKE '%/api/%'").fetchone()
    corpo = blobs.get_blob(antigo["sha256"], home=svc.home)
    legado = repo.save_capture(svc.conn, Response(API, API, 200, {"content-type": "text/csv"}, corpo, antigo["sha256"],
                                                  antigo["fetched_at"], [], "text/csv"), "stj", home=svc.home)
    svc.conn.execute("DELETE FROM capture_marca")  # home legado: recibo gravado antes da marca (a gravação nova já marca)
    return legado


def _legar(svc, decisao=None, exceto=""):
    """Recibo de instalação anterior ao defeito 65: os mesmos bytes, obtidos (então) pela URL da API; o recibo é
    imutável, então a decisão passa a apontar para ele. Marca pela migração 022. Devolve o id do recibo legado."""
    legado = _recibo_api(svc)  # home legado: recibo gravado antes da marca
    if decisao is None:
        svc.conn.execute("UPDATE decision_document SET capture_id=?", (legado,))
    else:
        svc.conn.execute("UPDATE decision_document SET capture_id=? WHERE id!=? AND "
                         "decision_id=(SELECT id FROM decision WHERE official_id=?)", (legado, exceto, decisao))
    _remigrar(svc.conn)
    return legado


CITACAO = "Tema Repetitivo 14 do STJ"


def test_verified_que_depende_de_recibo_em_api_cai_para_unknown_ate_a_recoleta(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        antes = svc.verificar_citacao(CITACAO)["identity"]
        assert antes["status"] == "verified" and svc.obter_decisao("tema:14", tribunal="stj")["status"] == "encontrada"
        legado = _legar(svc)
        assert _marcadas(svc.conn) == [legado]
        depois = svc.verificar_citacao(CITACAO)["identity"]
        assert depois["status"] == "unknown" and depois["reason_code"] == "OBTENCAO_EM_CAMINHO_VETADO"
        assert depois["evidence"] == [] and depois["cobertura"]["escopo"].startswith("acervo local")
        r = svc.obter_decisao("tema:14", tribunal="stj")
        assert r["status"] == "parte_indisponivel" and r["motivo"] == "OBTENCAO_EM_CAMINHO_VETADO" and r["texto"] is None
        assert svc.conn.execute("SELECT COUNT(*) FROM capture WHERE id=?", (legado,)).fetchone()[0] == 1  # nada apagado


def _ambiente(svc, monkeypatch):
    from fastapi.testclient import TestClient
    from freoa_verifica import mcp_server as ms
    from freoa_verifica.mcp_server import create_mcp
    from freoa_verifica.rest import create_app

    monkeypatch.setenv("FV_HOME", str(svc.home))
    monkeypatch.delenv("FV_API_TOKEN", raising=False)
    monkeypatch.setitem(ms._servicos, str(svc.home), svc)
    app = create_app(home=str(svc.home), token=None)
    return {"python": svc, "mcp": create_mcp(home=str(svc.home)),
            "rest": TestClient(app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1")}


def _chamar(amb, adaptador, ferramenta, **args):
    from tests.contrato import harness as h
    chamar = {"python": h.chamar_python, "mcp": h.chamar_mcp, "rest": h.chamar_rest}[adaptador]
    return chamar(amb[adaptador], ferramenta, args)


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_acervo_misto_busca_e_exata_entregam_so_o_permitido(tmp_path, monkeypatch, via):
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _legar(svc, "tema:14")  # só o Tema 14 fica vetado; o Tema 479 segue permitido
        amb = _ambiente(svc, monkeypatch)
        vetado = _chamar(amb, via, "pesquisar_jurisprudencia", q="desvio de função", tribunais=["stj"])
        assert [i for i in vetado["itens"] if "desvio" in json.dumps(i, ensure_ascii=False).lower()] == []
        ok = _chamar(amb, via, "pesquisar_jurisprudencia", q="Cancelado", tribunais=["stj"])
        assert [i["classe_numero"] for i in ok["itens"]] == ["Tema Repetitivo 479"] and ok["itens"][0]["capture_id"]
        exata = _chamar(amb, via, "pesquisar_jurisprudencia", q="Tema Repetitivo 14", tribunais=["stj"])
        assert exata["status"] == "nao_confirmado_no_acervo" and exata.get("itens", []) == []
        assert "OBTENCAO_EM_CAMINHO_VETADO" in exata["aviso"]
        dec = _chamar(amb, via, "obter_decisao", id="tema:14", tribunal="stj")
        assert dec["status"] == "parte_indisponivel" and dec["motivo"] == "OBTENCAO_EM_CAMINHO_VETADO"
        assert _chamar(amb, via, "obter_decisao", id="tema:479", tribunal="stj")["status"] == "encontrada"


def test_acervo_misto_com_outro_documento_permitido_fica_ausente_ate_a_recoleta(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        svc.conn.execute(  # segundo documento (recibo permitido), mais antigo que o vetado
            "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
            "SELECT 'DOC-PERMITIDO', decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, '2000-01-01 00:00:00' "
            "FROM decision_document WHERE decision_id=(SELECT id FROM decision WHERE official_id='tema:14')")
        legado = _legar(svc, "tema:14", "DOC-PERMITIDO")
        assert svc.conn.execute("SELECT capture_id FROM decision_document WHERE id='DOC-PERMITIDO'").fetchone()[0] != legado
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"  # mista: ausente até a recoleta
        r = svc.obter_decisao("tema:14", tribunal="stj")
        assert r["status"] == "parte_indisponivel" and r["motivo"] == "OBTENCAO_EM_CAMINHO_VETADO" and "numero" not in r


def test_recoleta_permitida_dos_mesmos_bytes_refaz_o_vinculo_pela_semente(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        legado = _legar(svc)
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"

        def recoleta(url, **kw):  # os MESMOS bytes, agora obtidos pelo caminho permitido, em outro instante
            r = _fake_stj_fetch(url, **kw)
            return Response(r.url, r.final_url, r.status, r.headers, r.body, r.sha256, "2026-12-11T15:00:00+00:00", [], r.mime)

        monkeypatch.setattr(stj_mod, "connector_fetch", recoleta)
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        SementeSync(svc, rate_delay=0, fontes=["stj"]).sync_stj()
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO)["identity"]
        assert ident["status"] == "verified" and ident["evidence"][0]["capture_id"] != legado
        assert svc.obter_decisao("tema:14", tribunal="stj")["status"] == "encontrada"


def test_recoleta_permitida_regrava_o_numero_e_o_numero_antigo_da_api_nao_confirma(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _legar(svc)
        svc.conn.execute("UPDATE decision SET number='13' WHERE official_id='tema:14'")  # número vindo de /api/
        svc.conn.commit()

        def recoleta(url, **kw):
            r = _fake_stj_fetch(url, **kw)
            return Response(r.url, r.final_url, r.status, r.headers, r.body, r.sha256, "2026-12-11T15:00:00+00:00", [], r.mime)

        monkeypatch.setattr(stj_mod, "connector_fetch", recoleta)
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        SementeSync(svc, rate_delay=0, fontes=["stj"]).sync_stj()
        monkeypatch.setenv("FV_OFFLINE", "1")
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] == "verified"
        assert svc.verificar_citacao("Tema Repetitivo 13 do STJ")["identity"]["status"] == "unknown"


def _mista_com_numero_antigo(svc):
    """Tema 14 com um vínculo vetado, uma ementa permitida e o número 13 vindo de /api/."""
    _legar(svc, "tema:14", exceto="x")
    d = svc.conn.execute("SELECT id FROM decision WHERE official_id='tema:14'").fetchone()[0]
    permitido = svc.conn.execute("SELECT id FROM capture WHERE id NOT IN (SELECT capture_id FROM capture_marca) "
                                 "AND url NOT LIKE '%/api/%' LIMIT 1").fetchone()[0]
    svc.conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind, text, sha256, nivel_prova) "
                     "VALUES ('DOC-PERM', ?, ?, 'ementa', 'ementa permitida', ?, 'ementa_capturada')",
                     (d, permitido, hashlib.sha256(b'ementa permitida').hexdigest()))
    svc.conn.execute("UPDATE decision SET number='13' WHERE id=?", (d,))
    repo.rebuild_decision_index(svc.conn)
    svc.conn.commit()
    return d


def test_decisao_mista_antes_da_recoleta_e_ausente_em_toda_saida_publica(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _mista_com_numero_antigo(svc)
        ident = svc.verificar_citacao("Tema Repetitivo 13 do STJ")["identity"]
        assert ident["status"] == "unknown" and ident["reason_code"] == "OBTENCAO_EM_CAMINHO_VETADO"
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"
        r = svc.obter_decisao("tema:14", tribunal="stj", parte="inteiro_teor")
        assert r["status"] == "parte_indisponivel" and r["motivo"] == "OBTENCAO_EM_CAMINHO_VETADO"
        assert not {"numero", "classe", "orgao", "relator"} & set(r)
        assert svc.pesquisar_jurisprudencia("permitida", tribunais=["stj"])["itens"] == []
        # online sem o índice local do conector: o motivo não vira NAO_CONFIRMADO_NO_ACERVO
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        monkeypatch.setattr(svc._get("stj"), "resolve", lambda *a, **k: (_ for _ in ()).throw(Unavailable("stj_indice_local_ausente")))
        assert svc.verificar_citacao("Tema Repetitivo 13 do STJ")["identity"]["reason_code"] == "OBTENCAO_EM_CAMINHO_VETADO"


def test_cobertura_conferir_e_online_com_falha_de_proveniencia_ignoram_a_vetada(tmp_path, monkeypatch):
    from freoa_verifica import bateria

    with _acervo_stj(tmp_path, monkeypatch) as svc:
        d = _mista_com_numero_antigo(svc)
        svc.conn.execute("UPDATE decision SET judgment_date='1901-01-01' WHERE id=?", (d,))
        svc.conn.commit()
        assert (svc._acervo_do_tribunal("stj")["recorte"] or {}).get("desde") != "1901-01-01"  # cobertura
        achados = bateria.coletar(svc.conn, {"desde": "2000-01-01", "ate": None})["defeitos"]["datas_fora_do_recorte"]
        assert d not in {a["id"] for a in achados}  # fv acervo conferir --json
        monkeypatch.delenv("FV_OFFLINE", raising=False)  # online: a falha de proveniência não troca o motivo
        monkeypatch.setattr(svc._get("stj"), "resolve",
                            lambda *a, **k: (_ for _ in ()).throw(Unavailable("stj_proveniencia_indisponivel")))
        assert svc.verificar_citacao("Tema Repetitivo 13 do STJ")["identity"]["reason_code"] == "OBTENCAO_EM_CAMINHO_VETADO"


def test_conferir_em_acervo_pre_022_aberto_pela_abertura_real_nao_expoe_a_vetada(tmp_path, monkeypatch):
    from freoa_verifica import bateria

    with _acervo_stj(tmp_path, monkeypatch) as svc:
        d = _mista_com_numero_antigo(svc)
        svc.conn.execute("UPDATE decision SET judgment_date='1901-01-01' WHERE id=?", (d,))
        svc.conn.execute("DROP TABLE capture_marca")
        svc.conn.execute("DELETE FROM schema_version WHERE version=22")
        svc.conn.commit()
        home = svc.home
    conn = bateria.abrir_somente_leitura(home)
    try:
        achados = bateria.coletar(conn, {"desde": "2000-01-01", "ate": None})["defeitos"]["datas_fora_do_recorte"]
    finally:
        conn.close()
    assert d not in {a["id"] for a in achados}


def test_uf_da_vetada_nao_marca_a_permitida_de_mesmo_numero(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        d = _mista_com_numero_antigo(svc)
        svc.conn.execute("UPDATE decision SET uf=NULL WHERE id=?", (d,))
        svc.conn.execute("INSERT INTO decision(id, court, class, number, uf, kind, official_id, identity_status) "
                         "SELECT 'DEC-OK', court, class, number, 'SP', kind, 'ok-13', 'confirmed' FROM decision WHERE id=?", (d,))
        svc.conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind, text, sha256, nivel_prova) "
                         "SELECT 'DOC-OK', 'DEC-OK', capture_id, kind, text, sha256, nivel_prova FROM decision_document "
                         "WHERE id='DOC-PERM'")
        svc.conn.commit()
        classe = svc.conn.execute("SELECT class FROM decision WHERE id=?", (d,)).fetchone()[0]
        key = SimpleNamespace(court="stj", number="13", class_=classe, year=None, organ=None, uf="SP")
        status, ev, _ = svc._decision_evidence_rows(key)
        assert status == "encontrada" and "uf_citada_nao_conferida" not in ev


def test_identificador_oficial_em_dois_tribunais_nao_lista_a_vetada_nos_candidatos(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        d = _mista_com_numero_antigo(svc)
        svc.conn.execute("INSERT INTO decision(id, court, class, number, kind, official_id, identity_status) "
                         "VALUES ('DEC-TJ', 'TJSP', 'Tema', '99', 'acordao', 'tema:14', 'confirmed')")
        svc.conn.commit()
        r = svc.obter_decisao("tema:14")
        assert r["tribunal"] == "TJSP" and "13" not in json.dumps(r, default=str) and d not in json.dumps(r, default=str)


def test_snapshot_exportado_de_home_migrado_nao_volta_a_verified_no_destino(tmp_path, monkeypatch):
    from freoa_verifica.snapshot import export_snapshot, install_snapshot

    (tmp_path / "origem").mkdir()
    with _acervo_stj(tmp_path / "origem", monkeypatch) as origem:
        _legar(origem)
        pacote = tmp_path / "pacote"
        assert export_snapshot(origem.conn, origem.home, pacote)["status"] == "ok"
    with Verifica(tmp_path / "destino") as destino:
        monkeypatch.setenv("FV_OFFLINE", "1")
        out = install_snapshot(destino, pacote, aceitar_nao_vinculado=True)
        assert out["status"] == "ok", out
        assert len(_marcadas(destino.conn)) == 1 and API in {r[0] for r in destino.conn.execute("SELECT url FROM capture")}
        assert destino.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"


def _deixar_so_o_inteiro_vetado(svc):
    """Decisão do Tema 14 com ementa permitida e inteiro teor mais recente só com recibo em /api/ (marcado pela 022)."""
    legado = _recibo_api(svc)  # home legado: recibo gravado antes da marca
    texto = "Inteiro teor com termoexclusivoveto no corpo."
    svc.conn.execute(
        "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
        "SELECT 'DOC-INTEIRO-VETADO', decision_id, ?, extract_id, 'inteiro_teor', ?, ?, nivel_prova, '2999-01-01 00:00:00' "
        "FROM decision_document WHERE decision_id=(SELECT id FROM decision WHERE official_id='tema:14') LIMIT 1",
        (legado, texto, hashlib.sha256(texto.encode()).hexdigest()))
    repo.rebuild_decision_index(svc.conn)  # antes da marca o texto estava indexado (instalação anterior à 022)
    assert svc.conn.execute("SELECT COUNT(*) FROM fts_decision WHERE fts_decision MATCH 'termoexclusivoveto'").fetchone()[0] == 1
    _remigrar(svc.conn)  # a migração marca o recibo e reindexa: o texto vetado sai do índice
    return legado


def _termos(amb, via, q):
    r = _chamar(amb, via, "pesquisar_jurisprudencia", q=q, tribunais=["stj"])
    return [i for i in r["itens"] if i.get("capture_id")]


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_busca_indexa_a_ementa_permitida_e_nao_o_inteiro_teor_vetado_nem_apos_snapshot(tmp_path, monkeypatch, via):
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    from freoa_verifica.snapshot import export_snapshot, install_snapshot

    (tmp_path / "origem").mkdir()
    with _acervo_stj(tmp_path / "origem", monkeypatch) as origem:
        _deixar_so_o_inteiro_vetado(origem)
        pacote = tmp_path / "pacote"
        assert export_snapshot(origem.conn, origem.home, pacote)["status"] == "ok"
        amb = _ambiente(origem, monkeypatch)
        assert _termos(amb, via, "desvio de função") == []
        assert _termos(amb, via, "termoexclusivoveto") == []
    with Verifica(tmp_path / "destino") as destino:
        monkeypatch.setenv("FV_OFFLINE", "1")
        assert install_snapshot(destino, pacote, aceitar_nao_vinculado=True)["status"] == "ok"
        amb = _ambiente(destino, monkeypatch)
        assert _termos(amb, via, "desvio de função") == []
        assert _termos(amb, via, "termoexclusivoveto") == []


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_dois_julgados_um_permitido_e_um_so_vetado_nao_contam_como_multiplos(tmp_path, monkeypatch, via):
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        d = svc.conn.execute("SELECT * FROM decision WHERE official_id='tema:14'").fetchone()
        cols = [k for k in d.keys() if k != "id"]
        sel = ",".join("'tema:14-vetada'" if k == "official_id" else k for k in cols)
        svc.conn.execute(f"INSERT INTO decision(id, {','.join(cols)}) SELECT 'DEC-VETADA', {sel} FROM decision WHERE id=?", (d["id"],))
        svc.conn.execute("UPDATE decision SET authority_attrs_json=? WHERE id='DEC-VETADA'",
                         (json.dumps({"attributes": {"species": "repetitivo"},
                                      "situacao_precedente": {"valor": "vigente", "texto_oficial": "Vigente"}}),))
        legado = _recibo_api(svc)  # home legado: recibo gravado antes da marca
        svc.conn.execute(
            "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
            "SELECT 'DOC-DEC-VETADA', 'DEC-VETADA', ?, extract_id, kind, text, sha256, nivel_prova, created_at "
            "FROM decision_document WHERE decision_id=? LIMIT 1", (legado, d["id"]))
        _remigrar(svc.conn)
        amb = _ambiente(svc, monkeypatch)
        exata = _chamar(amb, via, "pesquisar_jurisprudencia", q=CITACAO, tribunais=["stj"])
        itens = exata["itens"]
        assert exata["status"] == "encontrada" and len(itens) == 1  # não é "processo_confirmado" (múltiplos)
        assert itens[0]["evidencia"]["capture_id"] and itens[0]["evidencia"]["capture_id"] != legado
        vet = _chamar(amb, via, "obter_decisao", id="DEC-VETADA")
        assert vet["status"] == "parte_indisponivel" and vet["motivo"] == "OBTENCAO_EM_CAMINHO_VETADO" and "partes_disponiveis" not in vet
        assert _chamar(amb, via, "obter_decisao", id=d["id"])["status"] == "encontrada"
        assert svc.pesquisar_jurisprudencia(CITACAO, tribunais=["stj"])["itens"][0]["id"] == d["id"]


    with _acervo_stj(tmp_path, monkeypatch) as svc:
        d = svc.conn.execute("SELECT id FROM decision WHERE official_id='tema:14'").fetchone()[0]
        svc.conn.execute(
            "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
            "SELECT 'DOC-INTEIRO-OK', decision_id, capture_id, extract_id, 'inteiro_teor', text, sha256, nivel_prova, created_at "
            "FROM decision_document WHERE decision_id=? LIMIT 1", (d,))
        svc.conn.execute("UPDATE decision SET authority_attrs_json=? WHERE id=?", (json.dumps(
            {"attributes": {"species": "repetitivo"}, "situacao_precedente": {"valor": "vigente", "texto_oficial": "Vigente"}}), d))
        antes = svc.obter_decisao("tema:14", tribunal="stj")
        assert antes["situacao_precedente"]["valor"] == "vigente"
        _legar(svc, "tema:14", "DOC-INTEIRO-OK")  # só a ementa fica vetada; o inteiro teor segue permitido
        depois = svc.obter_decisao("tema:14", tribunal="stj", parte="inteiro_teor")  # mista: ausente, mesmo com o inteiro permitido
        assert depois["status"] == "parte_indisponivel" and depois["motivo"] == "OBTENCAO_EM_CAMINHO_VETADO"


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_obter_evidencia_de_recibo_marcado_nao_serve_o_texto(tmp_path, monkeypatch, via):
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        permitido = svc.conn.execute("SELECT id FROM capture WHERE url NOT LIKE '%/api/%'").fetchone()[0]
        legado = _legar(svc)
        amb = _ambiente(svc, monkeypatch)
        vet = _chamar(amb, via, "obter_evidencia", capture_id=legado, max_chars=300)
        assert vet["status"] == "unavailable" and vet["motivo"] == "EVIDENCIA_AUSENTE"
        assert "texto" not in vet and "trecho" not in vet and "conteudo" not in vet
        ok = _chamar(amb, via, "obter_evidencia", capture_id=permitido, max_chars=300)
        assert ok.get("status") != "unavailable" and ok.get("motivo") != "EVIDENCIA_AUSENTE"


def _indexar_so_metadados(svc, official_id="OUTRO-1"):
    """Entrada de outro conector indexada só por metadados: decisão e FTS, sem `decision_document`."""
    d = svc.conn.execute("SELECT * FROM decision WHERE official_id='tema:14'").fetchone()
    cols = [k for k in d.keys() if k != "id"]
    sel = ",".join(f"'{official_id}'" if k == "official_id" else "'TCU'" if k == "court" else k for k in cols)
    svc.conn.execute(f"INSERT INTO decision(id, {','.join(cols)}) SELECT 'DEC-OUTRO', {sel} FROM decision WHERE id=?", (d["id"],))
    svc.conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                     "VALUES ('ementa somente de metadados zzmeta', '', 'TCU', 'Acordao', ?)", (official_id,))
    svc.conn.commit()


def _achados(svc, termo):
    return svc.conn.execute("SELECT COUNT(*) FROM fts_decision WHERE fts_decision MATCH ?", (termo,)).fetchone()[0]


def test_migracao_preserva_entrada_de_outro_conector_so_com_metadados_e_a_instalacao_refaz_o_indice_como_a_main(tmp_path, monkeypatch):
    from freoa_verifica.snapshot import export_snapshot, install_snapshot

    (tmp_path / "origem").mkdir()
    with _acervo_stj(tmp_path / "origem", monkeypatch) as origem:
        _deixar_so_o_inteiro_vetado(origem)
        _indexar_so_metadados(origem)
        assert _achados(origem, "zzmeta") == 1
        origem.conn.execute("DELETE FROM capture_marca")  # home legado: a migração marca e reindexa só as decisões afetadas
        _remigrar(origem.conn)
        assert _achados(origem, "zzmeta") == 1 and _achados(origem, "termoexclusivoveto") == 0
        pacote = tmp_path / "pacote"
        assert export_snapshot(origem.conn, origem.home, pacote)["status"] == "ok"
    with Verifica(tmp_path / "destino") as destino:
        monkeypatch.setenv("FV_OFFLINE", "1")
        destino.conn.execute("INSERT INTO fts_decision(ementa, inteiro_teor, court, class, official_id) "
                             "VALUES ('entrada local zzlocal', '', 'TCU', 'Acordao', 'LOCAL-1')")
        destino.conn.commit()
        assert install_snapshot(destino, pacote, aceitar_nao_vinculado=True)["status"] == "ok"
        # a instalação refaz o índice por inteiro, como na main: a entrada textual sem documento não sobrevive, então
        # uma consulta que a casaria não derruba a busca com EVIDENCIA_AUSENTE
        assert _achados(destino, "zzlocal") == 0 and _achados(destino, "termoexclusivoveto") == 0
        r = destino.pesquisar_jurisprudencia("zzlocal", tribunais=["tcu"])
        assert "EVIDENCIA_AUSENTE" not in json.dumps(r, default=str) and r.get("itens", []) == []


# ---- rodada 5 ---------------------------------------------------------------------------------------------------------
M_EMENTA, M_INTEIRO = "marcaementa", "marcainteiro"
TEXTO_OFICIAL = "TEXTOOFICIALVIGENTEMARCA"


def _misto(svc, vetada):
    """Tema 14 com ementa e inteiro teor em recibos diferentes: o de `vetada` ('ementa'|'inteiro_teor') é o de /api/.
    Devolve (id do recibo vetado, id do permitido, run_id de uma verificação feita ANTES da marca)."""
    d = svc.conn.execute("SELECT id FROM decision WHERE official_id='tema:14'").fetchone()[0]
    modelo = svc.conn.execute("SELECT * FROM decision_document WHERE decision_id=? LIMIT 1", (d,)).fetchone()
    permitido = modelo["capture_id"]
    legado = _recibo_api(svc)  # home legado: recibo gravado antes da marca
    svc.conn.execute("DELETE FROM decision_document WHERE decision_id=?", (d,))
    for i, (kind, marca) in enumerate((("ementa", M_EMENTA), ("inteiro_teor", M_INTEIRO))):
        texto = f"{marca} desvio de função do servidor"
        svc.conn.execute(
            "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (f"DOC-M{i}", d, legado if kind == vetada else permitido, modelo["extract_id"], kind, texto,
             hashlib.sha256(texto.encode()).hexdigest(), modelo["nivel_prova"], f"2026-12-0{i + 1} 00:00:00"))
    svc.conn.execute("UPDATE decision SET authority_attrs_json=? WHERE id=?", (json.dumps(
        {"attributes": {"species": "repetitivo"},
         "situacao_precedente": {"valor": "vigente", "texto_oficial": TEXTO_OFICIAL}}), d))
    repo.rebuild_decision_index(svc.conn)
    historico = svc.verificar_citacao(CITACAO)["run_id"]  # registro de antes da marca: a evidência pode ser o recibo legado
    if vetada == "inteiro_teor" and svc.obter_registro(historico)["politica"] == "completo":  # `sem_conteudo` não guarda o recibo em claro
        assert legado in json.dumps(svc.obter_registro(historico)["evidencias"])
    _remigrar(svc.conn)  # marca o recibo em /api/ e reindexa só a decisão afetada
    return legado, permitido, historico


def _cnj(sequencial="0000001", ano="2024", orgao="0100"):
    """Número CNJ inventado, com dígito verificador válido, de tribunal sem conector ao vivo (8.26)."""
    return f"{sequencial}-{98 - int(f'{sequencial}{ano}826{orgao}00') % 97:02d}.{ano}.8.26.{orgao}"


def _decisao_cnj(svc, legado, permitido, vetada, so_vetado=False):
    """Segunda decisão do acervo, de número CNJ, com ementa e inteiro teor; o de `vetada` está no recibo de /api/.
    Com `so_vetado`, os dois documentos ficam no recibo vetado. Devolve o número."""
    cnj = _cnj()
    d = svc.conn.execute("SELECT * FROM decision WHERE official_id='tema:14'").fetchone()
    cols = [k for k in d.keys() if k not in ("id", "official_id", "number")]
    svc.conn.execute(f"INSERT INTO decision(id, official_id, number, {','.join(cols)}) "
                     f"VALUES ('DEC-CNJ', 'cnj-1', ?, {','.join('?' * len(cols))})", (cnj, *[d[k] for k in cols]))
    modelo = svc.conn.execute("SELECT * FROM decision_document LIMIT 1").fetchone()
    for i, kind in enumerate(("ementa", "inteiro_teor")):
        texto = f"texto cnj permitido zzcnj{i}" if kind != vetada and not so_vetado else f"{M_EMENTA if i == 0 else M_INTEIRO} cnj"
        svc.conn.execute(
            "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (f"DOC-CNJ{i}", "DEC-CNJ", legado if kind == vetada or so_vetado else permitido, modelo["extract_id"], kind, texto,
             hashlib.sha256(texto.encode()).hexdigest(), modelo["nivel_prova"], f"2026-12-0{i + 1} 00:00:00"))
    svc.conn.execute("UPDATE decision SET authority_attrs_json=? WHERE id='DEC-CNJ'", (json.dumps(
        {"attributes": {"species": "repetitivo"}, "situacao_precedente": {"valor": "vigente", "texto_oficial": TEXTO_OFICIAL}}),))
    repo.rebuild_decision_index(svc.conn, ["DEC-CNJ"])
    _remigrar(svc.conn)
    return cnj


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_busca_por_cnj_de_decisao_so_com_recibo_vetado_nao_e_encontrada_nem_exata(tmp_path, monkeypatch, via):
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        legado = _legar(svc, "tema:14")  # recibo marcado; o mesmo recibo serve de base da decisão de número CNJ
        permitido = svc.conn.execute("SELECT id FROM capture WHERE url NOT LIKE '%/api/%'").fetchone()[0]
        cnj = _decisao_cnj(svc, legado, permitido, "ementa", so_vetado=True)
        amb = _ambiente(svc, monkeypatch)
        r = _chamar(amb, via, "pesquisar_jurisprudencia", q=cnj)
        assert r["status"] == "nao_confirmado_no_acervo" and r["itens"] == [] and r["resultados"] == []
        assert "OBTENCAO_EM_CAMINHO_VETADO" in r["aviso"] and legado not in json.dumps(r, default=str)
        svc.conn.execute("UPDATE decision_document SET capture_id=? WHERE id IN ('DOC-CNJ0', 'DOC-CNJ1')", (permitido,))  # recoleta
        svc.conn.commit()
        r = _chamar(amb, via, "pesquisar_jurisprudencia", q=cnj)
        assert r["status"] == "encontrada" and [i["relacao"] for i in r["itens"]] == ["exato"]
        assert r["itens"][0]["capture_id"] == permitido


def test_diretorio_exportado_aberto_como_home_nao_serve_recibo_vetado(tmp_path, monkeypatch):
    from freoa_verifica.snapshot import export_snapshot

    (tmp_path / "origem").mkdir()
    with _acervo_stj(tmp_path / "origem", monkeypatch) as origem:
        legado = _legar(origem)
        pacote = tmp_path / "pacote"
        assert export_snapshot(origem.conn, origem.home, pacote)["status"] == "ok"
    with Verifica(pacote) as aberto:  # o diretório exportado, aberto direto como home (sem instalação)
        assert _marcadas(aberto.conn) == [legado]
        r = aberto.obter_evidencia(legado, max_chars=300)
        assert r["status"] == "unavailable" and r["motivo"] == "EVIDENCIA_AUSENTE" and "texto" not in r
        assert aberto.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"


def test_sync_comum_reindexa_o_mes_so_vetado_uma_vez_e_a_rodada_seguinte_nao_pede_de_novo(monkeypatch, tmp_path):
    svc, baixados, sha, url, quando, corpo = _home_com_mes_antigo(monkeypatch, tmp_path)
    antigo = "2026-12-05T00:00:00+00:00"  # a obtenção do índice é anterior e só tem recibo marcado
    indice = sqlite3.connect(str(svc.home / "stj_fts.sqlite"))
    indice.execute("UPDATE fts_stj SET payload=json_set(payload,'$._resource_fetched_at',?) "
                   "WHERE json_extract(payload,'$._resource_sha256')=?", (antigo, sha))
    indice.commit()
    indice.close()
    repo.save_capture(svc.conn, Response(API, API, 200, {"content-type": "application/json"}, corpo, sha, antigo, [],
                                         "application/json"), "stj", home=svc.home)
    svc.conn.commit()
    baixados.clear()
    Verifica(tmp_path / "home").sincronizar(fontes=["stj"])
    assert baixados.count("20260731.json") == 1  # o mês escondido pelo filtro é baixado e reindexado
    assert _instantes_do_indice(svc.home, sha) == [quando]
    assert svc._get("stj").search("Ementa de", limite=50)  # volta a ser visível (nova obtenção, sem recibo marcado)
    baixados.clear()
    Verifica(tmp_path / "home").sincronizar(fontes=["stj"])
    assert "20260731.json" not in baixados  # rodada seguinte: mês em dia, sem novo pedido ao portal


def test_busca_textual_de_acordao_do_tcu_so_com_titulo_fica_igual_a_da_main(tmp_path):
    """Acórdão com título e sem sumário: o título vai ao campo `inteiro_teor` do índice e o documento é `ementa` com o
    mesmo texto. A saída é a da main (trecho do título); a regra de recibo vetado só age em decisão com recibo vetado."""
    with Verifica(tmp_path) as svc:
        svc.conn.execute("INSERT INTO source(id, authority, profile, hosts_json) VALUES ('tcu', 'TCU', 'tcu', '[]')")
        url = "https://pesquisa.apps.tcu.gov.br/ficticio/1"
        cap = repo.save_capture(svc.conn, Response(url, url, 200, {"content-type": "application/json"}, b"{}",
                                                   hashlib.sha256(b"{}").hexdigest(), "2026-12-01T00:00:00+00:00", [],
                                                   "application/json"), "tcu", home=svc.home)
        did = repo.upsert_decision(svc.conn, court="TCU", kind="acordao_tcu", class_="Acordao", number="1/2020",
                                   identity_status="confirmed", official_id="tcu:1/2020", authority_label="B")
        titulo = "Acordao ficticio sobre zzlicitacaoficticia"
        svc.conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind, text, sha256, nivel_prova) "
                         "VALUES ('DOC-TCU', ?, ?, 'ementa', ?, ?, 'ementa_capturada')",
                         (did, cap, titulo, hashlib.sha256(titulo.encode()).hexdigest()))
        repo.index_decision(svc.conn, ementa="", inteiro_teor=titulo, court="TCU",  # como grava a indexação de uma fonte ao vivo
                            class_="Acordao", official_id="tcu:1/2020")
        svc.conn.commit()
        r = svc.pesquisar_jurisprudencia("zzlicitacaoficticia", tribunais=["tcu"])
        item = [i for i in r["itens"] if i["classe_numero"] == "Acordao 1/2020"]
        assert len(item) == 1 and item[0]["ementa"] is None
        assert "zzlicitacaoficticia" in item[0]["trecho_inteiro_teor"] and item[0]["capture_id"] == cap


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("vetada", ["ementa", "inteiro_teor"])
def test_propriedade_decisao_mista_e_ausente_e_nenhum_campo_vetado_sai_por_nenhum_canal(tmp_path, monkeypatch, via, vetada):
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    monkeypatch.setenv("FV_REGISTRO", "completo")  # o registro guarda as evidências em claro
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        legado, permitido, historico = _misto(svc, vetada)
        cnj = _decisao_cnj(svc, legado, permitido, vetada)
        amb = _ambiente(svc, monkeypatch)
        marca_vetada, marca_ok = (M_EMENTA, M_INTEIRO) if vetada == "ementa" else (M_INTEIRO, M_EMENTA)
        respostas = [
            _chamar(amb, via, "pesquisar_jurisprudencia", q="desvio de função", tribunais=["stj"]),  # textual
            _chamar(amb, via, "pesquisar_jurisprudencia", q=CITACAO, tribunais=["stj"]),  # exata
            _chamar(amb, via, "obter_decisao", id="tema:14", tribunal="stj", parte="ementa"),
            _chamar(amb, via, "obter_decisao", id="tema:14", tribunal="stj", parte="inteiro_teor"),
            _chamar(amb, via, "obter_evidencia", capture_id=legado, max_chars=300),
            _chamar(amb, via, "obter_evidencia", capture_id=permitido, max_chars=300),
            _chamar(amb, via, "verificar_citacao", citacao=CITACAO),
            _chamar(amb, via, "verificar_texto", texto=f"Conforme o {CITACAO}, a tese vale."),
            _chamar(amb, via, "pesquisar_jurisprudencia", q=cnj, tribunais=["stj"]),  # busca por número CNJ
            _chamar(amb, via, "obter_registro", run_id=historico),  # registro anterior à marca
        ]
        # a consulta por marca devolve a própria marca (eco do `q`): vale pelos itens, não pelo texto
        assert _chamar(amb, via, "pesquisar_jurisprudencia", q=marca_vetada, tribunais=["stj"])["itens"] == []
        assert _chamar(amb, via, "pesquisar_jurisprudencia", q=marca_ok, tribunais=["stj"])["itens"] == []  # mista: ausente
        for i, r in enumerate(respostas):
            dump = json.dumps(r, ensure_ascii=False, default=str)
            if isinstance(r, dict) and r.get("capture_id") == legado:  # a recusa direta ecoa o id pedido, e só ele
                assert set(r) <= {"status", "capture_id", "motivo", "metadados", "acervo_incompleto"} and r["motivo"] == "OBTENCAO_EM_CAMINHO_VETADO"
                dump = dump.replace(legado, "")
            for proibido in (marca_vetada, TEXTO_OFICIAL, legado, "/api/3/action", '"valor": "vigente"'):
                assert proibido not in dump, (i, proibido, dump[:600])
        assert respostas[-2]["itens"] == [] and respostas[0]["itens"] == [] and respostas[1]["itens"] == []


def _registro_por(svc, monkeypatch, via, run):
    """`obter_registro` pelo adaptador; só os adaptadores MCP e REST dependem de `mcp` e `fastapi`."""
    if via == "python":
        return svc.obter_registro(run)
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    amb = _ambiente(svc, monkeypatch)
    if via == "rest_post":
        return amb["rest"].post(f"/v1/registros/{run}/conferencia", json={}).json()
    return _chamar(amb, via, "obter_registro", run_id=run)


def _sem_verified(r, registro, motivo="OBTENCAO_EM_CAMINHO_VETADO"):
    assert r["politica"] == registro and r["invalidado_por"] == "0106"
    assert r["integridade"]["confere"] is True  # o gravado segue conferindo; muda só a leitura
    for d in ("identity", "text", "temporal", "support"):
        assert r["estado"][d]["status"] != "verified", (d, r["estado"])
    assert r["estado"]["identity"] == {"status": "unknown", "reason_code": motivo}
    assert "DECISAO_CONFIRMADA_NA_CAPTURA" not in json.dumps(r)


@pytest.mark.parametrize("via", ["python", "mcp", "rest", "rest_post"])
@pytest.mark.parametrize("registro", ["completo", "sem_conteudo"])
@pytest.mark.parametrize("vetada", ["ementa", "inteiro_teor"])
def test_registro_anterior_a_marca_nao_publica_confirmacao_de_decisao_com_vinculo_vetado(tmp_path, monkeypatch, via, registro, vetada):
    monkeypatch.setenv("FV_REGISTRO", registro)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _legado, _permitido, historico = _misto(svc, vetada)  # com "ementa" o recibo do registro é o permitido: a decisão é a vetada
        antes = svc.conn.execute("SELECT * FROM run WHERE id=?", (historico,)).fetchone()
        _sem_verified(_registro_por(svc, monkeypatch, via, historico), registro)
        assert tuple(svc.conn.execute("SELECT * FROM run WHERE id=?", (historico,)).fetchone()) == tuple(antes)  # registro imutável


@pytest.mark.parametrize("registro", ["completo", "sem_conteudo"])
def test_registro_de_decisao_que_divide_o_recibo_com_decisao_vetada_tambem_sai_sem_verified(tmp_path, monkeypatch, registro):
    """Limite declarado: o recibo permitido do Tema 479 é o mesmo da decisão vetada (Tema 14); não se individualiza."""
    monkeypatch.setenv("FV_REGISTRO", registro)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "inteiro_teor")
        run = svc.verificar_citacao("Tema Repetitivo 479 do STJ")["run_id"]
        _sem_verified(svc.obter_registro(run), registro)


def test_conferencia_do_veto_sem_hmac_nao_conclui_e_nao_publica_verified(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "inteiro_teor")
        run = svc.conn.execute("SELECT id FROM run ORDER BY created_at DESC LIMIT 1").fetchone()[0]
        campos = _campos_do_registro(svc.conn.execute("SELECT * FROM run WHERE id=?", (run,)).fetchone())
        assert svc._registro_com_vinculo_vetado(campos, "sem_conteudo", lambda *a, **k: None) is None  # falha fechada


@pytest.mark.parametrize("registro", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("vetada", ["ementa", "inteiro_teor"])
def test_troca_da_chave_no_meio_da_operacao_nao_afeta_o_registro(tmp_path, monkeypatch, registro, vetada):
    """A chave é lida UMA vez por operação: outra chave válida depois da autenticação não vira `verified`."""
    from freoa_verifica import registro as reg
    monkeypatch.setenv("FV_REGISTRO", registro)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _legado, _permitido, historico = _misto(svc, vetada)
        real, leituras = reg.ler_chave_do_home, []

        def troca_depois_da_primeira(home):
            leituras.append(1)
            return real(home) if len(leituras) == 1 else b"\x07" * 32  # outra chave válida de 32 bytes

        monkeypatch.setattr(reg, "ler_chave_do_home", troca_depois_da_primeira)
        r = svc.obter_registro(historico)
        _sem_verified(r, registro)
        assert len(leituras) == 1


def _recoletar(svc, d, doc_id, kind, texto):
    """Recoleta de um documento da decisão `d`: o vínculo antigo sai de `decision_document` e entra o de um recibo novo."""
    url = f"https://exemplo.invalid/recoleta/{doc_id}"
    corpo = texto.encode()
    cap = repo.save_capture(svc.conn, Response(url, url, 200, {"content-type": "text/plain"}, corpo,
                                               hashlib.sha256(corpo).hexdigest(), "2026-12-12T00:00:00+00:00", [],
                                               "text/plain"), "stj", home=svc.home)
    modelo = svc.conn.execute("SELECT * FROM decision_document WHERE id=?", (doc_id,)).fetchone()
    svc.conn.execute("DELETE FROM decision_document WHERE id=?", (doc_id,))
    svc.conn.execute(
        "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)", (doc_id + "R", d, cap, modelo["extract_id"], kind, texto,
                                      hashlib.sha256(texto.encode()).hexdigest(), modelo["nivel_prova"], "2026-12-13 00:00:00"))
    svc.conn.commit()


@pytest.mark.parametrize("registro", ["completo", "sem_conteudo"])
def test_registro_continua_sem_verified_apos_recoleta_parcial_e_so_volta_apos_a_integral(tmp_path, monkeypatch, registro):
    """Recoleta só da parte permitida: o vínculo do recibo antigo some de `decision_document`, mas a decisão segue vetada
    pelo outro vínculo; o histórico guarda o vínculo. Só a recoleta que substitui o ÚLTIMO vínculo vetado libera."""
    monkeypatch.setenv("FV_REGISTRO", registro)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _legado, permitido, historico = _misto(svc, "ementa")  # ementa no recibo vetado; inteiro teor no permitido (o do registro)
        d = svc.conn.execute("SELECT decision_id FROM decision_document WHERE id='DOC-M0'").fetchone()[0]

        _recoletar(svc, d, "DOC-M1", "inteiro_teor", "inteiro teor recoletado fora do caminho vetado")  # parcial: o recibo do registro sai
        assert svc._decisao_vetada(d)
        assert permitido not in [r[0] for r in svc.conn.execute("SELECT capture_id FROM decision_document WHERE decision_id=?", (d,))]
        _sem_verified(svc.obter_registro(historico), registro)
        _recoletar(svc, d, "DOC-M0", "ementa", "ementa recoletada fora do caminho vetado")  # integral: o último vínculo vetado sai
        assert not svc._decisao_vetada(d)
        assert "invalidado_por" not in svc.obter_registro(historico)


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("registro", ["completo", "sem_conteudo"])
def test_registro_sem_recibo_vetado_segue_igual_ao_gravado(tmp_path, monkeypatch, via, registro):
    monkeypatch.setenv("FV_REGISTRO", registro)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        run = svc.verificar_citacao("Tema Repetitivo 479 do STJ")["run_id"]  # decisão sem vínculo vetado
        r = _registro_por(svc, monkeypatch, via, run)
        gravado = json.loads(svc.conn.execute("SELECT result_json FROM run WHERE id=?", (run,)).fetchone()[0])
        assert "invalidado_por" not in r and r["integridade"]["confere"] is True
        for d in ("identity", "text", "temporal", "support"):
            assert r["estado"][d] == {"status": (gravado.get(d) or {}).get("status"),
                                      "reason_code": (gravado.get(d) or {}).get("reason_code")}
            assert r["estado"][d]["reason_code"] != "OBTENCAO_EM_CAMINHO_VETADO"


def test_checkpoint_vale_com_recibo_permitido_mesmo_que_os_bytes_tenham_recibo_vetado(monkeypatch, tmp_path):
    baixados: list[str] = []
    pedidos: list = []
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=_servidor(baixados), pedidos=pedidos)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path / "home")
    antigo = svc._get("stj")
    antigo.sync_state, antigo.resource_dir = SyncState(svc.conn), svc.home / "stj-resources"
    antigo.sync(precedentes=False)
    orgaos = len([p for p in stj_mod._ESPELHOS if p != stj_mod._PRECEDENTES])
    # um mês antigo (fora dos 2 recentes): os mesmos bytes ganham um recibo em /api/ (histórico) e um recibo permitido
    sha, url = svc.conn.execute(
        "SELECT json_extract(payload_json,'$.sha256'), json_extract(payload_json,'$.url') FROM sync_state "
        "WHERE fonte='stj_resource' AND json_extract(payload_json,'$.mes')='202607' LIMIT 1").fetchone()
    corpo = (antigo.resource_dir / f"{sha}.json").read_bytes()
    fonte = "stj"
    svc.conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('stj','STJ','stj','[]')")
    for u in (API, url):
        repo.save_capture(svc.conn, Response(u, u, 200, {"content-type": "application/json"}, corpo, sha,
                                             "2026-12-11T12:00:00+00:00", [], "application/json"), fonte, home=svc.home)
    _remigrar(svc.conn)
    assert len(_marcadas(svc.conn)) == 1
    svc.conn.commit()
    baixados.clear()
    pedidos.clear()
    Verifica(tmp_path / "home").sincronizar(fontes=["stj"])
    # o mês antigo NÃO volta à rede: só as 2 revalidações obrigatórias por órgão
    assert sorted(n for n in baixados if n.endswith(".json")) == sorted(["20260930.json", "20260831.json"] * orgaos)
    assert _paginas_de_espelhos(pedidos) == orgaos


def test_migracao_reindexa_mais_de_999_decisoes_afetadas_em_lotes(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        d = svc.conn.execute("SELECT * FROM decision WHERE official_id='tema:14'").fetchone()
        dd = svc.conn.execute("SELECT * FROM decision_document WHERE decision_id=? LIMIT 1", (d["id"],)).fetchone()
        legado = _recibo_api(svc)  # home legado: recibo gravado antes da marca
        dcols = [k for k in d.keys() if k not in ("id", "official_id")]
        kcols = [k for k in dd.keys() if k not in ("id", "decision_id", "capture_id")]
        ccols = [r[1] for r in svc.conn.execute("PRAGMA table_info(capture)")]
        modelo_cap = dict(zip(ccols, svc.conn.execute(f"SELECT {','.join(ccols)} FROM capture WHERE id=?", (legado,)).fetchone()))
        for i in range(1200):  # um recibo vetado por decisão: também passam de 999 as capturas recém-marcadas
            vals = {**modelo_cap, "id": f"CAP-L{i}", "url": f"{API}&n={i}", "final_url": f"{API}&n={i}"}
            svc.conn.execute(f"INSERT INTO capture({','.join(ccols)}) VALUES ({','.join('?' * len(ccols))})", [vals[c] for c in ccols])
            svc.conn.execute(f"INSERT INTO decision(id, official_id, {','.join(dcols)}) VALUES (?,?,{','.join('?' * len(dcols))})",
                             (f"DEC-L{i}", f"lote-{i}", *[d[k] for k in dcols]))
            svc.conn.execute(
                f"INSERT INTO decision_document(id, decision_id, capture_id, {','.join(kcols)}) VALUES (?,?,?,{','.join('?' * len(kcols))})",
                (f"DOC-L{i}", f"DEC-L{i}", f"CAP-L{i}", *[dd[k] for k in kcols]))
        repo.rebuild_decision_index(svc.conn)
        assert svc.conn.execute("SELECT COUNT(*) FROM fts_decision WHERE official_id LIKE 'lote-%'").fetchone()[0] == 1200
        svc.conn.commit()
        svc.conn.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)  # o teto clássico de parâmetros
        _remigrar(svc.conn)
        assert svc.conn.execute("SELECT COUNT(*) FROM fts_decision WHERE official_id LIKE 'lote-%'").fetchone()[0] == 0
        repo.rebuild_decision_index(svc.conn, [f"DEC-L{i}" for i in range(1200)])  # a API pública também faz lotes


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_documento_sem_recibo_junto_de_recibo_vetado_nao_sustenta_busca_cnj(tmp_path, monkeypatch, via):
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        legado = _legar(svc, "tema:14")
        permitido = svc.conn.execute("SELECT id FROM capture WHERE url NOT LIKE '%/api/%'").fetchone()[0]
        cnj = _decisao_cnj(svc, legado, permitido, "ementa", so_vetado=True)
        svc.conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind, text, nivel_prova) "
                         "VALUES ('DOC-SEM-RECIBO', 'DEC-CNJ', NULL, 'inteiro_teor', NULL, 'metadados')")
        svc.conn.commit()
        r = _chamar(_ambiente(svc, monkeypatch), via, "pesquisar_jurisprudencia", q=cnj)
        assert r["status"] == "nao_confirmado_no_acervo" and r["itens"] == []


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_gravacao_ordinaria_de_recibo_em_api_marca_na_hora_e_o_home_reaberto_nao_serve(
        verifica_populada, _lsa_art254a, monkeypatch, via):
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    svc, rw, doc = verifica_populada
    body, _, entry = _lsa_art254a
    rw2 = svc.indexar_obra(source_id="planalto", work_key=rw.work_key, document=doc, body=body, url=API,
                           fetched_at="2026-12-10T00:00:00+00:00", content_type="text/html; charset=windows-1252")
    cid = rw2.capture_id
    caminho = doc.provisions[0].path
    assert svc.conn.execute("SELECT url FROM capture WHERE id=?", (cid,)).fetchone()[0] == API
    svc.conn.commit()
    home = svc.home
    svc.close()
    with Verifica(home=home) as aberto:  # home reaberto: nenhuma migração nem recálculo a refazer a marca
        assert _marcadas(aberto.conn) == [cid]
        r = _chamar(_ambiente(aberto, monkeypatch), via, "obter_evidencia", capture_id=cid, max_chars=300)
        assert r["status"] == "unavailable" and r["motivo"] == "EVIDENCIA_AUSENTE" and "texto" not in r
        d = _chamar(_ambiente(aberto, monkeypatch), via, "obter_dispositivo", work_id=rw2.work_id, caminho=caminho)
        assert cid not in json.dumps(d, default=str) and d["status"] == "unavailable"  # nem o ID marcado nem o texto


def test_semente_apos_falha_da_listagem_nao_devolve_a_permitido_o_que_veio_de_api(tmp_path, monkeypatch):
    """Recibo legado de URL inicial `/api/` e URL final `/dataset/` (o índice guarda só a final): sem recoleta, nem a semente
    refaz o vínculo, nem a busca do conector entrega o item, e a decisão segue `unknown`."""
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        conector = svc._get("stj")
        assert conector.search("desvio de função", limite=5)  # antes: o índice entrega o item
        antigo = svc.conn.execute("SELECT * FROM capture WHERE url NOT LIKE '%/api/%'").fetchone()
        corpo = blobs.get_blob(antigo["sha256"], home=svc.home)
        quando = "2026-12-05T00:00:00+00:00"  # a obtenção legada tem instante próprio; o índice aponta para ela
        resp = Response(API, antigo["final_url"], 200, {"content-type": "text/csv"}, corpo, antigo["sha256"],
                        quando, [], "text/csv")
        legado = repo.save_capture(svc.conn, resp, "stj", home=svc.home)
        indice = sqlite3.connect(str(svc.home / "stj_fts.sqlite"))
        indice.execute("UPDATE fts_stj SET payload=json_set(payload,'$._resource_fetched_at',?) "
                       "WHERE json_extract(payload,'$._resource_sha256')=?", (quando, antigo["sha256"]))
        indice.commit()
        indice.close()
        svc.conn.execute("DELETE FROM capture_marca")
        svc.conn.execute("UPDATE decision_document SET capture_id=?", (legado,))
        _remigrar(svc.conn)
        assert _marcadas(svc.conn) == [legado] and svc.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"

        def listagem_falha(pkg, portao=None):
            raise Unavailable(LISTAGEM_INESPERADA)

        monkeypatch.setattr(conector, "listar_recursos", listagem_falha)
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        SementeSync(svc, rate_delay=0, fontes=["stj"]).sync_stj()
        monkeypatch.setenv("FV_OFFLINE", "1")
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"
        assert svc.obter_decisao("tema:14", tribunal="stj")["status"] == "parte_indisponivel"
        assert svc.conn.execute("SELECT COUNT(*) FROM capture WHERE sha256=?", (antigo["sha256"],)).fetchone()[0] == 2
        # o índice não mostra entrada de obtenção por /api/: nem busca nem `resolve`
        assert conector.search("desvio de função", limite=5) == [] and conector.resolve("tema:14") is None


def _home_com_mes_antigo(monkeypatch, tmp_path):
    """Home sincronizado uma vez; devolve (svc, baixados, sha, url permitida, instante do índice, corpo)."""
    baixados: list[str] = []
    ph.instalar(monkeypatch, tmp_path / "portao", conteudo=_servidor(baixados), pedidos=[])
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path / "home")
    antigo = svc._get("stj")
    antigo.sync_state, antigo.resource_dir = SyncState(svc.conn), svc.home / "stj-resources"
    antigo.sync(precedentes=False)
    payload = json.loads(svc.conn.execute(
        "SELECT payload_json FROM sync_state WHERE fonte='stj_resource' AND json_extract(payload_json,'$.mes')='202607' LIMIT 1"
    ).fetchone()[0])
    sha, url = payload["sha256"], payload["url"]
    indice = sqlite3.connect(str(svc.home / "stj_fts.sqlite"))
    quando = indice.execute("SELECT json_extract(payload,'$._resource_fetched_at') FROM fts_stj "
                            "WHERE json_extract(payload,'$._resource_sha256')=? LIMIT 1", (sha,)).fetchone()[0]
    indice.close()
    svc.conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES ('stj','STJ','stj','[]')")
    return svc, baixados, sha, url, quando, (antigo.resource_dir / f"{sha}.json").read_bytes()


def _instantes_do_indice(home, sha):
    indice = sqlite3.connect(str(home / "stj_fts.sqlite"))
    try:
        return [r[0] for r in indice.execute("SELECT json_extract(payload,'$._resource_fetched_at') FROM fts_stj "
                                             "WHERE json_extract(payload,'$._resource_sha256')=?", (sha,))]
    finally:
        indice.close()


def test_indice_que_aponta_para_obtencao_vetada_com_recibo_permitido_ja_gravado_e_reindexado(monkeypatch, tmp_path):
    svc, baixados, sha, url, quando, corpo = _home_com_mes_antigo(monkeypatch, tmp_path)
    resposta = lambda u, t: Response(u, u, 200, {"content-type": "application/json"}, corpo, sha, t,  # noqa: E731
                                     [], "application/json")
    repo.save_capture(svc.conn, resposta(API, quando), "stj", home=svc.home)  # obtenção vetada = a do índice
    repo.save_capture(svc.conn, resposta(url, "2026-12-12T00:00:00+00:00"), "stj", home=svc.home)  # já há permitido
    svc.conn.commit()
    assert _instantes_do_indice(svc.home, sha) == [quando]
    Verifica(tmp_path / "home").sincronizar(fontes=["stj"])
    assert _instantes_do_indice(svc.home, sha) == ["2026-12-12T00:00:00+00:00"]  # reindexado para o recibo permitido


def test_recibo_permitido_com_os_mesmos_bytes_e_instante_do_vetado_vale(monkeypatch, tmp_path):
    svc, baixados, sha, url, quando, corpo = _home_com_mes_antigo(monkeypatch, tmp_path)
    resposta = lambda u: Response(u, u, 200, {"content-type": "application/json"}, corpo, sha, quando,  # noqa: E731
                                  [], "application/json")
    repo.save_capture(svc.conn, resposta(API), "stj", home=svc.home)
    repo.save_capture(svc.conn, resposta(url), "stj", home=svc.home)
    svc.conn.commit()
    antes = _instantes_do_indice(svc.home, sha)
    Verifica(tmp_path / "home")._get("stj")  # abrir o conector não altera o índice
    assert antes and _instantes_do_indice(svc.home, sha) == antes  # o veto é do recibo: o permitido sustenta o índice


def test_saida_de_cnj_de_outro_tribunal_sem_recibo_marcado_fica_como_na_main(tmp_path, monkeypatch):
    """Decisão confirmada do TJSP cujo único documento não tem texto nem captura, sem nenhuma marca: `encontrada`/`exato`."""
    pytest.importorskip("mcp")
    pytest.importorskip("fastapi")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        cnj = _cnj()
        d = svc.conn.execute("SELECT * FROM decision WHERE official_id='tema:14'").fetchone()
        cols = [k for k in d.keys() if k not in ("id", "official_id", "number", "court")]
        svc.conn.execute(f"INSERT INTO decision(id, official_id, number, court, {','.join(cols)}) "
                         f"VALUES ('DEC-TJSP', 'tjsp-1', ?, 'TJSP', {','.join('?' * len(cols))})", (cnj, *[d[k] for k in cols]))
        svc.conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, kind, text, nivel_prova) "
                         "VALUES ('DOC-TJSP', 'DEC-TJSP', NULL, 'ementa', NULL, 'metadados')")
        svc.conn.commit()
        amb = _ambiente(svc, monkeypatch)
        for via in ("python", "mcp", "rest"):
            r = _chamar(amb, via, "pesquisar_jurisprudencia", q=cnj)
            assert r["status"] == "encontrada" and [i["relacao"] for i in r["itens"]] == ["exato"], (via, r)


def test_indice_ja_aberto_filtra_na_leitura_apos_marca_posterior(tmp_path, monkeypatch):
    """Conector aberto antes da marca; 1º hit de obtenção vetada, 2º permitido: resolve, fetch, total, limite 1 e health."""
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        c = svc._get("stj")
        antigo = svc.conn.execute("SELECT * FROM capture WHERE url NOT LIKE '%/api/%'").fetchone()
        corpo = blobs.get_blob(antigo["sha256"], home=svc.home)
        quando = "2026-12-05T00:00:00+00:00"
        indice = sqlite3.connect(str(svc.home / "stj_fts.sqlite"))
        indice.execute("UPDATE fts_stj SET payload=json_set(payload,'$._resource_fetched_at',?)", (quando,))
        indice.execute("INSERT INTO fts_stj(key, title, ementa, organ, rapporteur, decision_date, class_name, payload) "
                       "SELECT 'extra', title, ementa, organ, rapporteur, decision_date, class_name, "
                       "json_set(payload,'$._resource_sha256',?, '$._resource_fetched_at','2026-12-12T00:00:00+00:00') "
                       "FROM fts_stj LIMIT 1", ("a" * 64,))
        indice.commit()
        indice.close()
        total = c.search("desvio de função", limite=5).total
        assert total == 2 and c.resolve("tema:14") is not None
        repo.save_capture(svc.conn, Response(API, antigo["final_url"], 200, {"content-type": "text/csv"}, corpo,
                                             antigo["sha256"], quando, [], "text/csv"), "stj", home=svc.home)  # marca posterior
        achados = c.search("desvio de função", limite=1)
        assert [x.key for x in achados] == ["extra"] and achados.total == 1 < total  # sem falso zero e sem total vetado
        assert c.resolve("tema:14") is None
        with pytest.raises(Unavailable):
            c.fetch(_candidato(antigo["sha256"], antigo["final_url"], quando))  # candidato obtido antes da marca


# ---- rodada 5 (lista fechada) -----------------------------------------------------------------------------------------
def _nova_captura(svc, corpo=b"corpo-b", url=f"https://{HOST}/dataset/p/resource/z/download/b.csv", quando="2026-12-03T00:00:00+00:00"):
    return repo.save_capture(svc.conn, Response(url, url, 200, {"content-type": "text/csv"}, corpo,
                                                hashlib.sha256(corpo).hexdigest(), quando, [], "text/csv"), "stj", home=svc.home)


def _linha_do_indice(home):
    ix = sqlite3.connect(str(home / "stj_fts.sqlite"))
    try:
        p = json.loads(ix.execute("SELECT payload FROM fts_stj LIMIT 1").fetchone()[0])
        return p["_resource_sha256"], p["_resource_url"]
    finally:
        ix.close()


def test_indice_so_libera_linha_marcada_com_recibo_permitido_da_url_dela_e_a_regra_vale_sem_a_tabela_de_marcas(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        sha, url = _linha_do_indice(svc.home)
        quando = "2026-12-06T00:00:00+00:00"
        ix = sqlite3.connect(str(svc.home / "stj_fts.sqlite"))
        ix.execute("UPDATE fts_stj SET payload=json_set(payload,'$._resource_fetched_at',?)", (quando,))
        ix.commit()
        ix.close()
        corpo = blobs.get_blob(sha, home=svc.home)
        grava = lambda u, f: repo.save_capture(svc.conn, Response(u, f, 200, {"content-type": "text/csv"}, corpo, sha, quando,  # noqa: E731
                                                                   [], "text/csv"), "stj", home=svc.home)
        c = svc._get("stj")
        total = int(_probes(c.health())["documento"][1].removeprefix("fts="))
        assert total >= 1
        grava(f"https://{HOST}/%61pi/x", url)  # a regra da migração marca (decodifica `%61`), mesmo sem a tabela de marcas
        svc.conn.execute("DROP TABLE capture_marca")
        svc.conn.commit()
        assert c._count() == 0 and _probes(c.health())["documento"][1] != f"fts={total}"  # health não conta a linha vetada
        assert c.search("desvio de função", limite=5) == [] and c.resolve("tema:14") is None
        grava(f"https://{HOST}/dataset/outro/x.csv", f"https://{HOST}/dataset/outro/x.csv")  # permitido, mas de OUTRA URL
        svc.conn.commit()
        assert c.search("desvio de função", limite=5) == [] and c.resolve("tema:14") is None
        grava(f"https://{HOST}/dataset/p/resource/r/download/a.csv", url)  # permitido com a URL da linha: libera
        svc.conn.commit()
        assert c.search("desvio de função", limite=5) and c.resolve("tema:14") is not None
        assert _probes(c.health())["documento"][1] == f"fts={total}"  # liberada: volta a contar


def test_erro_de_proveniencia_no_documento_deixa_a_colecao_indisponivel_pela_fachada(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        sha, _ = _linha_do_indice(svc.home)
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        conector = svc._get("stj")
        original = conector.fetch

        def fetch_sem_proveniencia(cand):
            if cand.metadata.get("_resource_sha256"):
                raise Unavailable("stj_proveniencia_indisponivel")
            return original(cand)

        monkeypatch.setattr(conector, "fetch", fetch_sem_proveniencia)
        monkeypatch.setattr(conector, "sync", lambda **kw: (setattr(conector, "last_failures", []), 0)[1])  # coleta sem falha própria
        svc.conn.execute("DELETE FROM sync_state WHERE fonte IN ('stj','stj_doc')")
        svc.conn.commit()
        svc.sincronizar(fontes=["stj"], semente=True)
        estados = {r[0] for r in svc.conn.execute("SELECT status FROM sync_state WHERE fonte='stj'")}
        assert estados and "capturado" not in estados, estados  # a coleção nunca fica capturada com erro de proveniência


def _home_com_recibo_api(tmp_path, monkeypatch, _lsa_art254a):
    from tests.conftest import LSA_KEY, WORK_DATE_LSA
    from tests.fixture_util import guardar_data_da_captura

    body, doc, entry = _lsa_art254a
    monkeypatch.setenv("FV_OFFLINE", "1")
    guardar_data_da_captura(monkeypatch, entry["capturado_em"])
    svc = Verifica(tmp_path / "home")
    svc.indexar_obra(source_id="planalto", work_key=LSA_KEY, document=doc, body=body, url=API, fetched_at=entry.get("capturado_em"),
                     work_date=WORK_DATE_LSA, label="Lei nº 6.404/1976", content_type="text/html; charset=windows-1252")
    marcados = _marcadas(svc.conn)
    assert marcados
    return svc, marcados


def test_manifesto_nao_expoe_o_id_de_recibo_marcado_na_exportacao_e_na_leitura_de_pacote_antigo(tmp_path, monkeypatch, _lsa_art254a):
    from freoa_verifica.snapshot import export_snapshot, snapshot_info

    svc, marcados = _home_com_recibo_api(tmp_path, monkeypatch, _lsa_art254a)
    with svc:
        pacote = tmp_path / "pacote"
        assert export_snapshot(svc.conn, svc.home, pacote)["status"] == "ok"
        assert not set(marcados) & set(snapshot_info(svc, pacote)["parser_version_por_capture"])
        # pacote exportado antes desta versão: o mapa do manifesto traz o ID de /api/ (só o manifesto é reescrito, como a versão antiga)
        arq = pacote / "MANIFEST.json"
        manifesto = json.loads(arq.read_text(encoding="utf-8"))
        manifesto["parser_version_por_capture"] = {marcados[0]: "v1", "CAP-OUTRO": "v2"}
        arq.write_text(json.dumps(manifesto), encoding="utf-8")
        info = svc.snapshot_info(str(pacote))
        assert info["parser_version_por_capture"] == {"CAP-OUTRO": "v2"} and info["db_sha256"]
        manifesto["blob_refs"] = [{"sha256": "a" * 64, "url": API, "final_url": API}, {"sha256": "b" * 64, "url": f"https://{HOST}/dataset/x", "final_url": None}]
        manifesto["hashes_blobs"] = ["a" * 64, "b" * 64]
        manifesto["blob_sha256"] = {h: h for h in manifesto["hashes_blobs"]}
        arq.write_text(json.dumps(manifesto), encoding="utf-8")
        info = svc.snapshot_info(str(pacote))
        assert [r["sha256"] for r in info["blob_refs"]] == ["b" * 64] and info["hashes_blobs"] == ["b" * 64]
        assert info["blob_sha256"] == {"b" * 64: "b" * 64}
        # banco do pacote ilegível: falha fechada (mapa omitido), o resto do manifesto segue
        (pacote / manifesto["db_arquivo"]).write_bytes(b"nao e um banco")
        info = svc.snapshot_info(str(pacote))
        assert "parser_version_por_capture" not in info and info["db_sha256"] == manifesto["db_sha256"]


def test_exportacao_sem_referencia_nem_mapa_de_recibo_api_e_falha_fechada_ao_decidir(tmp_path, monkeypatch, _lsa_art254a):
    from freoa_verifica import snapshot as snap

    svc, _ = _home_com_recibo_api(tmp_path, monkeypatch, _lsa_art254a)
    with svc:
        monkeypatch.setattr(snap, "BLOB_SIZE_LIMIT", 0)  # força o modo `texto_somente` sem 1,5 GiB
        assert svc.snapshot_export(tmp_path / "p1")["status"] == "ok"
        m = json.loads((tmp_path / "p1" / "MANIFEST.json").read_text(encoding="utf-8"))
        assert m["blobs_completos"] is False and m["blob_refs"] == [] and m["hashes_blobs"] == []

        def falha(url):
            raise sqlite3.DatabaseError("leitura das marcas")

        monkeypatch.setattr(snap, "_em_api", falha)
        monkeypatch.setattr(snap, "BLOB_SIZE_LIMIT", 1 << 40)
        assert svc.snapshot_export(tmp_path / "p2")["status"] == "ok"
        assert json.loads((tmp_path / "p2" / "MANIFEST.json").read_text(encoding="utf-8"))["parser_version_por_capture"] == {}


def test_home_pre_022_em_somente_leitura_calcula_a_marca_em_memoria(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _legar(svc, "tema:14")
        svc.conn.execute("DROP TABLE capture_marca")
        svc.conn.execute("DELETE FROM schema_version WHERE version=22")
        svc.conn.commit()
        home = svc.home
    monkeypatch.setenv("FV_READ_ONLY", "1")
    with Verifica(home) as ro:
        assert ro.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"
        assert ro.obter_decisao("tema:14", tribunal="stj")["motivo"] == "OBTENCAO_EM_CAMINHO_VETADO"
        assert ro.obter_decisao("tema:479", tribunal="stj")["status"] == "encontrada"


def test_home_pre_022_em_somente_leitura_nao_acha_termo_exclusivo_do_texto_vetado(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _deixar_so_o_inteiro_vetado(svc)
        svc.conn.execute("UPDATE fts_decision SET inteiro_teor=inteiro_teor||' termoexclusivoveto' WHERE official_id='tema:14'")
        svc.conn.execute("DROP TABLE capture_marca")  # FTS antigo (com o texto vetado) e sem marcas: home anterior à 022
        svc.conn.execute("DELETE FROM schema_version WHERE version=22")
        svc.conn.commit()
        home = svc.home
    monkeypatch.setenv("FV_READ_ONLY", "1")
    with Verifica(home) as ro:
        r = ro.pesquisar_jurisprudencia("termoexclusivoveto", tribunais=["stj"])
        assert not [i for i in r["itens"] if i.get("capture_id")]


def test_decisao_so_vetada_nao_entra_na_cobertura_nem_na_ambiguidade_do_id(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        svc.conn.execute("UPDATE decision SET organ='ORGAOSOVETADOX' WHERE official_id='tema:14'")
        _legar(svc, "tema:14")
        exata = svc.pesquisar_jurisprudencia("Tema Repetitivo 14", tribunais=["stj"])
        assert exata["status"] == "nao_confirmado_no_acervo" and "ORGAOSOVETADOX" not in json.dumps(exata, default=str)
        d = svc.conn.execute("SELECT * FROM decision WHERE official_id='tema:14'").fetchone()
        cols = [k for k in d.keys() if k not in ("id", "court")]
        svc.conn.execute(f"INSERT INTO decision(id, court, {','.join(cols)}) VALUES ('DEC-OUT', 'TJSP', {','.join('?' * len(cols))})",
                         [d[k] for k in cols])  # mesmo official_id em outro tribunal: este é o permitido
        doc = svc.conn.execute("SELECT * FROM decision_document WHERE decision_id!=? AND capture_id IS NOT NULL "
                               "AND capture_id NOT IN (SELECT capture_id FROM capture_marca) LIMIT 1", (d["id"],)).fetchone()
        svc.conn.execute("INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova) "
                         "VALUES ('DOC-OUT', 'DEC-OUT', ?, ?, ?, ?, ?, ?)",
                         (doc["capture_id"], doc["extract_id"], doc["kind"], doc["text"], doc["sha256"], doc["nivel_prova"]))
        svc.conn.commit()
        r = svc.obter_decisao("tema:14")  # sem tribunal: o vetado não conta como colisão nem aparece
        assert r["status"] == "encontrada" and r["tribunal"] == "TJSP"


def test_registro_historico_com_a_tripla_marcada_nao_confere(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        legado, _, historico = _misto(svc, "inteiro_teor")
        cap = svc.conn.execute("SELECT sha256, url FROM capture WHERE id=?", (legado,)).fetchone()
        tripla = {"capture_id": legado, "sha256": cap["sha256"], "url": cap["url"]}
        r = svc.obter_registro(historico, evidencias=[tripla])
        assert r["confere_evidencias"] == [{"capture_id": legado, "confere": False, "motivo": "OBTENCAO_EM_CAMINHO_VETADO"}]


def _versoes(conn):
    return {r[0] for r in conn.execute("SELECT version FROM schema_version")}


@pytest.mark.parametrize("registro", ["completo", "sem_conteudo"])
def test_banco_que_recebeu_a_022_publicada_ganha_o_historico_pela_023_sem_apagar_versao(tmp_path, monkeypatch, registro):
    """Banco na 021 -> 022 como publicada -> `apply_migrations` com o código novo: a 023 instala o historico, e a recoleta
    parcial não devolve `verified` (nem na consulta atual, nem no registro anterior). `schema_version` nunca é editada."""
    from freoa_verifica.store import db as db_mod
    monkeypatch.setenv("FV_REGISTRO", registro)
    todas = db_mod._migration_files
    with monkeypatch.context() as m:
        m.setattr(db_mod, "_migration_files", lambda: [x for x in todas() if x[0] <= 22])  # só até a 022 publicada
        svc = _acervo_stj(tmp_path, monkeypatch)
    with svc:
        assert max(_versoes(svc.conn)) == 22
        assert not svc.conn.execute("SELECT 1 FROM sqlite_master WHERE name='decision_document_historico'").fetchone()
        _legado, _permitido, historico = _misto(svc, "ementa")
        apply_migrations(svc.conn)  # o código novo traz a 023
        svc.conn.commit()
        assert 23 in _versoes(svc.conn) and 22 in _versoes(svc.conn)
        assert svc.conn.execute("SELECT 1 FROM sqlite_master WHERE name='decision_document_historico'").fetchone()
        d = svc.conn.execute("SELECT decision_id FROM decision_document WHERE id='DOC-M0'").fetchone()[0]
        _recoletar(svc, d, "DOC-M1", "inteiro_teor", "inteiro teor recoletado fora do caminho vetado")  # parcial
        assert svc._decisao_vetada(d)
        assert svc.verificar_citacao(CITACAO)["identity"]["status"] == "unknown"
        _sem_verified(svc.obter_registro(historico), registro)


def _par_historico(conn, d, c):
    return conn.execute("SELECT COUNT(*) FROM decision_document_historico WHERE decision_id=? AND capture_id=?",
                        (d, c)).fetchone()[0]


def test_upsert_repetido_em_decision_document_nao_aborta_nem_perde_o_historico(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        c = svc.conn
        linha = c.execute("SELECT * FROM decision_document LIMIT 1").fetchone()
        cols = list(linha.keys())
        sql = (f"INSERT INTO decision_document({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
               "ON CONFLICT(id) DO UPDATE SET text=excluded.text, capture_id=excluded.capture_id")
        assert _par_historico(c, linha["decision_id"], linha["capture_id"]) == 1  # par atual já é histórico
        c.execute(sql, tuple(linha))  # repete o par atual
        c.execute(sql, tuple(linha))
        outro = _recibo_api(svc)
        novo = dict(linha, capture_id=outro)
        c.execute(sql, tuple(novo.values()))  # par novo
        c.execute(sql, tuple(linha))  # volta ao par que já é histórico
        c.commit()
        assert _par_historico(c, linha["decision_id"], linha["capture_id"]) == 1
        assert _par_historico(c, linha["decision_id"], outro) == 1
        assert c.execute("SELECT capture_id FROM decision_document WHERE id=?", (linha["id"],)).fetchone()[0] == linha["capture_id"]


def test_indices_da_023(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        idx = {r[0]: r[1] for r in svc.conn.execute(
            "SELECT name, tbl_name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_decision_document%'")}
        assert idx["idx_decision_document_capture"] == "decision_document"
        assert idx["idx_decision_document_historico_capture"] == "decision_document_historico"
        plano = " ".join(str(tuple(r)) for r in svc.conn.execute(
            "EXPLAIN QUERY PLAN SELECT decision_id FROM decision_document_historico WHERE capture_id=?", ("x",)))
        assert "idx_decision_document_historico_capture" in plano


@pytest.mark.parametrize("registro", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("vetada", ["ementa", "inteiro_teor"])
def test_chave_que_muda_entre_o_compromisso_e_o_mac_da_gravacao_nao_publica_verified(tmp_path, monkeypatch, registro, vetada):
    """A gravação lê a chave UMA vez: se o leitor devolvesse A e depois B, compromisso e MAC ainda usariam a mesma chave."""
    from freoa_verifica import registro as reg
    monkeypatch.setenv("FV_REGISTRO", registro)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        from freoa_verifica import service as service_mod
        real, gravando, leituras = reg.chave_do_home, [], []

        def a_depois_b(home, conn=None):  # só durante a gravação do registro: a 1ª leitura devolve a chave do home (A), as demais B
            if not gravando:
                return real(home, conn)
            leituras.append(1)
            return real(home, conn) if len(leituras) == 1 else b"\x07" * 32

        gravar = service_mod.persistir_resultado

        def gravar_com_troca(*a, **k):
            gravando.append(1)
            leituras.clear()
            try:
                return gravar(*a, **k)
            finally:
                gravando.clear()
                assert len(leituras) <= 1  # a gravação lê a chave no máximo uma vez

        monkeypatch.setattr(reg, "chave_do_home", a_depois_b)
        monkeypatch.setattr(service_mod, "persistir_resultado", gravar_com_troca)
        _legado, _permitido, historico = _misto(svc, vetada)
        _sem_verified(svc.obter_registro(historico), registro)


@pytest.mark.parametrize("vetada", ["ementa", "inteiro_teor"])
def test_limite_declarado_registro_antigo_com_chaves_diferentes_nao_e_detectado(tmp_path, monkeypatch, vetada):
    """LIMITE DECLARADO (CHANGELOG e docstring de `_registro_com_vinculo_vetado`): registro gravado ANTES desta versão com o
    compromisso sob a chave A e o MAC sob B (troca de chave durante a gravação) NÃO tem o veto detectado; só a gravação nova
    (uma leitura da chave) fecha o caso. Este teste fixa o limite: se passar a ser detectado, atualizar a documentação."""
    from freoa_verifica import registro as reg
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        real_hmac = reg.hmac_com_chave
        monkeypatch.setattr(reg, "hmac_com_chave",
                            lambda chave, campo, valor: real_hmac(b"\x09" * 32 if campo == "evidencia" else chave, campo, valor))
        _legado, _permitido, historico = _misto(svc, vetada)
        monkeypatch.setattr(reg, "hmac_com_chave", real_hmac)
        r = svc.obter_registro(historico)
        assert r["integridade"]["confere"] is True
        assert "invalidado_por" not in r  # o limite: o registro antigo inconsistente passa sem ser invalidado


def _gravar_registro(svc, politica, evidencias, identity=("verified", "DECISAO_CONFIRMADA_NA_CAPTURA")):
    """Grava, como a versão anterior gravava, um registro de decisão confirmada com as evidências dadas (sem passar pela
    finalização, que agora recusa a confirmação sem tripla completa) e devolve o `run_id`."""
    from freoa_verifica.registro import politica_atual
    from freoa_verifica.verify import persistir_resultado
    resultado = {
        "identity": {"status": identity[0], "reason_code": identity[1], "evidence": evidencias},
        "text": {"status": "not_assessed", "reason_code": "SEM_TRECHO", "evidence": []},
        "temporal": {"status": "not_assessed", "reason_code": "NAO_APLICAVEL_A_DECISAO", "evidence": []},
        "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED", "evidence": []},
    }
    token = politica_atual.set(politica)
    try:
        return persistir_resultado(svc.conn, "Tema Repetitivo 14 do STJ", None, None, "literal", resultado)
    finally:
        politica_atual.reset(token)


def _evidencia(svc, cid, url):
    sha = svc.conn.execute("SELECT sha256 FROM capture WHERE id=?", (cid,)).fetchone()[0]
    return {"capture_id": cid, "sha256": sha, "url": url}


def _captura_com_redirecionamento(svc, nome):
    corpo = nome.encode()
    url, final = f"https://exemplo.invalid/{nome}", f"https://exemplo.invalid/{nome}/final"
    return repo.save_capture(svc.conn, Response(url, final, 200, {"content-type": "text/plain"}, corpo,
                                                hashlib.sha256(corpo).hexdigest(), "2026-12-12T00:00:00+00:00", [],
                                                "text/plain"), "stj", home=svc.home), final


def _captura_marcada_com(svc, nome, **campos):
    """Captura nova marcada (recibo vetado), copiada de uma existente com os campos trocados (a linha antiga é imutável)."""
    modelo = dict(svc.conn.execute("SELECT * FROM capture LIMIT 1").fetchone())
    modelo.update(id=nome, fetched_at=f"2026-12-12T00:00:00+00:00#{nome}", **campos)
    svc.conn.execute(f"INSERT INTO capture({','.join(modelo)}) VALUES ({','.join('?' * len(modelo))})", tuple(modelo.values()))
    svc.conn.execute("INSERT INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (nome,))
    return nome


def _estado_publico(svc, run):
    r = svc.obter_registro(run)
    assert r["integridade"]["confere"] is True  # o gravado segue conferindo; muda só a leitura
    return r


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_redirecionamento_permitido_com_marca_independente_segue_verified(tmp_path, monkeypatch, politica):
    """A evidência pode ter a URL FINAL: captura com redirecionamento que não é vetada nem de decisão vetada não invalida."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")  # há marca (outra captura) no acervo
        indep, final = _captura_com_redirecionamento(svc, "independente")
        r = _estado_publico(svc, _gravar_registro(svc, politica, [_evidencia(svc, indep, final)]))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": "DECISAO_CONFIRMADA_NA_CAPTURA"}
        assert "invalidado_por" not in r and "conferencia_veto" not in r


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("usa", ["final_url", "url"])
def test_redirecionamento_de_captura_vetada_continua_invalidado(tmp_path, monkeypatch, politica, usa):
    monkeypatch.setenv("FV_REGISTRO", politica)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")
        url, final = "https://exemplo.invalid/api/x", "https://exemplo.invalid/api/x/final"
        vetada = _captura_marcada_com(svc, "CAP-REDIR", url=url, final_url=final)
        r = _estado_publico(svc, _gravar_registro(svc, politica, [_evidencia(svc, vetada, final if usa == "final_url" else url)]))
        assert r["invalidado_por"] == "0106" and "conferencia_veto" not in r
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": "OBTENCAO_EM_CAMINHO_VETADO"}


def _capturas_ruins(svc, campo, valor):
    if valor != "CAST-FF":
        _captura_marcada_com(svc, "CAP-RUIM", **{campo: valor})
    else:  # TEXT com UTF-8 inválido (o driver estouraria ao ler a linha)
        modelo = dict(svc.conn.execute("SELECT * FROM capture LIMIT 1").fetchone())
        modelo.update(id="CAP-RUIM", fetched_at="2026-12-12T00:00:00+00:00#ruim")
        cols = list(modelo)
        marcas = ["CAST(x'ff' AS TEXT)" if c == "url" else "?" for c in cols]
        svc.conn.execute(f"INSERT INTO capture({','.join(cols)}) VALUES ({','.join(marcas)})",
                         tuple(v for c, v in modelo.items() if c != "url"))
        svc.conn.execute("INSERT INTO capture_marca(capture_id, marca) VALUES ('CAP-RUIM', 'api')")


@pytest.mark.parametrize("campo,valor", [("url", b"\xff\xfe"), ("sha256", b"\x00\x01"), ("url", "CAST-FF"), ("final_url", b"\x80")])
def test_captura_com_campo_em_blob_ou_utf8_invalido_nao_estoura_e_nao_vira_verified(tmp_path, monkeypatch, campo, valor):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")
        permitida = svc.conn.execute("SELECT id FROM capture WHERE id NOT IN (SELECT capture_id FROM capture_marca) LIMIT 1").fetchone()[0]
        run = _gravar_registro(svc, "sem_conteudo", [_evidencia(svc, permitida, "https://exemplo.invalid/x")])
        _capturas_ruins(svc, campo, valor)
        r = _estado_publico(svc, run)
        assert r["conferencia_veto"] == "indisponivel" and r["invalidado_por"] == "0106"  # controlado, nunca verified
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": "CONFERENCIA_DO_VETO_INDISPONIVEL"}


def test_id_de_captura_com_utf8_invalido_torna_a_conferencia_indisponivel_sem_estourar(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")
        permitida = svc.conn.execute("SELECT id FROM capture WHERE id NOT IN (SELECT capture_id FROM capture_marca) LIMIT 1").fetchone()[0]
        run = _gravar_registro(svc, "sem_conteudo", [_evidencia(svc, permitida, "https://exemplo.invalid/x")])
        modelo = dict(svc.conn.execute("SELECT * FROM capture LIMIT 1").fetchone())
        modelo.update(fetched_at="2026-12-12T00:00:00+00:00#idruim")
        cols = list(modelo)
        marcas = ["CAST(x'ff' AS TEXT)" if c == "id" else "?" for c in cols]
        svc.conn.execute(f"INSERT INTO capture({','.join(cols)}) VALUES ({','.join(marcas)})",
                         tuple(v for c, v in modelo.items() if c != "id"))
        svc.conn.execute("INSERT INTO capture_marca(capture_id, marca) VALUES (CAST(x'ff' AS TEXT), 'api')")
        r = _estado_publico(svc, run)  # não levanta sqlite3.OperationalError
        assert r["conferencia_veto"] == "indisponivel"
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": "CONFERENCIA_DO_VETO_INDISPONIVEL"}


@pytest.mark.parametrize("mista", [False, True])
@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_registro_anterior_com_evidencia_de_url_vazia_nao_escapa_do_veto(tmp_path, monkeypatch, politica, mista):
    """Captura com `url=''` e `final_url` em /api/: a gravação antiga descartava a tripla (sem compromisso) e a leitura via
    'sem veto'. Em `completo` o `capture_id` vem de `result_json`; em `sem_conteudo` a confirmação sem compromisso, com
    marca no acervo, deixa a conferência indisponível. Nunca `verified`."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        if mista:
            _misto(svc, "inteiro_teor")
        if mista:
            # recibo NÃO marcado, vinculado à PRÓPRIA decisão testada (a que `_misto` deixa com outro vínculo vetado):
            # só `_decisao_vetada` pode vetá-lo em `completo`
            d = svc.conn.execute("SELECT id FROM decision WHERE official_id='tema:14'").fetchone()[0]
            vazia = _captura_marcada_com(svc, "CAP-VAZIA", url="", final_url="https://exemplo.invalid/ok")
            svc.conn.execute("DELETE FROM capture_marca WHERE capture_id='CAP-VAZIA'")
            modelo = svc.conn.execute("SELECT extract_id, nivel_prova FROM decision_document WHERE decision_id=? LIMIT 1", (d,)).fetchone()
            svc.conn.execute(
                "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
                "VALUES ('DOC-VAZIA', ?, 'CAP-VAZIA', ?, 'ementa', 'x', ?, ?, '2026-12-05 00:00:00')",
                (d, modelo["extract_id"], "b" * 64, modelo["nivel_prova"]))
        else:
            vazia = _captura_marcada_com(svc, "CAP-VAZIA", url="", final_url=API)
        run = _gravar_registro(svc, politica, [{"capture_id": vazia, "sha256": "a" * 64, "url": ""}])
        gravado = svc.conn.execute("SELECT evidencias_compromissos FROM run WHERE id=?", (run,)).fetchone()[0]
        assert json.loads(gravado) == []  # a gravação antiga não deixa compromisso
        r = _estado_publico(svc, run)
        assert r["invalidado_por"] == "0106"
        assert r["estado"]["identity"]["status"] == "unknown"
        if politica == "sem_conteudo":
            assert r["conferencia_veto"] == "indisponivel"
            assert r["estado"]["identity"]["reason_code"] == "CONFERENCIA_DO_VETO_INDISPONIVEL"
        else:
            assert "conferencia_veto" not in r and r["estado"]["identity"]["reason_code"] == "OBTENCAO_EM_CAMINHO_VETADO"


@pytest.mark.parametrize("campo", ["url", "sha256"])
def test_gravacao_nao_confirma_decisao_sem_tripla_completa(tmp_path, monkeypatch, campo):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    from freoa_verifica.registro import politica_atual
    token = politica_atual.set("completo")  # a chamada direta a `_finalizar` não passa pela fachada que fixa a política
    try:
        _gravacao_sem_tripla(tmp_path, monkeypatch, campo)
    finally:
        politica_atual.reset(token)


def _gravacao_sem_tripla(tmp_path, monkeypatch, campo):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        permitida = svc.conn.execute("SELECT id FROM capture LIMIT 1").fetchone()[0]
        ev = _evidencia(svc, permitida, "https://exemplo.invalid/x")
        ev[campo] = ""
        out = {"identity": {"status": "verified", "reason_code": "DECISAO_CONFIRMADA_NA_CAPTURA", "evidence": [ev]},
               "text": {"status": "not_assessed", "reason_code": "SEM_TRECHO", "evidence": []},
               "temporal": {"status": "not_assessed", "reason_code": "NAO_APLICAVEL_A_DECISAO", "evidence": []},
               "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED", "evidence": []}}
        final = svc._finalizar(out, None, "Tema Repetitivo 14 do STJ", None, None, "literal")
        assert final["identity"] == {"status": "unknown", "reason_code": "SEM_EVIDENCIA_CAPTURADA",
                                     "evidence": [ev]}
        gravado = svc.obter_registro(final["run_id"])
        assert gravado["politica"] == "completo"  # de fato `completo`, não o padrão `sem_conteudo`
        assert gravado["estado"]["identity"]["status"] == "unknown"


def _resposta(url, final, corpo=b"corpo", quando="2026-12-12T00:00:00+00:00"):
    return Response(url, final, 200, {"content-type": "text/plain"}, corpo, hashlib.sha256(corpo).hexdigest(), quando, [],
                    "text/plain")


def test_save_capture_recusa_reutilizar_captura_com_final_url_divergente(tmp_path, monkeypatch):
    """Mesmos bytes, mesma URL e mesmo instante, `final_url` diferentes: a chave de deduplicação não os distingue, então
    a segunda obtenção é recusada (não absorvida pelo recibo da primeira); a mesma `final_url` continua reaproveitando."""
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        url = "https://exemplo.invalid/mesma"
        a = repo.save_capture(svc.conn, _resposta(url, "https://exemplo.invalid/a"), "stj", home=svc.home)
        assert repo.save_capture(svc.conn, _resposta(url, "https://exemplo.invalid/a"), "stj", home=svc.home) == a
        with pytest.raises(repo.IdentityConflict):
            repo.save_capture(svc.conn, _resposta(url, "https://exemplo.invalid/b"), "stj", home=svc.home)
        linhas = svc.conn.execute("SELECT id, final_url FROM capture WHERE url=?", (url,)).fetchall()
        assert [(r["id"], r["final_url"]) for r in linhas] == [(a, "https://exemplo.invalid/a")]


def test_url_da_evidencia_vem_do_recibo_persistido(tmp_path, monkeypatch):
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        url = "https://exemplo.invalid/recibo"
        a = repo.save_capture(svc.conn, _resposta(url, "https://exemplo.invalid/a"), "stj", home=svc.home)
        corrente = _resposta(url, "https://exemplo.invalid/outra")
        assert svc._url_do_recibo(a, corrente) == "https://exemplo.invalid/a"
        assert svc._url_do_recibo("CAP-INEXISTENTE", corrente) == "https://exemplo.invalid/outra"


def test_completo_com_decision_id_de_utf8_invalido_no_historico_fica_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")  # há marca no acervo
        permitida, final = _captura_com_redirecionamento(svc, "sem-decisao")  # sem vínculo: só a linha ilegível
        run = _gravar_registro(svc, "completo", [_evidencia(svc, permitida, final)])
        svc.conn.execute("INSERT INTO decision_document_historico(decision_id, capture_id) VALUES (CAST(x'ff' AS TEXT), ?)",
                         (permitida,))
        r = _estado_publico(svc, run)  # não levanta sqlite3.OperationalError
        assert r["conferencia_veto"] == "indisponivel"
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": "CONFERENCIA_DO_VETO_INDISPONIVEL"}


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_reason_code_em_lista_no_registro_legado_nao_estoura(tmp_path, monkeypatch, politica):
    monkeypatch.setenv("FV_REGISTRO", politica)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")
        permitida = svc.conn.execute("SELECT id FROM capture WHERE id NOT IN (SELECT capture_id FROM capture_marca) LIMIT 1").fetchone()[0]
        run = _gravar_registro(svc, politica, [{"capture_id": permitida, "sha256": "", "url": ""}],
                               identity=("verified", ["DECISAO_CONFIRMADA_NA_CAPTURA"]))
        r = _estado_publico(svc, run)  # não levanta TypeError (lista não é hasheável)
        assert r["estado"]["identity"]["status"] == "unknown"


def test_capture_id_com_substituto_isolado_no_registro_legado_fica_indisponivel(tmp_path, monkeypatch):
    """O registro legado autenticado pode trazer `capture_id` com substituto isolado (o JSON o escapa); a conferência
    recebe os campos já lidos e não pode estourar com UnicodeEncodeError ao ligar o id como parâmetro."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")
        res = {"identity": {"status": "verified", "reason_code": "DECISAO_CONFIRMADA_NA_CAPTURA",
                            "evidence": [{"capture_id": "CAP-\ud800", "sha256": "", "url": ""}]}}
        campos = {"result": res, "evidencias_claro": [], "compromissos": [], "request": {}, "fundamento_claro": None}
        assert svc._registro_com_vinculo_vetado(campos, "completo", lambda conn, campo, valor: "mac") is None
        assert svc._recibo_vetado("CAP-\ud800") is True  # nunca confirma
