"""Carga offline; documentos sintéticos gerados aqui para testar o controlador."""

import importlib
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from freoa_verifica import cli, indice_federal
from freoa_verifica.aliases import WorkKey
from freoa_verifica.identity import IdentityMismatch
from freoa_verifica.orcamento_planalto import Orcamento, Permissao
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from freoa_verifica.verify import SourceUnavailable
from tests.test_issue73_nucleo import navegador  # noqa: F401


@pytest.fixture
def carga(monkeypatch):
    assert importlib.util.find_spec("freoa_verifica.carga"), "controlador de carga ausente"
    modulo = importlib.import_module("freoa_verifica.carga")
    # Isola o portão apenas nos testes unitários legados do controlador.
    monkeypatch.setattr(modulo, "exigir_planalto_0098", lambda _: None)
    return modulo


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_HOME", str(tmp_path))
    monkeypatch.setenv("FV_OFFLINE", "0")
    monkeypatch.delenv("FV_READ_ONLY", raising=False)
    nucleo = tmp_path / "nucleo.json"
    nucleo.write_text(json.dumps([
        {"especie": "lei", "numero": n, "ano": 2020, "conferir": False, "rotulo": str(n)}
        for n in (1, 2)
    ]), encoding="utf-8")
    monkeypatch.setattr(indice_federal, "NUCLEO_TITULAR", nucleo)
    with Verifica(home=tmp_path) as svc:
        yield svc


def semear(svc, n=2, prioridade=0):
    for numero in range(1, n + 1):
        svc.conn.execute(
            "INSERT INTO indice_federal(urn, especie, numero, ano, data, situacao_fonte, prioridade) "
            "VALUES (?, 'lei', ?, 2020, '2020-01-01', 'vigente_segundo_a_fonte', ?)",
            (f"urn:lex:br:federal:lei:2020-01-01;{numero}", str(numero), prioridade),
        )
    svc.conn.commit()


def capturar(svc, work, fonte="planalto"):
    body = (f"<html><h1>LEI Nº {work.number}, DE 1 DE JANEIRO DE {work.year}</h1>"
            "<p>Art. 1º Texto sintético para teste do controlador.</p></html>").encode()
    doc = parse_planalto(body)
    rw = svc.indexar_obra(source_id=fonte, work_key=work, document=doc, body=body,
                         url=f"https://www.planalto.gov.br/ccivil_03/leis/l{work.number}.htm",
                         fetched_at="2026-12-01T00:00:00+00:00", work_date="2020-01-01",
                         content_type="text/html; charset=utf-8")
    svc.conn.commit()
    return rw


def executar(carga, svc, **kwargs):
    return carga.carregar(svc, svc.conn, Orcamento(svc.home / "orcamento.json"),
                          kwargs.pop("fase", "nucleo"), dormir=lambda _: None, **kwargs)


def marcas(svc):
    return svc.conn.execute("SELECT count(*) FROM indice_federal WHERE capture_id IS NOT NULL").fetchone()[0]


def proibido(*args, **kwargs):
    pytest.fail("pré-voo deve impedir orçamento, espera e captura")


@pytest.mark.parametrize("offline", [False, True])
@pytest.mark.parametrize("existente", [False, True])
def test_pre_voo_preserva_orcamento(carga, ambiente, monkeypatch, offline, existente):
    from freoa_verifica.politica_captura import exigir_planalto_0098

    semear(ambiente)
    monkeypatch.setenv("FV_OFFLINE", "1" if offline else "0")
    monkeypatch.setattr(carga, "exigir_planalto_0098", exigir_planalto_0098)
    monkeypatch.setattr(ambiente, "_capture_work", proibido)
    caminho = ambiente.home / "orcamento.json"
    if existente:
        Orcamento(caminho).registrar(200, False)
    antes = caminho.read_bytes() if existente else None
    monkeypatch.setattr(Orcamento, "permitir", proibido)
    monkeypatch.setattr(Orcamento, "registrar", proibido)
    r = carga.carregar(ambiente, ambiente.conn, Orcamento(caminho), "nucleo", dormir=proibido)
    assert (r.interrompido, r.motivo) == (
        ("offline", "offline") if offline else
        ("fonte_indisponivel", "acervo_legado_sem_nova_captura"))
    assert (r.retidos, r.capturados, marcas(ambiente)) == (0, 0, 0)
    assert ambiente.conn.execute("SELECT count(*) FROM carga_retencao").fetchone()[0] == 0
    assert (caminho.read_bytes() if caminho.exists() else None) == antes


