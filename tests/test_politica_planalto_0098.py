"""Portão privado 0098: serviço/conector reais, eventos de navegador simulados."""

import ast
from pathlib import Path
from unittest.mock import Mock

import pytest

import freoa_verifica
from freoa_verifica import politica_captura, transport
from freoa_verifica.assistida import automatizada
from freoa_verifica.connectors import planalto
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.identity import IdentityMismatch
from freoa_verifica.service import Verifica
from freoa_verifica.store import repo
from freoa_verifica.verify import SourceUnavailable, WorkKey
from tests.test_issue73_nucleo import navegador  # noqa: F401

LEI = WorkKey("federal", "lei", "6404", 1976)
FECHADA = "acervo_legado_sem_nova_captura"
INVALIDAS = ['{', '{"planalto": true, "extra": false}', '{"planalto": "true"}',
             '{"planalto": 1}', '[]']


def configurar(home, estado):
    if estado == "ausente":
        return
    if estado == "desligada":
        automatizada.config_gravar(home, False)
    else:
        (home / "navegador-0098.json").write_text(estado, encoding="utf-8")


@pytest.mark.parametrize("estado", ["ausente", "desligada", *INVALIDAS])
def test_portao_config(tmp_path, estado):
    configurar(tmp_path, estado)
    motivo = FECHADA if estado in {"ausente", "desligada"} else "CONFIG_NAVEGADOR_INVALIDA"
    with pytest.raises(Unavailable, match=motivo):
        politica_captura.exigir_planalto_0098(tmp_path)


def test_home_nulo_nao_le_config_nem_ambiente(monkeypatch):
    ler = Mock(side_effect=AssertionError("home real"))
    monkeypatch.setattr(automatizada, "config_ler", ler)
    monkeypatch.setenv("FV_PLANALTO_NAVEGADOR", "1")
    with pytest.raises(Unavailable, match=FECHADA):
        politica_captura.exigir_planalto_0098(None)
    ler.assert_not_called()


@pytest.fixture
def ambiente(tmp_path, monkeypatch, navegador, proibir_rede):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    automatizada.config_gravar(tmp_path, True)
    browser = Mock(return_value=navegador)
    http = Mock(side_effect=AssertionError("HTTP direto proibido"))
    monkeypatch.setattr(transport, "capturar_navegador", browser)
    monkeypatch.setattr(planalto, "connector_fetch", http)
    with Verifica(tmp_path) as svc:
        yield svc, browser
    http.assert_not_called()
    assert proibir_rede == []


def vazio(svc):
    for tabela in ("capture", "work"):
        assert svc.conn.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0] == 0


def test_captura_com_recibo(ambiente):
    svc, browser = ambiente
    rw = svc._capture_work(LEI, fonte="planalto", rota_0098=True)
    assert rw.source_id == "planalto"
    cap = repo.get_capture(svc.conn, rw.capture_id)
    assert cap["modalidade_acesso"] == "navegador_automatizado"
    assert repo.conferir_recibo_navegador(cap) == browser.return_value.navegador_automatizado
    browser.assert_called_once()


@pytest.mark.parametrize("estado", ["ausente", "desligada", *INVALIDAS])
def test_servico_portao_fechado(ambiente, estado):
    svc, browser = ambiente
    (svc.home / "navegador-0098.json").unlink()
    configurar(svc.home, estado)
    motivo = FECHADA if estado in {"ausente", "desligada"} else "CONFIG_NAVEGADOR_INVALIDA"
    with pytest.raises(SourceUnavailable) as exc:
        svc._capture_work(LEI, fonte="planalto", rota_0098=True)
    assert exc.value.reason == f"planalto:{motivo}"
    assert exc.value.fontes_consultadas[0]["fonte"] == "planalto"
    assert exc.value.fontes_consultadas[0]["motivo"] == motivo
    browser.assert_not_called()
    vazio(svc)


def test_identidade_divergente_nao_grava(ambiente):
    svc, browser = ambiente
    with pytest.raises(IdentityMismatch):
        svc._capture_work(WorkKey("federal", "lei", "6385", 1976), fonte="planalto", rota_0098=True)
    browser.assert_called_once()
    vazio(svc)


@pytest.mark.parametrize("motivo", ["DESAFIO_NAVEGADOR", "NAVEGADOR_INDISPONIVEL"])
def test_indisponibilidade_sem_repeticao(ambiente, motivo):
    svc, browser = ambiente
    browser.side_effect = Unavailable(motivo)
    with pytest.raises(SourceUnavailable) as exc:
        svc._capture_work(LEI, fonte="planalto", rota_0098=True)
    assert exc.value.reason == f"planalto:{motivo}"
    browser.assert_called_once()
    vazio(svc)


def test_sem_marcador_e_resolve_fechados(ambiente):
    svc, browser = ambiente
    assert svc._capture_work(LEI, fonte="planalto") is None
    with pytest.raises(SourceUnavailable, match="fonte_selecionada_nao_capturada"):
        svc._resolve(LEI, fonte="planalto")
    for nome in ("obter_dispositivo",):
        out = getattr(svc, nome)("art. 1 da Lei 6404/1976", fonte="planalto")
        assert "fonte_selecionada_nao_capturada" in str(out)
    browser.assert_not_called()
    vazio(svc)


@pytest.mark.parametrize("fonte,autoridade", [(None, "federal"), ("camara_legin", "federal"),
                                            ("planalto", "estadual")])
