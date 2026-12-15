"""R-H: confronto de cada caminho de lista pura, sem liberar a lista inteira."""

import json
from dataclasses import asdict, replace

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.citation import extract, parse_one
from freoa_verifica.parsers.model import ParsedDocument, Provision, Redaction
from freoa_verifica.service import Verifica
from freoa_verifica.verify import (
    Dimension,
    VerificationResult,
    _respeitar_confianca_da_citacao,
    verificar,
)


L = "arts. 116, 117 e 118 da Lei das S.A."


@pytest.fixture
def svc(tmp_path, monkeypatch):
    """Fixture sintetica gerada aqui para confrontar tres dispositivos distintos."""
    monkeypatch.setenv("FV_OFFLINE", "1")
    with Verifica(tmp_path / "home") as service:
        provisions = [
            Provision(path, path, "", redactions=[Redaction(text, False, 0)])
            for path, text in [
                ("art116", "Regra primeira."),
                ("art117", "Regra segunda."),
                ("art118", "Regra terceira."),
            ]
        ]
        service.indexar_obra(
            source_id="planalto",
            work_key=WorkKey("federal", "lei", "6404", 1976),
            document=ParsedDocument(
                "test", "1", "Lei 6.404/1976", None, "Texto de teste.",
                provisions=provisions,
            ),
            body=b"captura sintetica",
            url="https://www.planalto.gov.br/test",
        )
        yield service


def recibo(svc, run_id):
    return json.loads(svc.conn.execute(
        "SELECT result_json FROM run WHERE id=?", (run_id,),
    ).fetchone()[0])


def recusa(result):
    assert result["identity"]["status"] == "unknown"
    assert result["identity"]["reason_code"] == "ASSOCIACAO_REQUER_CONFERENCIA"
    assert result["text"]["status"] != "verified"
    assert result["temporal"]["status"] != "vigente_na_fonte"


@pytest.mark.parametrize("trecho,status", [
    ("Regra segunda.", ["divergent", "verified", "divergent"]),
    ("Regra primeira.", ["verified", "divergent", "divergent"]),
    (None, ["not_assessed"] * 3),
])
def test_h1_fachada_confere_cada_caminho(svc, trecho, status):
    texto = L if trecho is None else L + ': \u201c' + trecho + '\u201d'
    rows = svc.verificar_texto(texto)["citacoes"]
    assert [row["caminho"] for row in rows] == ["art116", "art117", "art118"]
    assert [row["verificacao"]["citation"]["path"] for row in rows] == [
        "art116", "art117", "art118",
    ]
    for row in rows:
        for item in (row, row["verificacao"]):
            assert item["identity"]["status"] == "verified"
            assert item["identity"]["reason_code"] == "OBRA_E_CAMINHO_OK"
    assert [row["text"]["status"] for row in rows] == status
    assert [row["verificacao"]["text"]["status"] for row in rows] == status


@pytest.mark.parametrize("persistir", [False, True])
@pytest.mark.parametrize("path", ["art117", "art116"])
def test_h2_direto_selecionado_e_recibo(svc, persistir, path):
    result = verificar(
        L, "Regra segunda.", resolver=svc._resolver_adapter(),
        _path=path, persistir=persistir, repo=svc.conn,
    )
    items = [asdict(result)]
    if persistir:
        saved = recibo(svc, result.run_id)
        for dim in ("identity", "text", "temporal"):
            assert saved[dim]["status"] == items[0][dim]["status"]
        items.append(saved)
    else:
        assert result.run_id is None
    for item in items:
        assert item["identity"]["status"] == "verified"
        if path == "art117":
            assert item["text"]["status"] == "verified"
        else:
            assert item["text"]["status"] != "verified"


@pytest.mark.parametrize("trecho", [None, "Regra primeira.", "Regra segunda."])
@pytest.mark.parametrize("persistir", [False, True])
def test_h3_direto_sem_selecao_recusa(svc, trecho, persistir):
    result = verificar(
        L, trecho, resolver=svc._resolver_adapter(), repo=svc.conn, persistir=persistir,
    )
    recusa(asdict(result))
    if persistir:
        saved = recibo(svc, result.run_id)
        recusa(saved)
        for dim in ("identity", "text", "temporal"):
            assert saved[dim]["status"] == getattr(result, dim).status
    else:
        assert result.run_id is None