@pytest.mark.parametrize("somente_leitura", [False, True])
def test_offline_retomada_local(carga, ambiente, monkeypatch, somente_leitura):
    semear(ambiente)
    capturar(ambiente, WorkKey("federal", "lei", "2", 2020))
    monkeypatch.setenv("FV_OFFLINE", "0" if somente_leitura else "1")
    monkeypatch.setenv("FV_READ_ONLY", "1" if somente_leitura else "0")
    monkeypatch.setattr(Verifica, "_capture_work", proibido)
    monkeypatch.setattr(Orcamento, "permitir", proibido)
    monkeypatch.setattr(Orcamento, "registrar", proibido)
    with Verifica(home=ambiente.home) as svc:
        antes = svc.conn.total_changes
        r = carga.carregar(svc, svc.conn, Orcamento(svc.home / "orcamento.json"),
                           "nucleo", dormir=proibido)
        assert (r.interrompido, r.motivo, r.retidos) == ("offline", "offline", 0)
        assert (r.capturados, r.pendentes, marcas(svc)) == (
            (0, 2, 0) if somente_leitura else (1, 1, 1))
        if somente_leitura:
            assert svc.conn.total_changes == antes
    assert not (ambiente.home / "orcamento.json").exists()


@pytest.mark.parametrize("completa", [False, True])
def test_cli_politica_real(carga, ambiente, monkeypatch, capsys, completa):
    from freoa_verifica.politica_captura import exigir_planalto_0098

    semear(ambiente)
    if completa:
        for n in (1, 2):
            capturar(ambiente, WorkKey("federal", "lei", str(n), 2020))
        executar(carga, ambiente)  # somente retomada local
    monkeypatch.setattr(carga, "exigir_planalto_0098", exigir_planalto_0098)
    monkeypatch.setattr(Verifica, "_capture_work", proibido)
    monkeypatch.setattr(Orcamento, "permitir", proibido)
    monkeypatch.setattr(Orcamento, "registrar", proibido)
    with pytest.raises(SystemExit) as exc:
        cli.main(["--home", str(ambiente.home), "acervo", "carregar", "--fase", "nucleo", "--json"])
    assert exc.value.code == (0 if completa else 2)
    resultado = json.loads(capsys.readouterr().out)
    assert resultado["interrompido"] == (None if completa else "fonte_indisponivel")
    assert not (ambiente.home / "orcamento_planalto.json").exists()


def test_identidade_nao_declarada_no_segundo_item(carga, ambiente, monkeypatch):
    semear(ambiente, 3, 2)
    chamadas = []
    registros = []
    original = Orcamento.registrar

    def registrar(self, status, desafio):
        registros.append((status, desafio))
        return original(self, status, desafio)

    monkeypatch.setattr(Orcamento, "registrar", registrar)

    def captura(work, **kw):
        chamadas.append(work.number)
        if len(chamadas) == 2:
            raise SourceUnavailable("planalto:IDENTIDADE_NAO_DECLARADA")
        return capturar(ambiente, work)

    monkeypatch.setattr(ambiente, "_capture_work", captura)
    r = executar(carga, ambiente, fase="leis")
    assert chamadas == ["3", "2", "1"]
    assert registros == [(200, False), (200, False), (200, False)]
    assert (r.capturados, r.retidos, r.pendentes, r.interrompido) == (2, 1, 0, None)
    assert r.retencoes[0]["motivo"] == "identidade_nao_declarada"
    assert marcas(ambiente) == 2
    assert ambiente.conn.execute("SELECT capture_id FROM indice_federal WHERE numero='2'").fetchone()[0] is None
    assert json.loads((ambiente.home / "orcamento.json").read_text())["janela"] == [0, 0, 0]


