"""Task 5.1v: contrato aditivo, três fachadas, capturas reais e nenhuma rede.

Situações cadastrais controladas e entradas do mapeador são sintéticas inline;
não alteram os bytes das capturas nem os snapshots do contrato.
"""

from __future__ import annotations

import copy
import json
import sqlite3
from datetime import datetime

import pytest

from freoa_verifica import service, situacao
from freoa_verifica.aliases import WorkKey
from freoa_verifica.contrato import DEPRECATED, EXPERIMENTAL
from freoa_verifica.parsers.bcb_json import parse_bcb_json
from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.verify import SourceAmbiguous
from tests.contrato import harness as h
from tests.contrato.test_contrato import _responder, ambiente  # noqa: F401
from tests.fixture_util import guardar_data_da_captura, load_fixture, load_meta

NOVAS = {"vigencia_tipada", "avisos_vigencia"}
TIPADAS = {"revogada", "vigente_segundo_a_fonte", "sem_revogacao_registrada", "nao_informada", "conflitante"}
BONS = {"verified", "vigente_na_fonte"}
# União explícita dos literais de TemporalResult e Dimension, mais valor desconhecido.
STATUS = ("verified", "vigente_na_fonte", "unknown", "revogado", "nao_existia", "ambiguous",
          "divergent", "not_found", "unavailable", "not_assessed", "literal_inventado", None)
ALVOS = [(c, f, a) for c, f, a in h.CASOS if f in {"obter_dispositivo", "verificar_citacao"}]


def _status(nome, out):
    return (out.get("vigencia" if nome == "obter_dispositivo" else "temporal") or {}).get("status")


def _sem_tipadas(obj):
    if isinstance(obj, dict):
        assert not NOVAS.intersection(obj), obj
        for valor in obj.values():
            _sem_tipadas(valor)
    elif isinstance(obj, list):
        for valor in obj:
            _sem_tipadas(valor)


def _invariantes(nome, out):
    presente = ("vigencia" if nome == "obter_dispositivo" else "temporal") in out
    assert ("vigencia_tipada" in out) is presente
    if not presente:
        assert "avisos_vigencia" not in out
        return
    tipada = out["vigencia_tipada"]
    assert tipada in TIPADAS
    assert tipada != "vigente_segundo_a_fonte", "S4: serviço não declara vigência"
    status = _status(nome, out)
    if status == "revogado":
        assert tipada in {"revogada", "conflitante"}
    if status not in BONS:
        assert tipada not in {"sem_revogacao_registrada", "vigente_segundo_a_fonte"}
    if "avisos_vigencia" in out:
        avisos = out["avisos_vigencia"]
        assert isinstance(avisos, list) and avisos
        assert all(isinstance(a, str) for a in avisos)
        assert avisos == sorted(set(avisos))
    if tipada == "sem_revogacao_registrada":
        sit = out.get("situacao_obra") or {}
        if not sit or sit.get("situacao") == "nao_aplicavel":
            assert "situacao_da_obra_nao_examinada" in out.get("avisos_vigencia", [])
    _sem_tipadas(out.get("subdispositivos", []))


