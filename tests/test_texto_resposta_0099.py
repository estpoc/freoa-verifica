"""0099: padrão do Planalto somente em HTML não declarado e inválido em UTF-8."""

import codecs
from pathlib import Path

import pytest

from freoa_verifica.texto_resposta import interpretar
from freoa_verifica.transport import RespostaInvalida

LSA = Path(__file__).parent / "fixtures" / "planalto_lei_6404_1976.html"
ORIGEM = "padrao_da_fonte_whatwg"


def test_lsa_real_com_fonte_e_sem_fonte():
    corpo = LSA.read_bytes()
    d = interpretar(corpo, "text/html", fonte="planalto")
    assert (d.codificacao, d.origem) == ("cp1252", ORIGEM)
    assert "ações" in d.texto
    with pytest.raises(RespostaInvalida):
        interpretar(corpo, "text/html")


@pytest.mark.parametrize("fonte", [None, "cvm_normas", "inexistente"])
def test_fonte_sem_entrada_recusa(fonte):
    with pytest.raises(RespostaInvalida):
        interpretar(LSA.read_bytes(), "text/html", fonte=fonte)


@pytest.mark.parametrize("content_type", [None, "text/plain", "application/xhtml+xml", "application/xml"])
def test_sem_content_type_html_nao_aplica_padrao(content_type):
    with pytest.raises(RespostaInvalida):
        interpretar(b"<html>A\xe7\xe3o</html>", content_type, fonte="planalto")


def test_utf8_valido_continua_utf8():
    d = interpretar("<html>Ação</html>".encode(), "text/html", fonte="planalto")
    assert (d.codificacao, d.origem, d.texto) == ("utf-8", "padrao", "<html>Ação</html>")


@pytest.mark.parametrize("corpo,ctype,codec,origem", [
    (b"<html>A\xe7\xe3o</html>", "text/html; charset=iso-8859-1", "cp1252", "header"),
    (b"<meta charset=iso-8859-1>A\xe7\xe3o", "text/html", "cp1252", "meta"),
    (codecs.BOM_UTF8 + "Ação".encode(), "text/html; charset=windows-1252", "utf-8-sig", "bom"),
    (b'<?xml version="1.0" encoding="iso-8859-1"?><html>A\xe7\xe3o</html>',
     "text/html", "cp1252", "declaracao_xml"),
])
def test_declaracao_prevalece(corpo, ctype, codec, origem):
    d = interpretar(corpo, ctype, fonte="planalto")
    assert (d.codificacao, d.origem) == (codec, origem)
    assert "Ação" in d.texto


def test_declaracao_utf8_invalida_nao_cai_no_padrao():
    with pytest.raises(RespostaInvalida):
        interpretar(b"<html>A\xe7\xe3o</html>", "text/html; charset=utf-8", fonte="planalto")


@pytest.mark.parametrize("declaracao", [b"<meta charset=utf-8>",
    b'<?xml version="1.0" encoding="utf-8"?>', b'<?xml version="1.0" encoding="x-inexistente"?>'])
def test_declaracao_nos_bytes_impede_padrao(declaracao):
    with pytest.raises(RespostaInvalida):
        interpretar(declaracao + b"<html>A\xe7\xe3o</html>", "text/html", fonte="planalto")


def test_mime_binario_nao_aplica_padrao():
    d = interpretar(b"%PDF-1.4 \xe7\xe3", "application/pdf", fonte="planalto")
    assert (d.codificacao, d.origem) == (None, "binario")


def test_alias_da_tabela_preserva_legado_e_c1_whatwg():
    from freoa_verifica.texto_resposta import CODIFICACAO_LEGADA_POR_FONTE, CODIFICACAO_PADRAO_POR_FONTE
    assert CODIFICACAO_LEGADA_POR_FONTE is CODIFICACAO_PADRAO_POR_FONTE
    d = interpretar(b"<html>\x81\x80</html>", "text/html", fonte="planalto")
    assert "\x81€" in d.texto and d.origem == ORIGEM


def test_http_planalto_lsa_sem_declaracao(monkeypatch, tmp_path):
    from freoa_verifica.connectors.planalto import PlanaltoConnector
    from freoa_verifica.service import Verifica
    from freoa_verifica.verify import WorkKey
    from tests.test_fix17_controladores import servidor_que_le_o_corpo
    from tests.test_transport import _fast_guards, _wire_local

    monkeypatch.delenv("FV_OFFLINE", raising=False)
    corpo = LSA.read_bytes()
    bruto = (b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: text/html\r\n"
             b"Content-Length: %d\r\n\r\n" % len(corpo)) + corpo
    server, pedidos = servidor_que_le_o_corpo(bruto)
    _fast_guards(monkeypatch)
    _wire_local(monkeypatch, server.server_address[1])
    try:
        con = PlanaltoConnector()
        resp = con.fetch(con.resolve({"tipo": "lei", "numero": 6404, "ano": 1976}))
        assert pedidos and resp.body == corpo
        with Verifica(tmp_path / "h") as svc:
            rw = svc.indexar_obra(source_id="planalto", work_key=WorkKey("federal", "lei", "6404", 1976),
                                 document=con.parse(resp), body=resp.body, url=resp.final_url,
                                 fetched_at=resp.fetched_at, content_type=resp.content_type)
            assert rw.proveniencia == {"interpretacao": ORIGEM}
            cap = svc.conn.execute("SELECT codificacao, origem_da_codificacao FROM capture WHERE id=?",
                                   (rw.capture_id,)).fetchone()
            assert tuple(cap) == ("cp1252", ORIGEM)
            assert svc.reprocessar_capturas()["falhas"] == []
    finally:
        server.shutdown()


@pytest.mark.parametrize("status", [200, 302, 503])
def test_padrao_da_fonte_nao_esconde_desafio(status):
    from freoa_verifica.connectors.challenge import detect_challenge
    assert detect_challenge(status=status, body="<html>verificação de segurança</html>".encode("cp1252"),
                            content_type="text/html", fonte="planalto") is not None


def test_amostra_utf8_cortada_no_fim_nao_aplica_padrao():
    d = interpretar(b"<html>\xc3", "text/html", parcial=True, fonte="planalto")
    assert (d.codificacao, d.origem) == ("utf-8", "padrao")
