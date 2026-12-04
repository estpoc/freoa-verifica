"""Regressões #73: corpos sintéticos em memória e eventos 0098, sem rede."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from freoa_verifica.connectors.planalto import PlanaltoConnector
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from freoa_verifica.store import repo
from freoa_verifica.texto_resposta import interpretar, interpretar_legado_padrao
from freoa_verifica.transport import Response, RespostaInvalida
from freoa_verifica.verify import WorkKey

URL = "https://www.planalto.gov.br/ccivil_03/leis/l9998.htm"
QUANDO = "2026-10-21T00:00:00+00:00"
HTML = '<html><head></head><body><p>LEI Nº 9.998, DE 1 DE JANEIRO DE 2000</p><p>Art. 1º “Ação” de teste.</p></body></html>'
CORPO = HTML.encode("cp1252")
CHAVE = WorkKey("federal", "lei", "9998", 2000)


def resposta(corpo=CORPO, **kw):
    return Response(URL, URL, 200, {"content-type": "text/html"}, corpo,
                    hashlib.sha256(corpo).hexdigest(), QUANDO, [], "text/html",
                    content_type="text/html", **kw)


@pytest.mark.parametrize("meta", [
    '<meta charset="IBM850">',
    '<meta http-equiv="Content-Type" content="text/html; charset=IBM850">',
    '<meta charset="IBM850" content="text/html; charset=IBM850">',
    '<meta content="text/html; charset=IBM850" charset="IBM850">',
    '<meta charset="IBM850" charset="utf-8">',
])
def test_item1_declaracao_desconhecida_recusada(meta):
    corpo = (meta + '<html>Ação</html>').encode("cp850")
    with pytest.raises(RespostaInvalida, match="charset_declarado_desconhecido"):
        interpretar(corpo, "text/html", fonte="planalto")
    assert interpretar_legado_padrao(corpo, "planalto") is None


@pytest.mark.parametrize("meta", [
    '<!-- <meta charset="IBM850"> -->',
    '<div title=\'<meta charset="IBM850">\'></div>',
    '<meta charset="">', '<meta charset="   ">',
    '<meta content="text/html; charset=IBM850">',
    '<meta charset="" charset="IBM850">',
    ' ' * 1024 + '<meta charset="IBM850">',
])
def test_item1_sem_declaracao_efetiva(meta):
    assert interpretar((meta + '<html>Ação</html>').encode("cp1252"), "text/html",
                       fonte="planalto").origem == "padrao_da_fonte_whatwg"


def test_item2a_legado_sem_decisao_nao_ganha_padrao(tmp_path):
    with Verifica(tmp_path) as svc:
        rw = svc.indexar_obra(source_id="planalto", work_key=CHAVE,
                              document=parse_planalto(HTML, base_url=URL), body=CORPO, url=URL,
                              fetched_at=QUANDO, content_type="text/html; charset=windows-1252")
        for (nome,) in svc.conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' "
                                        "AND tbl_name IN ('capture','parsed_document')").fetchall():
            svc.conn.execute(f'DROP TRIGGER "{nome}"')
        svc.conn.execute("UPDATE capture SET headers_json=?, content_type=NULL, codificacao=NULL, "
                         "origem_da_codificacao=NULL WHERE id=?",
                         (json.dumps({"content-type": "text/html"}), rw.capture_id))
        svc.conn.execute("UPDATE parsed_document SET interpretacao_codificacao=NULL, interpretacao_origem=NULL")
        svc.conn.commit()
        antes = tuple(svc.conn.execute("SELECT * FROM parsed_document").fetchone())
        ev = svc.obter_evidencia(rw.capture_id)
        assert "\x93" in ev["texto"] and "“" not in ev["texto"]
        out = svc.reprocessar_capturas()
        assert out["reprocessados"] == 0
        assert "interpretacao_indisponivel" in str(out["falhas"])
        assert tuple(svc.conn.execute("SELECT * FROM parsed_document").fetchone()) == antes


def test_item2b_parse_estrito_e_fetch_inclusive_cache(monkeypatch, tmp_path):
    from freoa_verifica.connectors import planalto
    from freoa_verifica.connectors.guarda import da_chamada

    resp = resposta()
    with pytest.raises(RespostaInvalida):
        PlanaltoConnector().parse(resp)
    monkeypatch.setattr(planalto, "connector_fetch", lambda *a, **kw: resp)
    con = PlanaltoConnector()
    con.home = tmp_path
    cand = con.resolve({"tipo": "lei", "numero": 9998, "ano": 2000})
    with da_chamada():
        for _ in range(2):
            obtida = con.fetch(cand)
            assert obtida.padrao_da_fonte == "planalto"
            assert "Ação" in con.parse(obtida).text
    assert getattr(resp, "padrao_da_fonte", None) is None


@pytest.fixture
def navegador():
    from tests import test_navegador_0098 as m

    ad = m.adapter()
    try:
        m.request(ad)
        m.entregar(ad, body=(Path(m.__file__).parent / "fixtures" / "planalto_lei_6404_1976.html").read_bytes(),
                   headers={"Content-Type": "text/html"})
        yield ad.resultado()
    finally:
        ad.descartar()


def indexar(svc, resp, **kw):
    args = dict(source_id="planalto", work_key=WorkKey("federal", "lei", "6404", 1976),
                document=PlanaltoConnector().parse(resp), body=resp.body, resposta=resp)
    args.update(kw)
    return svc.indexar_obra(**args)


def test_item3_fachada_preserva_recibo_e_idempotencia(tmp_path, navegador):
    with Verifica(tmp_path) as svc:
        rw = indexar(svc, navegador)
        cap = repo.get_capture(svc.conn, rw.capture_id)
        assert cap["procedencia"] == cap["modalidade_acesso"] == "navegador_automatizado"
        assert json.loads(cap["assistida_json"]) == navegador.navegador_automatizado
        assert cap["url"] == navegador.url and cap["headers_json"] == json.dumps(navegador.headers, sort_keys=True)
        assert svc.obter_evidencia(rw.capture_id)["proveniencia"]["recibo"] == navegador.navegador_automatizado
        assert indexar(svc, navegador).capture_id == rw.capture_id
        assert svc.conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0] == 1


@pytest.mark.parametrize("campo,valor", [
    ("body", b"outro"), ("url", URL), ("fetched_at", QUANDO), ("content_type", "text/plain"),
])
def test_item3_argumentos_divergentes_recusados_antes_de_gravar(tmp_path, navegador, campo, valor):
    with Verifica(tmp_path) as svc:
        with pytest.raises(ValueError, match="RECIBO_NAVEGADOR_CONFLITANTE"):
            indexar(svc, navegador, **{campo: valor})
        assert svc.conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0] == 0
        assert svc.conn.execute("SELECT COUNT(*) FROM work").fetchone()[0] == 0


def test_item3_hash_recibo_contra_corpo_na_gravacao(tmp_path, navegador):
    ruim = replace(navegador, navegador_automatizado={**navegador.navegador_automatizado, "sha256": "0" * 64})
    with Verifica(tmp_path) as svc:
        with pytest.raises(ValueError, match="RECIBO_NAVEGADOR_CONFLITANTE"):
            repo.save_capture(svc.conn, ruim, "planalto", home=tmp_path)


def test_item3_hash_recibo_contra_corpo_na_leitura(tmp_path, navegador):
    with Verifica(tmp_path) as svc:
        svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('planalto','federal','planalto','[]')")
        cid = repo.save_capture(svc.conn, navegador, "planalto", home=tmp_path)
        for (nome,) in svc.conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='capture'").fetchall():
            svc.conn.execute(f'DROP TRIGGER "{nome}"')
        recibo = {**navegador.navegador_automatizado, "sha256": "0" * 64}
        svc.conn.execute("UPDATE capture SET assistida_json=? WHERE id=?", (json.dumps(recibo), cid))
        assert svc.obter_evidencia(cid)["status"] == "indisponivel"


def test_item3_reindexacao_direta_idempotente(tmp_path, navegador):
    with Verifica(tmp_path) as svc:
        svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('planalto','federal','planalto','[]')")
        cid = repo.save_capture(svc.conn, navegador, "planalto", home=tmp_path)
        assert repo.save_capture(svc.conn, navegador, "planalto", home=tmp_path) == cid
        outra = replace(navegador, navegador_automatizado={**navegador.navegador_automatizado, "obtencao_id": "outra"})
        with pytest.raises(repo.IdentityConflict):
            repo.save_capture(svc.conn, outra, "planalto", home=tmp_path)


def test_item3_snapshot_confere_hash_do_recibo(tmp_path, navegador):
    from freoa_verifica.snapshot import _conferir_vinculos_assistidos

    with Verifica(tmp_path) as svc:
        svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('planalto','federal','planalto','[]')")
        cid = repo.save_capture(svc.conn, navegador, "planalto", home=tmp_path)
        for (nome,) in svc.conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='capture'").fetchall():
            svc.conn.execute(f'DROP TRIGGER "{nome}"')
        recibo = {**navegador.navegador_automatizado, "sha256": "0" * 64}
        svc.conn.execute("UPDATE capture SET assistida_json=? WHERE id=?", (json.dumps(recibo), cid))
        with pytest.raises(ValueError, match="snapshot_vinculo_assistido_invalido"):
            _conferir_vinculos_assistidos(svc.conn, "main")


@pytest.mark.parametrize("codec", ["utf-8", None])
def test_item2_recibo_0099_divergente_nao_exibe(tmp_path, navegador, codec):
    with Verifica(tmp_path) as svc:
        rw = indexar(svc, navegador)
        for (nome,) in svc.conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='capture'").fetchall():
            svc.conn.execute(f'DROP TRIGGER "{nome}"')
        svc.conn.execute("UPDATE capture SET codificacao=? WHERE id=?", (codec, rw.capture_id))
        ev = svc.obter_evidencia(rw.capture_id)
        assert (ev["status"], ev["motivo"]) == ("indisponivel", "interpretacao_divergente")
        cap = repo.get_capture(svc.conn, rw.capture_id)
        assert ev["metadados"] == {
            "url": cap["url"], "final_url": cap["final_url"], "fetched_at": cap["fetched_at"],
            "sha256": cap["sha256"], "mime": cap["mime"], "status_http": cap["status"],
            "source_id": cap["source_id"], "size": cap["size"],
        }


def test_item1_tag_cortada_no_limite():
    from freoa_verifica.texto_resposta import _declaracao_meta

    # Mesmo scanner: o atributo completo no prefixo vale; o sufixo fora não conta.
    prefixo = b" " * (1024 - len(b'<meta charset="'))
    assert not _declaracao_meta(prefixo + b'<meta charset="IBM850">')
    assert _declaracao_meta(b" " * (1024 - len(b'<meta charset=IBM850')) + b'<meta charset=IBM850>')


def test_item2_marcador_de_outra_fonte_recusado(tmp_path):
    with Verifica(tmp_path) as svc:
        with pytest.raises(ValueError):
            repo.save_capture(svc.conn, resposta(padrao_da_fonte="planalto"), "bcb", home=tmp_path)


def test_item2_sem_resposta_fachada_recusa_padrao(tmp_path):
    from freoa_verifica.connectors.base import Unavailable

    with Verifica(tmp_path) as svc:
        with pytest.raises(Unavailable, match="interpretacao_indisponivel"):
            svc.indexar_obra(source_id="planalto", work_key=CHAVE, document=parse_planalto(HTML),
                              body=CORPO, url=URL, fetched_at=QUANDO, content_type="text/html")
        assert svc.conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0] == 0


def test_item2_admissao_0089_transmite_marcador():
    from freoa_verifica import transport as t
    from freoa_verifica.texto_resposta import texto_do_response
    from tests.test_transport_assistida_0089 import perfil, fluxo

    sessao = t.SessaoPortaAssistida(perfil(fonte_interpretacao="planalto"), navegador="Brave 1")
    try:
        cap = fluxo(sessao, body=CORPO, headers={"Content-Type": "text/html"})
        assert cap.resposta.padrao_da_fonte == "planalto"
        assert cap.modalidade_acesso == "sessao_assistida"
        assert cap.origem_da_codificacao == "padrao_da_fonte_whatwg"
        assert "Ação" in texto_do_response(cap.resposta)
    finally:
        sessao.encerrar()


def test_item2_fetch_marca_depois_da_guarda_no_acerto(tmp_path, monkeypatch, navegador):
    from freoa_verifica import transport as t
    from freoa_verifica.assistida import automatizada as n
    from freoa_verifica.connectors.guarda import da_chamada

    # O cache conserva exemplar sem marcador: fetch deve marcar a cópia devolvida.
    original = replace(navegador, padrao_da_fonte=None)
    chamadas = []
    monkeypatch.setattr(t, "capturar_navegador", lambda *a, **kw: chamadas.append(1) or original)
    n.config_gravar(tmp_path, True)
    con = PlanaltoConnector()
    con.home = tmp_path
    cand = replace(con.resolve({"tipo": "lei", "numero": 6404, "ano": 1976}), url=original.final_url)
    with da_chamada():
        for _ in range(2):
            assert con.fetch(cand).padrao_da_fonte == "planalto"
    assert chamadas == [1]
    assert original.padrao_da_fonte is None


def test_item2_recibo_0099_snapshot_releitura(tmp_path, navegador):
    with Verifica(tmp_path) as svc:
        rw = indexar(svc, navegador)
        for (nome,) in svc.conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='capture'").fetchall():
            svc.conn.execute(f'DROP TRIGGER "{nome}"')
        svc.conn.execute("UPDATE capture SET procedencia='snapshot' WHERE id=?", (rw.capture_id,))
        row = svc.conn.execute("SELECT c.*,p.interpretacao_codificacao,p.interpretacao_origem "
                               "FROM capture c JOIN parsed_document p ON p.capture_id=c.id WHERE c.id=?",
                               (rw.capture_id,)).fetchone()
        resp, decisao = svc._resposta_da_captura(row)
        assert resp.padrao_da_fonte == "planalto"
        assert decisao[1:] == ("cp1252", "padrao_da_fonte_whatwg")
        assert svc.reprocessar_capturas()["falhas"] == []
        assert svc.obter_evidencia(rw.capture_id)["proveniencia"]["recibo"] == navegador.navegador_automatizado


@pytest.mark.parametrize("alterar", [
    {"content_type": "text/html; charset=windows-1252"},
    {"navegador_automatizado": None},
])
def test_item3_outra_decisao_ou_modalidade_conflita(tmp_path, navegador, alterar):
    with Verifica(tmp_path) as svc:
        svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('planalto','federal','planalto','[]')")
        cid = repo.save_capture(svc.conn, navegador, "planalto", home=tmp_path)
        with pytest.raises(repo.IdentityConflict):
            repo.save_capture(svc.conn, replace(navegador, **alterar), "planalto", home=tmp_path)
        assert repo.get_capture(svc.conn, cid)["origem_da_codificacao"] == "padrao_da_fonte_whatwg"


@pytest.mark.parametrize("procedencia", ["navegador_automatizado", "snapshot"])
def test_auditoria_hash_recibo_na_releitura(tmp_path, navegador, procedencia):
    from freoa_verifica.service import _InterpretacaoIndisponivel

    with Verifica(tmp_path) as svc:
        rw = indexar(svc, navegador)
        for (nome,) in svc.conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='capture'").fetchall():
            svc.conn.execute(f'DROP TRIGGER "{nome}"')
        svc.conn.execute("UPDATE capture SET procedencia=? WHERE id=?", (procedencia, rw.capture_id))
        row = svc.conn.execute("SELECT * FROM capture WHERE id=?", (rw.capture_id,)).fetchone()
        assert svc._resposta_da_captura(row)[0].sha256 == navegador.sha256
        assert svc.reprocessar_capturas()["reprocessados"] == 1
        svc._authenticate_capture(rw.capture_id)
        assert svc.verificar_citacao("art. 254-A da Lei 6.404/1976")["identity"]["status"] == "verified"
        antes = tuple(svc.conn.execute("SELECT * FROM parsed_document").fetchone())
        # Apenas o hash do recibo muda; bytes, hash da captura e demais campos permanecem.
        recibo = {**navegador.navegador_automatizado, "sha256": "0" * 64}
        svc.conn.execute("UPDATE capture SET assistida_json=? WHERE id=?", (json.dumps(recibo), rw.capture_id))
        row = svc.conn.execute("SELECT * FROM capture WHERE id=?", (rw.capture_id,)).fetchone()
        with pytest.raises(_InterpretacaoIndisponivel, match="recibo_assistido_invalido"):
            svc._resposta_da_captura(row)
        from freoa_verifica.verify import SourceUnavailable
        with pytest.raises(SourceUnavailable, match="EVIDENCIA_CORROMPIDA"):
            svc._authenticate_capture(rw.capture_id)
        verificacao = svc.verificar_citacao("art. 254-A da Lei 6.404/1976")
        assert verificacao["identity"]["status"] == "unavailable"
        assert verificacao["identity"]["reason_code"] == "EVIDENCIA_CORROMPIDA"
        out = svc.reprocessar_capturas()
        assert out["reprocessados"] == 0
        assert out["falhas"] == [{"capture_id": rw.capture_id, "motivo": "recibo_assistido_invalido"}]
        assert tuple(svc.conn.execute("SELECT * FROM parsed_document").fetchone()) == antes