def test_fase_completa_nao_consulta_pre_voo(carga, ambiente, monkeypatch):
    semear(ambiente)
    for n in (1, 2):
        capturar(ambiente, WorkKey("federal", "lei", str(n), 2020))
    monkeypatch.setattr(carga, "exigir_planalto_0098", proibido)
    monkeypatch.setattr(ambiente, "_offline", proibido)
    monkeypatch.setattr(Orcamento, "permitir", proibido)
    monkeypatch.setattr(Orcamento, "registrar", proibido)
    r = executar(carga, ambiente)
    assert (r.interrompido, r.capturados, r.retidos, r.pendentes) == (None, 2, 0, 0)
    assert not (ambiente.home / "orcamento.json").exists()


def test_cai_no_terceiro_e_retoma_sem_duplicar(carga, ambiente, monkeypatch):
    svc = ambiente
    semear(svc, 4, 2)
    chamadas = []

    def captura(work, **kwargs):
        assert kwargs == {"requested_work_date": "2020-01-01", "fonte": "planalto", "rota_0098": True}
        chamadas.append(work.number)
        if len(chamadas) == 3:
            raise SourceUnavailable("planalto:NAVEGADOR_INDISPONIVEL")
        return capturar(svc, work)

    monkeypatch.setattr(svc, "_capture_work", captura)
    r = executar(carga, svc, fase="leis")
    assert (r.capturados, r.pendentes, r.interrompido) == (2, 2, "navegador_indisponivel")
    r = executar(carga, svc, fase="leis")
    assert (r.capturados, r.pendentes, r.retidos) == (2, 0, 0)
    assert chamadas == ["4", "3", "2", "2", "1"]
    assert marcas(svc) == svc.conn.execute("SELECT count(*) FROM capture").fetchone()[0] == 4


def test_retomada_apos_commit_sem_requisicao(carga, ambiente, monkeypatch):
    svc = ambiente
    semear(svc)
    capturar(svc, WorkKey("federal", "lei", "2", 2020))
    monkeypatch.setattr(svc, "_capture_work", lambda work, **kw: capturar(svc, work))
    r = executar(carga, svc)
    assert (r.capturados, r.pendentes, marcas(svc)) == (2, 0, 2)
    assert svc.conn.execute("SELECT count(*) FROM capture").fetchone()[0] == 2
    assert json.loads((svc.home / "orcamento.json").read_text())["contadores"]["periodo_dia"] + json.loads(
        (svc.home / "orcamento.json").read_text())["contadores"]["periodo_noite"] == 1


def test_orcamento_negado_nao_captura(carga, ambiente):
    semear(ambiente)
    o = SimpleNamespace(permitir=lambda _: Permissao(False, 1, "teto_periodo"))
    r = carga.carregar(ambiente, ambiente.conn, o, "nucleo")
    assert (r.interrompido, r.motivo, r.capturados, marcas(ambiente)) == ("orcamento", "teto_periodo", 0, 0)


@pytest.mark.parametrize("motivo", ["http_403", "http_429", "DESAFIO_NAVEGADOR",
                                   "desafio_captcha", "desafio_cloudflare", "desafio_tspd"])
def test_disjuntor_persiste(carga, ambiente, monkeypatch, motivo):
    semear(ambiente)

    def falhar(*a, **kw):
        raise SourceUnavailable("planalto:" + motivo)

    monkeypatch.setattr(ambiente, "_capture_work", falhar)
    r = executar(carga, ambiente)
    assert (r.interrompido, r.retidos, marcas(ambiente)) == ("disjuntor", 0, 0)
    assert Orcamento(ambiente.home / "orcamento.json").permitir("carga").motivo == "disjuntor"


