"""3.5az: modelos sintéticos legados; bytes gerados aqui, nunca capturas reais.

Retirar a guarda de versão deve permitir a identidade antiga e derrubar os
negativos. Reprocessamento usa parsers/conectores reais, sem rede.
"""
import io
import json
import zipfile
from xml.sax.saxutils import escape

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import SourceUnavailable, Verifica
from freoa_verifica.store import repo
from freoa_verifica.verify import MemoryResolver


@pytest.fixture(autouse=True)
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_HOME", str(tmp_path))
    monkeypatch.setenv("FV_OFFLINE", "1")


def _captura(perfil, errado=False):
    """Gerador sintético de epígrafe própria e remissão nua posterior."""
    titulo = ("LEI Nº 912, DE 7 DE MAIO DE 1999" if perfil == "planalto"
              else "RESOLUÇÃO CVM Nº 912, DE 7 DE MAIO DE 1999")
    linhas = ([titulo.replace("912", "913"), titulo] if errado else [titulo])
    linhas += ["Art. 1º A regra permanece."]
    if perfil == "planalto":
        corpo = ("<html><body>" + "".join(f"<p>{escape(t)}</p>" for t in linhas)
                 + "</body></html>").encode()
        doc = parse_planalto(corpo)
        return corpo, doc, "text/html; charset=utf-8"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", (
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:body>' + ''.join(f"<w:p><w:r><w:t>{escape(t)}</w:t></w:r></w:p>" for t in linhas)
            + '</w:body></w:document>'))
    corpo = out.getvalue()
    return corpo, parse_cvm_docx(corpo), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _persistir(svc, perfil, versao, *, errado=False, ausente=False):
    corpo, _, mime = _captura(perfil, errado)
    _, doc, _ = _captura(perfil)
    key = WorkKey("federal" if perfil == "planalto" else "cvm",
                  "lei" if perfil == "planalto" else "resolucao", "912", 1999)
    rw = svc.indexar_obra(
        source_id="planalto" if perfil == "planalto" else "cvm_normas",
        work_key=key, document=doc, body=corpo, content_type=mime,
        url=("https://www.planalto.gov.br/ccivil_03/leis/l912.htm" if perfil == "planalto"
             else "https://conteudo.cvm.gov.br/legislacao/resolucoes/anexos/900/resol912.docx"),
        fetched_at="2026-12-12T00:00:00+00:00")
    # Emula derivado escrito pelo parser antigo, inclusive título da remissão.
    raw = json.loads(repo.get_parsed_document(svc.conn, rw.capture_id)["model_json"])
    if ausente:
        raw.pop("parser_version")
    else:
        raw["parser_version"] = versao
    with svc.conn:
        svc.conn.execute("UPDATE parsed_document SET model_json=? WHERE capture_id=?",
                         (json.dumps(raw), rw.capture_id))
    svc._resolver = MemoryResolver()
    return key, rw


def _citacao(perfil):
    return "Lei 912/1999, art. 1" if perfil == "planalto" else "Resolução CVM 912/1999, art. 1"


@pytest.mark.parametrize("perfil,versao", [
    ("planalto", "1.2.9"), ("planalto", "1.1.99"),
    ("cvm_docx", "1.2.13-cvm-editorial4"), ("cvm_docx", "1.2.9-cvm-editorial6"),
] + [(p, v) for p in ("planalto", "cvm_docx")
     for v in ("", None, 123, [], {}, "ilegivel", "9.0.0-outro", "1.2.13-cvm-editorial6-extra")])
def test_modelo_antigo_ou_incomparavel_nao_verifica(tmp_path, perfil, versao):
    with Verifica(tmp_path) as svc:
        _persistir(svc, perfil, versao)
    with Verifica(tmp_path) as svc:
        result = svc.verificar_citacao(_citacao(perfil), trecho="A regra permanece.")
        assert result["identity"]["status"] == "unavailable", result
        assert result["identity"]["reason_code"] == f"{perfil}_modelo_requer_reprocessamento"