@pytest.mark.parametrize("trecho", [None, "Regra primeira.", "Regra segunda."])
def test_h3_fachada_de_citacao_recusa(svc, trecho):
    result = svc.verificar_citacao(L, trecho)
    recusa(result)
    saved = recibo(svc, result["run_id"])
    recusa(saved)
    for dim in ("identity", "text", "temporal"):
        assert saved[dim]["status"] == result[dim]["status"]


def resultado(citation):
    return VerificationResult(
        Dimension("verified"), Dimension("verified"), Dimension("vigente_na_fonte"),
        Dimension("not_assessed"), citation=citation,
    )


@pytest.mark.parametrize("caso", ["flag", "duas_obras", "provavel"])
def test_h4_selecao_nao_dispensa_outros_disparos(caso):
    if caso == "flag":
        citation = parse_one(L)
        assert citation.confidence == "provavel"
        assert "citacao_composta" in citation.flags
    elif caso == "duas_obras":
        surface = "art. 5\u00ba da Lei 6.404/1976 e art. 7\u00ba da Lei 10.406/2002"
        citation = replace(extract(surface)[0], raw=surface)
        assert citation.confidence == "exata"
    else:
        citation = replace(extract(L)[1], confidence="provavel", flags=[])
    result = resultado(citation)
    _respeitar_confianca_da_citacao(result, caminho_selecionado=True, finalizar=True)
    recusa(asdict(result))


@pytest.mark.parametrize("selecionado", [False, True])
def test_h5_controle_positivo_da_guarda(selecionado):
    citation = next(item for item in extract(L) if item.path == "art117")
    result = resultado(citation)
    before = asdict(result)
    _respeitar_confianca_da_citacao(result, caminho_selecionado=selecionado)
    if selecionado:
        assert asdict(result) == before
    else:
        recusa(asdict(result))


E = "arts. 3\u00ba e 4\u00ba da Lei n\u00ba 8.069/1990"
REP = "arts. 116, 117 e 116 da Lei das S.A."


@pytest.fixture
def svc_eca(svc):
    """Segunda obra sintetica no mesmo home, com captura e URL distintas."""
    svc.indexar_obra(
        source_id="planalto",
        work_key=WorkKey("federal", "lei", "8069", 1990),
        document=ParsedDocument(
            "test", "1", "Lei 8.069/1990", None, "Texto ECA de teste.",
            provisions=[
                Provision(path, path, "", redactions=[Redaction(text, False, 0)])
                for path, text in [
                    ("art3", "Regra terceira do ECA."),
                    ("art4", "Regra quarta do ECA."),
                ]
            ],
        ),
        body=b"captura sintetica ECA",
        url="https://www.planalto.gov.br/test-eca",
    )
    return svc


def test_h6_0_eca_precondicao():
    c = parse_one(E)
    assert (c.path, c.confidence, c.flags) == ("art3", "exata", [])


@pytest.mark.parametrize("trecho", [None, "Regra terceira do ECA.", "Regra quarta do ECA."])
@pytest.mark.parametrize("persistir", [False, True])
def test_h6a_eca_direto_sem_selecao(svc_eca, trecho, persistir):
    result = verificar(
        E, trecho, resolver=svc_eca._resolver_adapter(),
        repo=svc_eca.conn, persistir=persistir,
    )
    recusa(asdict(result))
    if persistir:
        saved = recibo(svc_eca, result.run_id)
        recusa(saved)
        for dim in ("identity", "text", "temporal"):
            assert saved[dim] == {
                "status": getattr(result, dim).status,
                "reason_code": getattr(result, dim).reason_code,
            }
    else:
        assert result.run_id is None


@pytest.mark.parametrize("trecho", [None, "Regra terceira do ECA.", "Regra quarta do ECA."])
def test_h6b_eca_fachada_sem_selecao(svc_eca, trecho):
    result = svc_eca.verificar_citacao(E, trecho)
    recusa(result)
    saved = recibo(svc_eca, result["run_id"])
    recusa(saved)
    for dim in ("identity", "text", "temporal"):
        assert saved[dim] == {
            "status": result[dim]["status"],
            "reason_code": result[dim]["reason_code"],
        }