@pytest.mark.parametrize("motivo", ["NOVO_MOTIVO", "HTTP_503", "HTTP_404;HTTP_403"])
def test_indisponibilidade_desconhecida_nao_retida(carga, ambiente, monkeypatch, motivo):
    semear(ambiente)

    def falhar(*a, **kw):
        raise SourceUnavailable("planalto:" + motivo)

    monkeypatch.setattr(ambiente, "_capture_work", falhar)
    r = executar(carga, ambiente)
    assert (r.interrompido, r.retidos, r.pendentes, marcas(ambiente)) == ("fonte_indisponivel", 0, 2, 0)


@pytest.mark.parametrize("falha,esperado", [
    ("identidade", "identidade_do_item_divergente"), ("outra_obra", "identidade_do_item_divergente"),
    ("sem_id", "identidade_do_item_divergente"), ("outra_fonte", "fonte_nao_planalto"),
    ("ambigua", "resultado_ambiguo"), ("sem_rota", "sem_rota"),
    ("http_404", "ausente_na_fonte"), ("http_410", "ausente_na_fonte"),
])
def test_retencoes_seguem_fila(carga, ambiente, monkeypatch, falha, esperado):
    svc = ambiente
    semear(svc)

    def captura(work, **kw):
        if work.number == "1":
            return capturar(svc, work)
        if falha == "identidade":
            raise IdentityMismatch("IDENTIDADE_DIVERGENTE")
        if falha.startswith("http_"):
            raise SourceUnavailable("planalto:" + falha)
        if falha == "sem_rota":
            return None
        if falha == "ambigua":
            return []
        if falha == "sem_id":
            return SimpleNamespace(capture_id="inexistente", source_id="planalto")
        return capturar(svc, WorkKey("federal", "lei", "99", 2020) if falha == "outra_obra" else work,
                        "senado" if falha == "outra_fonte" else "planalto")

    monkeypatch.setattr(svc, "_capture_work", captura)
    r = executar(carga, svc)
    assert (r.capturados, r.retidos, r.pendentes, marcas(svc)) == (1, 1, 0, 1)
    assert r.retencoes[0]["motivo"] == esperado
    assert svc.conn.execute("SELECT tentativas FROM carga_retencao").fetchone()[0] == 1
    if falha in {"http_404", "http_410"}:
        estado = json.loads((svc.home / "orcamento.json").read_text())
        assert estado["janela"] == [0, 0]


def test_retencao_so_retentada_apos_sete_dias(carga, ambiente, monkeypatch):
    semear(ambiente, 1)
    monkeypatch.setattr(ambiente, "_capture_work", lambda *a, **kw: None)
    executar(carga, ambiente)
    executar(carga, ambiente)
    assert ambiente.conn.execute("SELECT tentativas FROM carga_retencao").fetchone()[0] == 1
    antiga = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    ambiente.conn.execute("UPDATE carga_retencao SET data=?", (antiga,))
    ambiente.conn.commit()
    executar(carga, ambiente)
    assert ambiente.conn.execute("SELECT tentativas FROM carga_retencao").fetchone()[0] == 2


def test_cobertura_denominador_arquivo_e_universo_ausente(carga, ambiente, monkeypatch):
    semear(ambiente)
    monkeypatch.setattr(ambiente, "_capture_work", lambda work, **kw: capturar(ambiente, work))
    executar(carga, ambiente)
    c = carga.cobertura(ambiente.conn)
    assert c["nucleo"] == {"capturados": 2, "total": 2, "fracao": 1.0}
    assert c["carga2"] == {"status": "indisponivel", "motivo": "universo_nao_enumerado"}
    assert executar(carga, ambiente, fase="leis", ate=0.5).interrompido == "universo_nao_enumerado"


def test_ate_e_limite(carga, ambiente, monkeypatch):
    semear(ambiente, 4, 2)
    monkeypatch.setattr(ambiente, "_capture_work", lambda work, **kw: capturar(ambiente, work))
    r = executar(carga, ambiente, fase="leis", limite=1)
    assert (r.capturados, r.pendentes, r.interrompido) == (1, 3, "limite")
    assert carga.cobertura(ambiente.conn)["carga2"]["fracao"] == 0.25
    r = executar(carga, ambiente, fase="leis", ate=0.5)
    assert (r.capturados, r.pendentes, r.interrompido) == (1, 2, "ate")