def test_marcador_nao_abre_outras_rotas(ambiente, fonte, autoridade):
    svc, browser = ambiente
    # Diretório no lugar do arquivo de ativação causa falha local de leitura.
    # O Planalto é o primeiro no laço não federal: abrir indevidamente o portão
    # ainda chamaria o navegador antes dessa recusa local.
    (svc.home / "camara_ativacao.json").mkdir()
    work = WorkKey(autoridade, "lei", "6404", 1976)
    try:
        svc._capture_work(work, fonte=fonte, rota_0098=True)
    except SourceUnavailable:
        pass
    browser.assert_not_called()
    vazio(svc)


def test_demais_caminhos_fechados(ambiente, tmp_path):
    from freoa_verifica import captura
    from freoa_verifica.semente import SementeSync

    svc, browser = ambiente
    con = svc._get("planalto")
    cand = con.resolve({"tipo": "LEI", "numero": "6404", "ano": 1976})
    assert svc.buscar_legislacao(q="Lei 6404/1976", fonte="planalto")["fontes"]["planalto"]["motivo"] == FECHADA
    with pytest.raises(Unavailable, match=FECHADA):
        svc._index_candidate_legis(con, cand)
    with pytest.raises(Unavailable, match=FECHADA):
        captura.capturar(conector="planalto", url=cand.url, destino=tmp_path / "captura", sonda=False)
    assert svc.sincronizar(fontes=["planalto"])["fontes"][0]["motivo"] == FECHADA
    sync = SementeSync(svc, max_itens=1, fontes=["planalto"])
    assert sync._capturar_legis("planalto", "LEI:6404:1976", connector_id="planalto",
                                work_key=LEI, label="Lei 6404/1976") == ("indisponivel", None)
    assert sync.state.get("planalto", "LEI:6404:1976")["motivo"] == FECHADA
    browser.assert_not_called()
    vazio(svc)


def test_health_semente_alteradores_e_renovacao(tmp_path, monkeypatch, navegador, proibir_rede):
    from freoa_verifica.parsers.model import Annotation
    from freoa_verifica.semente import SementeSync
    from tests.test_issue73_nucleo import indexar

    monkeypatch.delenv("FV_OFFLINE", raising=False)
    automatizada.config_gravar(tmp_path, True)
    browser = Mock(side_effect=AssertionError("Planalto fechado"))
    http = Mock(side_effect=AssertionError("HTTP direto proibido"))
    monkeypatch.setattr(transport, "capturar_navegador", browser)
    monkeypatch.setattr(planalto, "connector_fetch", http)
    with Verifica(tmp_path) as svc:
        # Obra preexistente com recibo válido; nenhuma obtenção nesta preparação.
        rw = indexar(svc, navegador)
        rw.document.provisions[0].redactions[-1].annotations = [
            Annotation("redacao_dada", "nota sintética", "Lei 7.000, de 2000", act_date="2000")]
        sync = SementeSync(svc, max_itens=1, fontes=["planalto"])
        sync._resolve_alteradores("LEI:6404:1976", document=rw.document)
        assert sync.state.get("alterador_data", "LEI:7000:2000")["motivo"] == FECHADA
        assert sync.state.get("alterador", "LEI:7000:2000")["motivo"] == FECHADA
        out = svc.renovar_acervo(dias=-1, limite=1)
        assert out["renovadas"] == []
        assert out["falhas"] or out.get("adiadas")
        # Restringe somente o inventário de diagnóstico, não o serviço/conector.
        monkeypatch.setattr("freoa_verifica.service.registry", lambda: {"planalto": planalto.PlanaltoConnector})
        health = svc.doctor()
        check = next(c for c in health["verificacoes"] if c["nome"] == "fonte:planalto")
        assert check["detalhe"] == FECHADA
        assert svc.conn.execute("SELECT COUNT(*) FROM capture").fetchone()[0] == 1
    browser.assert_not_called()
    http.assert_not_called()
    assert proibir_rede == []


def test_ast_independe_do_local_dos_testes(monkeypatch, tmp_path):
    monkeypatch.setitem(globals(), "__file__", str(tmp_path / "tests" / Path(__file__).name))
    test_ast_marcador_privado_e_politica_preservada()


def test_ast_marcador_privado_e_politica_preservada():
    raiz = Path(freoa_verifica.__file__).resolve().parent
    declaracoes = []
    chamadas = []
    for arquivo in raiz.rglob("*.py"):
        tree = ast.parse(arquivo.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if any(k.arg == "rota_0098" for k in node.keywords):
                    donos = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                             and node in ast.walk(n)]
                    chamadas.append((arquivo.relative_to(raiz).as_posix(), [n.name for n in donos]))
                    assert isinstance(node.func, ast.Attribute) and node.func.attr == "_capture_work"
                    kw = {k.arg: k.value for k in node.keywords}
                    assert isinstance(kw["rota_0098"], ast.Constant) and kw["rota_0098"].value is True
                    assert isinstance(kw.get("fonte"), ast.Constant) and kw["fonte"].value == "planalto"
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                args = node.args
                if any(a.arg == "rota_0098" for a in [*args.posonlyargs, *args.args, *args.kwonlyargs]):
                    declaracoes.append((arquivo.name, node.name))
                    assert "rota_0098" in [a.arg for a in args.kwonlyargs]
            if arquivo.name == "politica_captura.py" and isinstance(node, ast.Attribute):
                assert node.attr not in {"environ", "getenv"}
    assert chamadas == [("carga.py", ["_capturar"])]
    assert declaracoes == [("service.py", "_capture_work")]
    assert politica_captura.LEGIS_NOVA_CAPTURA == frozenset(politica_captura.LEGIS_CONNECTORS) - {"planalto"}
    with pytest.raises(Unavailable, match=FECHADA):
        politica_captura.exigir_nova_captura("planalto")