@pytest.mark.parametrize("persistir", [False, True])
@pytest.mark.parametrize("path", ["art4", "art3"])
def test_h6c_eca_selecionado(svc_eca, persistir, path):
    result = verificar(
        E, "Regra quarta do ECA.", resolver=svc_eca._resolver_adapter(),
        repo=svc_eca.conn, persistir=persistir, _path=path,
    )
    items = [asdict(result)]
    if persistir:
        items.append(recibo(svc_eca, result.run_id))
    else:
        assert result.run_id is None
    for item in items:
        assert item["identity"]["status"] == "verified"
        assert (item["text"]["status"] == "verified") == (path == "art4")


def test_h6d_eca_verificar_texto(svc_eca):
    rows = svc_eca.verificar_texto(E + ': \u201cRegra quarta do ECA.\u201d')["citacoes"]
    assert [(r["caminho"], r["identity"]["status"], r["text"]["status"]) for r in rows] == [
        ("art3", "verified", "divergent"), ("art4", "verified", "verified"),
    ]


@pytest.mark.parametrize("index,path", [(0, "art116"), (1, "art117")])
def test_h7_guarda_caminho_repetido(index, path):
    c = extract(REP)[index]
    assert (c.path, c.confidence, c.flags, c.raw) == (path, "exata", [], REP)
    result = resultado(c)
    before = asdict(result)
    _respeitar_confianca_da_citacao(result, caminho_selecionado=True)
    if path == "art116":
        recusa(asdict(result))
    else:
        assert asdict(result) == before


@pytest.mark.parametrize("path", ["art116", "art117"])
def test_h7_direto_caminho_repetido(svc, path):
    result = verificar(
        REP, "Regra segunda.", resolver=svc._resolver_adapter(),
        repo=svc.conn, persistir=False, _path=path,
    )
    if path == "art116":
        recusa(asdict(result))
    else:
        assert result.identity.status == result.text.status == "verified"


def test_h7_verificar_texto_caminho_repetido(svc):
    rows = svc.verificar_texto(REP + ': \u201cRegra segunda.\u201d')["citacoes"]
    assert [(r["caminho"], r["identity"]["status"], r["text"]["status"]) for r in rows] == [
        ("art116", "unknown", "divergent"),
        ("art117", "verified", "verified"),
        ("art116", "unknown", "divergent"),
    ]


def test_h4_obra_mista():
    surface = "arts. 116 e 117 da Lei 6.404/1976 e art. 118 da Lei 10.406/2002"
    c = replace(extract(surface)[0], raw=surface)
    assert c.confidence == "exata"
    assert c.flags == []
    result = resultado(c)
    _respeitar_confianca_da_citacao(result, caminho_selecionado=True)
    recusa(asdict(result))


def test_h8_selecao_explicita_em_todas_as_saidas():
    import ast
    from pathlib import Path

    import freoa_verifica.verify as verify

    tree = ast.parse(Path(verify.__file__).read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    func = functions["verificar"]
    final = next(node for node in func.body
                 if isinstance(node, ast.FunctionDef) and node.name == "finalizar")
    # As 17 saídas continuam protegidas: seis recusas anteriores à resolução
    # e onze saídas pelo finalizador comum de veto, cobertura e persistência.
    returns = [node for stmt in func.body if stmt is not final
               for node in ast.walk(stmt) if isinstance(node, ast.Return)]
    assert len(returns) == 17
    for node in returns:
        assert isinstance(node.value, ast.Call)
        assert isinstance(node.value.func, ast.Name)
        assert node.value.func.id == ("_persist" if node.lineno < final.lineno else "finalizar")
    final_calls = [node for node in ast.walk(final)
                   if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                   and node.func.id == "_persist"]
    assert len(final_calls) == 1
    calls = [node for node in ast.walk(func)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
             and node.func.id == "_persist"]
    assert len(calls) == 7
    for call in calls:
        assert "caminho_selecionado" in {kw.arg for kw in call.keywords}
        selected = next(kw.value for kw in call.keywords if kw.arg == "caminho_selecionado")
        assert ast.dump(selected) == ast.dump(ast.parse("_path is not None", mode="eval").body)
        assert isinstance(call.args[1], ast.Name) and call.args[1].id == "persistir"
    for name in ("_persist", "_respeitar_confianca_da_citacao"):
        args = functions[name].args
        assert "caminho_selecionado" not in {arg.arg for arg in args.posonlyargs + args.args}
        defaults = dict(zip((arg.arg for arg in args.kwonlyargs), args.kw_defaults))
        assert "caminho_selecionado" in defaults
        default = defaults["caminho_selecionado"]
        assert isinstance(default, ast.Constant) and default.value is False