@pytest.mark.parametrize("alteracao", ["candidata", "quarentena", "blob_ausente", "modelo_divergente"])
def test_retomada_recusa_captura_invalida(carga, ambiente, monkeypatch, alteracao):
    semear(ambiente, 1)
    rw = capturar(ambiente, WorkKey("federal", "lei", "1", 2020))
    if alteracao == "candidata":
        ambiente.conn.execute("UPDATE parsed_document SET candidato_ao_vivo=1")
    elif alteracao == "quarentena":
        ambiente.conn.execute("UPDATE parsed_document SET quarantined=1")
    elif alteracao == "modelo_divergente":
        ambiente.conn.execute("UPDATE parsed_document SET model_json='{}'")
    else:
        from freoa_verifica.store import blobs
        blobs.blob_path(rw.sha256, home=ambiente.home).unlink()
    ambiente.conn.commit()
    monkeypatch.setattr(ambiente, "_capture_work", lambda *a, **kw: None)
    executar(carga, ambiente)
    assert marcas(ambiente) == 0


def test_servico_real_nao_disfarca_politica_como_ausencia(carga, ambiente, monkeypatch):
    from freoa_verifica.politica_captura import exigir_planalto_0098

    monkeypatch.setattr(carga, "exigir_planalto_0098", exigir_planalto_0098)
    semear(ambiente)
    monkeypatch.delenv("FV_OFFLINE")
    r = executar(carga, ambiente)
    assert (r.interrompido, r.motivo, r.retidos, marcas(ambiente)) == (
        "fonte_indisponivel", "acervo_legado_sem_nova_captura", 0, 0)


@pytest.mark.parametrize("args", [["--fase", "demais"], ["--fase", "nucleo", "--ate", "0.5"]])
def test_cli_formato_recusado(ambiente, args):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--home", str(ambiente.home), "acervo", "carregar", *args, "--json"])
    assert exc.value.code == 2