@pytest.mark.parametrize("perfil", ["planalto", "cvm_docx"])
def test_versao_ausente_exige_reprocessamento(tmp_path, perfil):
    with Verifica(tmp_path) as svc:
        key, _ = _persistir(svc, perfil, None, ausente=True)
        with pytest.raises(SourceUnavailable, match=f"{perfil}_modelo_requer_reprocessamento"):
            svc._rebuild_from_db(key)


@pytest.mark.parametrize("perfil,versao", [
    ("planalto", "1.2.10"), ("planalto", "1.2.13"), ("planalto", "1.10.0"),
    ("cvm_docx", "1.2.12-cvm-editorial5"), ("cvm_docx", "1.2.13-cvm-editorial6"),
    ("cvm_docx", "1.10.0-cvm-editorial10"),
])
def test_modelo_compativel_continua_verificando(tmp_path, perfil, versao):
    with Verifica(tmp_path) as svc:
        _persistir(svc, perfil, versao)
        result = svc.verificar_citacao(_citacao(perfil), trecho="A regra permanece.")
        assert result["identity"]["status"] == "verified", result


@pytest.mark.parametrize("perfil", ["planalto", "cvm_docx"])
@pytest.mark.parametrize("caminho", ["exato", "captura", "sem_ano", "fonte", "resolver"])
def test_todas_as_entradas_recusam_legado(tmp_path, perfil, caminho):
    with Verifica(tmp_path) as svc:
        key, rw = _persistir(svc, perfil, "1.2.0")
        with pytest.raises(SourceUnavailable, match=f"{perfil}_modelo_requer_reprocessamento"):
            if caminho == "resolver":
                svc._resolve(key)
            elif caminho == "fonte":
                svc._resolve(key, fonte="normas_leg" if perfil == "planalto" else None)
            elif caminho == "sem_ano":
                svc._rebuild_from_db(WorkKey(key.authority, key.kind, key.number, 0))
            else:
                svc._rebuild_from_db(key, _exact=True,
                                     _capture_id=rw.capture_id if caminho == "captura" else None)


@pytest.mark.parametrize("perfil", ["planalto", "cvm_docx"])
@pytest.mark.parametrize("errado", [False, True])
def test_reprocessamento_reconfere_bytes_e_substitui_modelo(tmp_path, perfil, errado):
    with Verifica(tmp_path) as svc:
        key, rw = _persistir(svc, perfil, "1.2.0", errado=errado)
        with pytest.raises(SourceUnavailable, match=f"{perfil}_modelo_requer_reprocessamento"):
            svc._rebuild_from_db(key)
        cap_antes = dict(repo.get_capture(svc.conn, rw.capture_id))
        antes = repo.get_parsed_document(svc.conn, rw.capture_id)["model_json"]
        result = svc.reprocessar_capturas()
        assert result["falhas"] == []
        assert dict(repo.get_capture(svc.conn, rw.capture_id)) == cap_antes
        if errado:
            assert result["divergentes"] == [rw.work_id]
            assert svc._rebuild_from_db(key) is None
        else:
            assert result["reprocessados"] == 1
            assert result["divergentes"] == []
            depois = repo.get_parsed_document(svc.conn, rw.capture_id)["model_json"]
            assert antes != depois
            assert json.loads(depois)["parser_version"] == _captura(perfil)[1].parser_version
    with Verifica(tmp_path) as svc:
        result = svc.verificar_citacao(_citacao(perfil), trecho="A regra permanece.")
        assert (result["identity"]["status"] == "verified") is not errado, result


@pytest.mark.parametrize("perfil", ["planalto", "cvm_docx"])
def test_memory_resolver_nao_exige_versao_persistida(tmp_path, perfil):
    with Verifica(tmp_path) as svc:
        key, rw = _persistir(svc, perfil, "1.2.0")
        rw.document.parser_version = "1.2.0"
        svc._resolver.add(rw)
        assert svc._resolve(key) is rw