@pytest.mark.parametrize("caso,nome,args", ALVOS, ids=[x[0] for x in ALVOS])
def test_todo_harness_invariantes_paridade_e_aditividade(ambiente, monkeypatch, caso, nome, args):
    """B10/B11: valores da saída sem helper, não apenas tipos do snapshot antigo."""
    atuais = []
    for adaptador in h.ADAPTADORES:
        out = _responder(ambiente, adaptador, nome, args)
        _invariantes(nome, out)
        erros = h.incompatibilidades(nome, h.carregar(adaptador, caso)["resposta"],
                                    h.normalizar(out), DEPRECATED | EXPERIMENTAL)
        assert not erros, erros
        with monkeypatch.context() as patch:
            patch.setattr(service, "_vigencia_tipada_na_saida", lambda *a, **kw: None)
            anterior = _responder(ambiente, adaptador, nome, args)
        novas = {"vigencia_tipada"} if ("vigencia" if nome == "obter_dispositivo" else "temporal") in out else set()
        if out.get("avisos_vigencia"):
            novas.add("avisos_vigencia")
        assert set(out) - set(anterior) == novas
        assert h.normalizar({k: v for k, v in out.items() if k not in NOVAS}) == h.normalizar(anterior)
        if out.get("run_id") and anterior.get("run_id"):
            # S10 inclui o recibo persistido: a tipada é adição à emissão, não ao registro antigo.
            recibos = [h.normalizar(json.loads(ambiente["python"].conn.execute(
                "SELECT result_json FROM run WHERE id=?", (r["run_id"],)).fetchone()[0]))
                for r in (out, anterior)]
            assert recibos[0] == recibos[1]
        # O MCP já envolve texto oficial em delimitadores de sanitização. A paridade
        # nova é exata; os valores antigos foram comparados integralmente por fachada.
        atuais.append({k: out[k] for k in novas})
    assert atuais[0] == atuais[1] == atuais[2]


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
@pytest.mark.parametrize("nome", ["obter_dispositivo", "verificar_citacao"])
def test_planalto_sem_marca_nao_declara_vigencia(ambiente, adaptador, nome):
    out = _responder(ambiente, adaptador, nome, {"citacao": h.CITACAO_LSA})
    assert _status(nome, out) in BONS
    assert out["vigencia_tipada"] == "sem_revogacao_registrada"
    assert out["avisos_vigencia"] == ["situacao_da_obra_nao_examinada"]


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
def test_obra_revogada_na_ficha(ambiente, adaptador):
    out = _responder(ambiente, adaptador, "obter_dispositivo", {"citacao": h.CITACAO_160_ART1})
    assert out["vigencia"]["status"] == "revogado"
    assert out["vigencia_tipada"] == "revogada"


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
@pytest.mark.parametrize("nome,citacao", [
    ("obter_dispositivo", h.CITACAO_LSA),
    ("verificar_citacao", h.CITACAO_LSA),
    ("obter_dispositivo", h.CITACAO_160),
    ("verificar_citacao", h.CITACAO_160),
])
def test_historica_calculada_depois_da_guarda(ambiente, adaptador, nome, citacao):
    out = _responder(ambiente, adaptador, nome, {"citacao": citacao, "data": "2022-08-01"})
    assert _status(nome, out) not in BONS
    assert out["vigencia_tipada"] == ("revogada" if _status(nome, out) == "revogado" else "nao_informada")


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
@pytest.mark.parametrize("caso,nome,args", [x for x in ALVOS if any(t in x[0] for t in (
    "inexistente", "indisponivel", "requer_conferencia", "sem_caminho", "formato_invalido"))],
    ids=lambda x: x if isinstance(x, str) else None)
def test_nao_afirmacao_e_presenca_exata(ambiente, adaptador, caso, nome, args):
    out = _responder(ambiente, adaptador, nome, args)
    _invariantes(nome, out)
    if "vigencia_tipada" in out:
        assert out["vigencia_tipada"] == "nao_informada", caso


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
def test_identidade_ambigua_no_guardar(ambiente, monkeypatch, adaptador):
    def ambigua(*args, **kwargs):
        raise SourceAmbiguous([{"titulo": "candidato sintético A"}, {"titulo": "candidato sintético B"}])
    monkeypatch.setattr(service.Verifica, "_resolver_adapter", ambigua)
    out = _responder(ambiente, adaptador, "verificar_citacao", {"citacao": h.CITACAO_LSA})
    assert out["identity"]["status"] == "ambiguous"
    assert out["temporal"]["status"] == "unknown"
    assert out["vigencia_tipada"] == "nao_informada"


EXCLUIDOS = [(c, f, a) for c, f, a in h.CASOS
             if f in {"verificar_texto", "resolver_citacao", "historico_dispositivo"} or f.startswith("buscar_")]


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
@pytest.mark.parametrize("caso,nome,args", EXCLUIDOS, ids=[x[0] for x in EXCLUIDOS])
def test_ferramentas_excluidas_inclusive_itens(ambiente, adaptador, caso, nome, args):
    _sem_tipadas(_responder(ambiente, adaptador, nome, args))


@pytest.fixture(scope="module")
def acervo_real(tmp_path_factory):
    """Capturas originais integrais; estados cadastrais sintéticos são gravados por teste."""
    home = tmp_path_factory.mktemp("vigencia-real")
    entradas = [
        ("planalto", "planalto_lei_6404_1976", WorkKey("federal", "lei", "6404", 1976),
         "1976-12-15", parse_planalto),
        ("cvm_normas", "cvm_resol_160_consolid_docx", WorkKey("cvm", "resolucao", "160", 2022),
         "2022-07-13", parse_cvm_docx),
        ("bcb", "bcb_res_cmn_4966", WorkKey("cmn", "resolucao", "4966", 2021),
         "2021-11-25", parse_bcb_json),
    ]
    with service.Verifica(home=home) as svc:
        obras = {}
        for fonte, chave, work, data, parse in entradas:
            meta = load_meta()[chave]
            body = load_fixture(chave)
            obras[fonte] = svc.indexar_obra(
                source_id=fonte, work_key=work, document=parse(body), body=body, url=meta["url"],
                fetched_at=meta["capturado_em"], work_date=data,
                **({"content_type": "text/html; charset=windows-1252"} if fonte == "planalto" else {}))
        yield svc, obras