def test_cli_cobertura(carga, ambiente, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--home", str(ambiente.home), "acervo", "cobertura", "--json"])
    assert exc.value.code == 0
    assert json.loads(capsys.readouterr().out)["nucleo"]["total"] == 2


def test_motivo_real_de_navegador_ausente(carga, ambiente, monkeypatch):
    semear(ambiente)

    def falhar(*a, **kw):
        raise SourceUnavailable("planalto:NAVEGADOR_INSTALADO_AUSENTE")

    monkeypatch.setattr(ambiente, "_capture_work", falhar)
    r = executar(carga, ambiente)
    assert (r.interrompido, r.retidos) == ("navegador_indisponivel", 0)


def test_carga_nao_reautentica_todo_acervo_por_diploma(carga, ambiente, monkeypatch):
    semear(ambiente, 4, 2)
    monkeypatch.setattr(ambiente, "_capture_work", lambda work, **kw: capturar(ambiente, work))
    from freoa_verifica.store import blobs

    original = blobs.authenticate_blob
    chamadas = []

    def autenticar(sha, **kw):
        chamadas.append(sha)
        return original(sha, **kw)

    monkeypatch.setattr(blobs, "authenticate_blob", autenticar)
    r = executar(carga, ambiente, fase="leis")
    assert (r.capturados, r.pendentes) == (4, 0)
    # No máximo três conferências por captura: admissão, cobertura final, relatório.
    assert len(chamadas) <= 12


@pytest.mark.parametrize("resultado", [None, "captura"])
def test_transacao_nao_confirmada_nunca_marcada_nem_confirmada(carga, ambiente, monkeypatch, resultado):
    semear(ambiente, 1)
    rw = capturar(ambiente, WorkKey("federal", "lei", "99", 2020))

    def capturar_pendente(*a, **kw):
        ambiente.conn.execute("INSERT INTO meta(key,value) VALUES ('pendente_teste','nao_confirmado')")
        return rw if resultado else None

    monkeypatch.setattr(ambiente, "_capture_work", capturar_pendente)
    with pytest.raises(ValueError, match="confirmada"):
        executar(carga, ambiente)
    assert ambiente.conn.in_transaction
    assert marcas(ambiente) == 0
    ambiente.conn.rollback()


@pytest.mark.parametrize("modo,codigo", [("completa", 0), ("interrompida", 2), ("ate", 0)])
def test_cli_codigos_carga(carga, ambiente, monkeypatch, capsys, modo, codigo):
    semear(ambiente, 4 if modo == "ate" else 2, 2 if modo == "ate" else 0)
    if modo == "interrompida":
        def captura(*a, **kw):
            raise SourceUnavailable("planalto:NAVEGADOR_INDISPONIVEL")
    else:
        def captura(self, work, **kw):
            return capturar(self, work)
    monkeypatch.setattr(Verifica, "_capture_work", captura)
    # O orçamento real persiste; só o intervalo é retirado no teste da CLI.
    original = carga.carregar
    monkeypatch.setattr(carga, "carregar", lambda *a, **kw: original(*a, **kw, dormir=lambda _: None))
    args = ["--home", str(ambiente.home), "acervo", "carregar", "--fase",
            "leis" if modo == "ate" else "nucleo", "--json"]
    if modo == "ate":
        args += ["--ate", "0.5"]
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == codigo
    resultado = json.loads(capsys.readouterr().out)
    assert resultado["capturados"] == (0 if modo == "interrompida" else 2)


def test_sem_reordenar_fila_nem_importar_conector(carga, ambiente, monkeypatch):
    import ast
    from pathlib import Path

    semear(ambiente)
    original = indice_federal.proximos
    monkeypatch.setattr(indice_federal, "proximos", lambda c, n: list(reversed(original(c, n))))
    chamadas = []

    def captura(work, **kw):
        chamadas.append(work.number)
        return capturar(ambiente, work)

    monkeypatch.setattr(ambiente, "_capture_work", captura)
    executar(carga, ambiente)
    assert chamadas == ["1", "2"]
    mod = ast.parse(Path(carga.__file__).read_text(encoding="utf-8"))
    imports = [n.module for n in ast.walk(mod) if isinstance(n, ast.ImportFrom)]
    assert "freoa_verifica.transport" not in imports
    assert all(not m.startswith("freoa_verifica.connectors.") or m == "freoa_verifica.connectors.base"
               for m in imports)


# Integração 3.4d2: controlador, serviço, conector e orçamento reais.


@pytest.fixture
def rota0098(ambiente, monkeypatch, navegador, proibir_rede):
    from unittest.mock import Mock
    from freoa_verifica import transport
    from freoa_verifica.assistida import automatizada
    from freoa_verifica.connectors import planalto

    automatizada.config_gravar(ambiente.home, True)
    browser = Mock(return_value=navegador)
    http = Mock(side_effect=AssertionError("HTTP direto proibido"))
    monkeypatch.setattr(transport, "capturar_navegador", browser)
    monkeypatch.setattr(planalto, "connector_fetch", http)
    yield ambiente, browser
    http.assert_not_called()
    assert proibir_rede == []


def semear0098(svc, numero="6404", especie="lei", ano=1976, data="1976-12-15"):
    svc.conn.execute(
        "INSERT INTO indice_federal(urn, especie, numero, ano, data, situacao_fonte, "
        "url_planalto, prioridade) VALUES (?, ?, ?, ?, ?, 'vigente_segundo_a_fonte', ?, 2)",
        (f"urn:teste:{especie}:{numero}", especie, numero, ano, data,
         "https://outro.invalid/url-do-indice-nao-deve-ser-usada"))
    svc.conn.commit()


def executar0098(svc):
    from freoa_verifica import carga as real
    return executar(real, svc, fase="leis")


def test_0098_captura_marca_recibo_e_orcamento(rota0098, monkeypatch):
    from unittest.mock import Mock
    from freoa_verifica.store import repo

    svc, browser = rota0098
    semear0098(svc)
    o = Orcamento(svc.home / "orcamento.json")
    permitir, registrar = Mock(wraps=o.permitir), Mock(wraps=o.registrar)
    monkeypatch.setattr(o, "permitir", permitir)
    monkeypatch.setattr(o, "registrar", registrar)
    from freoa_verifica import carga as real
    r = real.carregar(svc, svc.conn, o, "leis", dormir=lambda _: None)
    assert (r.capturados, r.retidos, r.pendentes, r.interrompido) == (1, 0, 0, None)
    cid = svc.conn.execute("SELECT capture_id FROM indice_federal").fetchone()[0]
    cap = repo.get_capture(svc.conn, cid)
    assert cap["source_id"] == "planalto"
    assert cap["modalidade_acesso"] == "navegador_automatizado"
    assert repo.conferir_recibo_navegador(cap) == browser.return_value.navegador_automatizado
    browser.assert_called_once()
    permitir.assert_called_once_with("carga")
    registrar.assert_called_once_with(200, False)
    assert "outro.invalid" not in str(browser.call_args)


@pytest.mark.parametrize("estado", ["ausente", "desligada", "{", '{"planalto": "true"}',
                                   '{"planalto": 1}', '{"planalto": true, "extra": false}', '[]'])
@pytest.mark.parametrize("existente", [False, True])
def test_0098_pre_voo_recusa_sem_efeitos(rota0098, monkeypatch, estado, existente):
    from tests.test_politica_planalto_0098 import configurar
    from freoa_verifica import carga as real

    svc, browser = rota0098
    semear0098(svc)
    (svc.home / "navegador-0098.json").unlink()
    configurar(svc.home, estado)
    caminho = svc.home / "orcamento.json"
    if existente:
        Orcamento(caminho).registrar(200, False)
    antes = caminho.read_bytes() if existente else None
    monkeypatch.setattr(Orcamento, "permitir", proibido)
    monkeypatch.setattr(Orcamento, "registrar", proibido)
    r = real.carregar(svc, svc.conn, Orcamento(caminho), "leis", dormir=proibido)
    motivo = ("acervo_legado_sem_nova_captura" if estado in {"ausente", "desligada"}
              else "CONFIG_NAVEGADOR_INVALIDA")
    assert (r.interrompido, r.motivo, r.retidos, r.capturados) == ("fonte_indisponivel", motivo, 0, 0)
    assert marcas(svc) == 0
    assert svc.conn.execute("SELECT count(*) FROM carga_retencao").fetchone()[0] == 0
    assert (caminho.read_bytes() if caminho.exists() else None) == antes
    browser.assert_not_called()


def test_0098_outra_obra_retida_e_fila_segue(rota0098):
    svc, browser = rota0098
    semear0098(svc, "6500")
    semear0098(svc)
    r = executar0098(svc)
    assert (r.capturados, r.retidos, r.pendentes, r.interrompido) == (1, 1, 0, None)
    assert r.retencoes[0]["motivo"] == "identidade_do_item_divergente"
    assert svc.conn.execute("SELECT capture_id FROM indice_federal WHERE numero='6500'").fetchone()[0] is None
    assert browser.call_count == 2
    assert "6500" in browser.call_args_list[0].args[0]
    assert "6404" in browser.call_args_list[1].args[0]


@pytest.mark.parametrize("motivo,interrompido", [
    ("DESAFIO_NAVEGADOR", "disjuntor"),
    ("NAVEGADOR_INDISPONIVEL", "navegador_indisponivel"),
    ("STATUS_NAVEGADOR_RECUSADO", "fonte_indisponivel"),
    ("CONFIG_NAVEGADOR_INVALIDA", "fonte_indisponivel"),
    ("acervo_legado_sem_nova_captura", "fonte_indisponivel"),
])
def test_0098_falha_real_interrompe_sem_reter(rota0098, motivo, interrompido):
    from freoa_verifica.connectors.base import Unavailable

    svc, browser = rota0098
    semear0098(svc)
    semear0098(svc, "6385", data="1976-12-07")
    browser.side_effect = Unavailable(motivo)
    r = executar0098(svc)
    assert (r.interrompido, r.motivo, r.retidos, r.capturados, r.pendentes) == (
        interrompido, "planalto:" + motivo, 0, 0, 2)
    assert marcas(svc) == 0
    assert svc.conn.execute("SELECT count(*) FROM carga_retencao").fetchone()[0] == 0
    browser.assert_called_once()
    if motivo == "DESAFIO_NAVEGADOR":
        permissao = Orcamento(svc.home / "orcamento.json").permitir("carga")
        assert not permissao.ok
        assert permissao.motivo == "disjuntor"


def test_0098_decreto_sem_regra_nao_usa_url_indice(rota0098):
    svc, browser = rota0098
    semear0098(svc, "11129", "decreto", 2022, "2022-07-11")
    r = executar0098(svc)
    assert (r.capturados, r.retidos, r.interrompido) == (0, 1, None)
    assert r.retencoes[0]["motivo"] == "sem_rota"
    assert marcas(svc) == 0
    browser.assert_not_called()


@pytest.mark.parametrize("host", ["outro.invalid", "portaldalegislacao.presidencia.gov.br"])
def test_0098_outro_host_retido_sem_marca(carga, ambiente, monkeypatch, host):
    semear(ambiente, 1)

    def captura(work, **kw):
        body = ("<html><h1>LEI Nº 1, DE 1 DE JANEIRO DE 2020</h1>"
                "<p>Art. 1º Texto sintético para testar recusa de host.</p></html>").encode()
        rw = ambiente.indexar_obra(
            source_id="planalto", work_key=work, document=parse_planalto(body), body=body,
            url=f"https://{host}/ccivil_03/leis/l1.htm", fetched_at="2026-12-01T00:00:00+00:00",
            work_date="2020-01-01", content_type="text/html; charset=utf-8")
        ambiente.conn.commit()
        return rw

    monkeypatch.setattr(ambiente, "_capture_work", captura)
    r = executar(carga, ambiente)
    assert (r.capturados, r.retidos, marcas(ambiente)) == (0, 1, 0)
    assert r.retencoes[0]["motivo"] == "fonte_nao_planalto"


def test_0098_fase_completa_config_desligada(ambiente, monkeypatch, capsys):
    from freoa_verifica.assistida import automatizada

    semear(ambiente)
    for n in (1, 2):
        capturar(ambiente, WorkKey("federal", "lei", str(n), 2020))
    automatizada.config_gravar(ambiente.home, False)
    caminho = ambiente.home / "orcamento_planalto.json"
    Orcamento(caminho).registrar(200, False)
    antes = caminho.read_bytes()
    monkeypatch.setattr(Orcamento, "permitir", proibido)
    monkeypatch.setattr(Orcamento, "registrar", proibido)
    monkeypatch.setattr(Verifica, "_capture_work", proibido)
    with pytest.raises(SystemExit) as exc:
        cli.main(["--home", str(ambiente.home), "acervo", "carregar", "--fase", "nucleo", "--json"])
    assert exc.value.code == 0
    assert json.loads(capsys.readouterr().out)["interrompido"] is None
    assert caminho.read_bytes() == antes
    assert marcas(ambiente) == 2


def test_0098_imports_sem_transporte_nem_conector_concreto():
    import ast
    from pathlib import Path
    from freoa_verifica import carga as real

    tree = ast.parse(Path(real.__file__).read_text(encoding="utf-8"))
    nomes = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            nomes.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            nomes.extend(f"{node.module}.{a.name}" for a in node.names)
    assert not any(n == "freoa_verifica.transport" or n.startswith("freoa_verifica.transport.") for n in nomes)
    assert all(not n.startswith("freoa_verifica.connectors.") or n.startswith("freoa_verifica.connectors.base.")
               for n in nomes)