@pytest.fixture
def fachadas_reais(acervo_real, monkeypatch, proibir_rede):
    from fastapi.testclient import TestClient
    from freoa_verifica import mcp_server as ms
    from freoa_verifica.rest import create_app

    svc, obras = acervo_real
    guardar_data_da_captura(monkeypatch, load_meta()["planalto_lei_6404_1976"]["capturado_em"])
    monkeypatch.setenv("FV_OFFLINE", "1")
    monkeypatch.setenv("FV_HOME", str(svc.home))
    monkeypatch.delenv("FV_API_TOKEN", raising=False)
    monkeypatch.setitem(ms._servicos, str(svc.home), svc)
    app = create_app(home=str(svc.home), token=None)
    for rw in obras.values():
        app.state.verifica.registrar(rw)
    antigos = list(svc.conn.execute("SELECT * FROM work_status"))
    try:
        with TestClient(app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1") as rest:
            yield {"python": svc, "mcp": ms.create_mcp(home=str(svc.home)), "rest": rest,
                   "ctx": {}, "obras": obras}
    finally:
        with svc.conn:
            svc.conn.execute("DELETE FROM work_status")
            for row in antigos:
                svc.conn.execute("INSERT INTO work_status VALUES (?,?,?,?,?,?,?,?)", tuple(row))


def _gravar_situacao(amb, fonte, estado, *, velha=False, efeito=None):
    rw = amb["obras"][fonte]
    situacao.gravar(amb["python"].conn, situacao.WorkStatus(
        rw.work_id, estado, "situação sintética controlada sobre captura real", data_efeito=efeito,
        captura_id=rw.capture_id, sha256=rw.sha256,
        lido_em="2020-01-01T00:00:00Z" if velha else datetime.now().astimezone().isoformat()))


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
def test_dispositivo_riscado_com_nota_real(fachadas_reais, adaptador):
    out = _responder(fachadas_reais, adaptador, "obter_dispositivo", {"citacao": "art. 62, § 3º da Lei 6.404/76"})
    assert out["vigencia"]["status"] == "revogado"
    assert out["vigencia_tipada"] == "revogada"


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
def test_integral_subdispositivo_revogado(fachadas_reais, adaptador):
    out = _responder(fachadas_reais, adaptador, "obter_dispositivo",
                     {"citacao": "art. 62 da Lei 6.404/76", "abrangencia": "integral"})
    assert out["vigencia"]["status"] in BONS
    assert any(s["vigencia"]["status"] == "revogado" for s in out["subdispositivos"])
    assert out["vigencia_tipada"] == "sem_revogacao_registrada"
    assert "subdispositivo_revogado" in out["avisos_vigencia"]
    _sem_tipadas(out["subdispositivos"])


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
@pytest.mark.parametrize("fonte,citacao", [("cvm_normas", h.CITACAO_160_ART1),
                                         ("bcb", "art. 1 da Resolução CMN 4.966/2021")])
@pytest.mark.parametrize("estado,velha,efeito,esperado,aviso", [
    ("vigente_declarada", False, None, "sem_revogacao_registrada", None),
    ("ilegivel", False, None, "nao_informada", None),
    ("vigente_declarada", True, None, "nao_informada", None),
    ("revogada", False, "2999-01-01", "nao_informada", "revogacao_registrada_com_efeito_posterior"),
])
def test_situacao_cadastral_final(fachadas_reais, adaptador, fonte, citacao, estado, velha, efeito, esperado, aviso):
    _gravar_situacao(fachadas_reais, fonte, estado, velha=velha, efeito=efeito)
    for nome in ("obter_dispositivo", "verificar_citacao"):
        out = _responder(fachadas_reais, adaptador, nome, {"citacao": citacao})
        if efeito or esperado == "sem_revogacao_registrada":
            assert _status(nome, out) in BONS
        else:
            assert _status(nome, out) == "unknown"
        assert out["vigencia_tipada"] == esperado
        if aviso:
            assert aviso in out["avisos_vigencia"]
        if nome == "obter_dispositivo" and esperado == "sem_revogacao_registrada":
            assert "avisos_vigencia" not in out
        _invariantes(nome, out)


@pytest.fixture
def capturas():
    """Banco sintético mínimo: só identidade da fonte servida, nunca inferida da URL."""
    with sqlite3.connect(":memory:") as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("CREATE TABLE capture (id TEXT PRIMARY KEY, source_id TEXT)")
        conn.executemany("INSERT INTO capture VALUES (?,?)", [("oficial", "planalto"), ("derivada", "normas_leg")])
        yield conn


def _saida(nome, status, capture="oficial"):
    ev = {"capture_id": capture, "url": "https://www.planalto.gov.br/url-nao-prova-fonte"}
    if nome == "obter_dispositivo":
        return {"vigencia": {"status": status}, "evidencia": ev}
    return {"temporal": {"status": status}, "identity": {"status": "verified", "evidence": [ev]}}


@pytest.mark.parametrize("nome", ["obter_dispositivo", "verificar_citacao"])
@pytest.mark.parametrize("status", STATUS)
@pytest.mark.parametrize("combinado", sorted(TIPADAS))
def test_trava_s8_apos_combinar(capturas, monkeypatch, nome, status, combinado):
    assert hasattr(service, "_vigencia_tipada_na_saida"), "mapeador final ainda não implementado"
    monkeypatch.setattr(service.vigencia, "combinar", lambda evidencias: combinado)
    out = _saida(nome, status)
    service._vigencia_tipada_na_saida(nome, out, capturas)
    esperado = combinado
    if status == "revogado" and combinado not in {"revogada", "conflitante"}:
        esperado = "revogada"
    elif status not in BONS and combinado in {"vigente_segundo_a_fonte", "sem_revogacao_registrada"}:
        esperado = "nao_informada"
    assert out["vigencia_tipada"] == esperado


@pytest.mark.parametrize("nome", ["obter_dispositivo", "verificar_citacao"])
@pytest.mark.parametrize("status,esperado,aviso", [
    ("vigente_na_fonte", "nao_informada", "evidencia_so_em_fonte_derivada"),
    ("verified", "nao_informada", "evidencia_so_em_fonte_derivada"),
    ("revogado", "revogada", "revogacao_so_em_fonte_derivada"),
])
@pytest.mark.parametrize("capture", ["derivada", "captura_indeterminada"])
def test_fonte_servida_derivada_ou_indeterminada(capturas, nome, status, esperado, aviso, capture):
    """B13: mapeamento isolado; não simula uma captura real de normas.leg.br."""
    assert hasattr(service, "_vigencia_tipada_na_saida"), "mapeador final ainda não implementado"
    out = _saida(nome, status, capture)
    service._vigencia_tipada_na_saida(nome, out, capturas)
    assert out["vigencia_tipada"] == esperado
    assert out["avisos_vigencia"] == [aviso]


@pytest.mark.parametrize("nome,chave", [("obter_dispositivo", "vigencia"), ("verificar_citacao", "temporal")])
@pytest.mark.parametrize("valor", [None, {}, {"status": "literal_inventado"}])
def test_presenca_com_null_ou_estado_ausente(capturas, nome, chave, valor):
    assert hasattr(service, "_vigencia_tipada_na_saida"), "mapeador final ainda não implementado"
    out = {chave: copy.deepcopy(valor)}
    service._vigencia_tipada_na_saida(nome, out, capturas)
    assert out == {chave: valor, "vigencia_tipada": "nao_informada"}
    sem_chave = {"status": "indisponivel"}
    service._vigencia_tipada_na_saida(nome, sem_chave, capturas)
    assert sem_chave == {"status": "indisponivel"}


@pytest.mark.parametrize("adaptador", h.ADAPTADORES)
def test_tipada_observa_guarda_historica_real_apos_produtor_positivo(ambiente, monkeypatch, adaptador):
    """Produtor sintético isola a defesa final; a guarda histórica real permanece ativa."""
    produzidos = []

    def produtor_positivo(temporal, ws, data):
        produzidos.append(data)
        return {**temporal, "status": "vigente_na_fonte", "reason_code": "PRODUTOR_SINTETICO_POSITIVO"}

    monkeypatch.setattr(situacao, "aplicar_situacao_dict", produtor_positivo)
    out = _responder(ambiente, adaptador, "verificar_citacao",
                     {"citacao": h.CITACAO_LSA, "data": "2022-08-01"})
    assert produzidos and set(produzidos) == {"2022-08-01"}
    assert out["temporal"]["status"] == "unknown"
    assert out["temporal"]["reason_code"] == "sem_fundamento_do_periodo"
    assert out["vigencia_tipada"] == "nao_informada"
