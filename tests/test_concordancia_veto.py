"""Veto offline: capturas reais; mutações sintéticas apenas em memória.

Gerador guardar: altera um nó do hasPart para isolar texto/estado, sem editar
capturas do manifesto nem usar seu parser para gerar o texto de cotejo.
"""
import json

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.cotejo import _guardar
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from freoa_verifica.verify import verificar, _result_to_json
from tests._camara_util import resposta
from tests.fixture_util import load_fixture, load_meta, guardar_data_da_captura


@pytest.fixture(autouse=True)
def sem_rede(monkeypatch):
    from freoa_verifica import transport

    def proibido(*args, **kwargs):
        pytest.fail("rede na verificação")

    monkeypatch.setattr(transport, "fetch", proibido)


def tentar_desligar_veto(svc, monkeypatch):
    monkeypatch.setenv("FV_CONCORDANCIA", "0")
    monkeypatch.setenv("FV_COTEJO_VETO", "0")
    # Configuração local de aquisição: chaves extras não podem atenuar o cotejo
    # offline, mesmo que tornem a configuração inválida para adquirir documentos.
    (svc.home / "navegador-0098.json").write_text(
        json.dumps({"planalto": False, "concordancia": False, "cotejo_veto": False}) + "\n",
        encoding="utf-8")


@pytest.mark.parametrize("fachada", ["python", "citacao", "obter", "texto"])
@pytest.mark.parametrize("condicao", ["envelhecida", "vide", "hoje"])
def test_texto_independe_do_temporal(ambiente, fachada, condicao, monkeypatch):
    from datetime import timedelta
    from freoa_verifica import temporal
    from freoa_verifica.parsers.model import Annotation
    svc, rw, path, cite, _ = ambiente
    if condicao == "envelhecida":
        monkeypatch.setattr(temporal, "_CAPTURE_MAX_AGE", timedelta(days=30))
    elif condicao == "vide":
        rw.document.provision(path).redactions[-1].annotations.append(
            Annotation(kind="vide", raw="Vide regra pendente"))
    kw = {"data": temporal.today_sp().isoformat()} if condicao == "hoje" else {}
    def executar():
        if fachada == "texto":
            out = svc.verificar_texto(cite + ': "' + rw.document.current_text(path) + '"', **kw)
            return next(i["verificacao"] for i in out["citacoes"] if i["caminho"] == path)
        return chamar(ambiente, fachada, **kw)
    base = executar()
    guardar(ambiente, "diverge_texto")
    tentar_desligar_veto(svc, monkeypatch)
    out = executar()
    dim = out if fachada == "obter" else out["text"]
    assert (dim["status"], dim["reason_code"]) == ("unknown", "divergencia_entre_fontes")
    temporal_key = "vigencia" if fachada == "obter" else "temporal"
    assert out[temporal_key] == base[temporal_key]
    assert out["concordancia"]["vetos"] == ["texto"]


@pytest.mark.parametrize("fachada", ["python", "citacao", "obter"])
@pytest.mark.parametrize("mutacao", [False, True])
def test_artigo_coteja_caput(ambiente, fachada, mutacao, monkeypatch):
    svc, rw, _, _, n = ambiente
    artigo = "art4" if n == 14195 else "art1"
    env = (svc, rw, artigo, f"art. {artigo[3:]} da Lei {n}/{rw.work_key.year}", n)
    guardar((svc, rw, artigo + ".caput", "", n), "diverge_texto" if mutacao else "concorda")
    tentar_desligar_veto(svc, monkeypatch)
    out = chamar(env, fachada)
    if n == 14195 or mutacao:
        dim = out if fachada == "obter" else out["text"]
        assert (dim["status"], dim["reason_code"]) == ("unknown", "divergencia_entre_fontes")
    assert artigo + ".caput" in [c["caminho"] for c in out["concordancia"]["caminhos_cotejados"]]
    if not mutacao:
        assert out["concordancia"]["cotejo_sha256"] == load_meta()[f"normas_leg_meta_lei{n}"]["sha256"]


def test_integral_propaga_veto_de_filho(ambiente):
    svc, rw, path, _, _ = ambiente
    guardar(ambiente, "diverge_texto")
    out = svc.obter_dispositivo(work_id=rw.work_id, caminho=path.split(".")[0], abrangencia="integral")
    assert (out["status"], out["reason_code"]) == ("unknown", "divergencia_entre_fontes")
    assert path in out["concordancia"]["subdispositivos_com_veto"]


def test_rede_de_seguranca_nao_comparavel():
    from freoa_verifica.verify import aplicar_veto_concordancia
    out = {"text": {"status": "verified", "reason_code": "TEXTO_OK"}}
    aplicar_veto_concordancia(out, {"estado": "nao_comparavel", "motivo": "principal_nao_comparavel",
                                  "candidato_vigente_com_texto": True, "vetos": []})
    assert out["text"] == {"status": "unknown", "reason_code": "cotejo_nao_executado"}


@pytest.fixture(params=[(14195, 2021, "art4.par3", "§ 3º do art. 4º"),
                        (14430, 2022, "art1.inc1", "inciso I do art. 1º")])
def ambiente(request, tmp_path, monkeypatch):
    n, ano, path, ref = request.param
    monkeypatch.setenv("FV_HOME", str(tmp_path))
    monkeypatch.setenv("FV_OFFLINE", "1")
    entry = load_meta()[f"planalto_lei_{n}_{ano}"]
    guardar_data_da_captura(monkeypatch, entry["capturado_em"])
    body = load_fixture(f"planalto_lei_{n}_{ano}")
    svc = Verifica(home=tmp_path)
    rw = svc.indexar_obra(source_id="planalto", work_key=WorkKey("federal", "lei", str(n), ano),
                          document=parse_planalto(body), body=body, url=entry["url"],
                          fetched_at=entry["capturado_em"], content_type="text/html; charset=windows-1252")
    yield svc, rw, path, f"{ref} da Lei {n}/{ano}", n
    svc.close()


def guardar(env, estado="concorda", status="ok"):
    svc, rw, path, _, n = env
    original = load_fixture(f"normas_leg_meta_lei{n}")
    payload = json.loads(original)
    from freoa_verifica.lexml_ids import lexml_para_caminho

    def visitar(node):
        if isinstance(node, list):
            for item in node:
                visitar(item)
        elif isinstance(node, dict):
            ident = node.get("legislationIdentifier", "")
            if "!" in ident:
                try:
                    alvo = lexml_para_caminho(ident.split("!")[1]) == path
                except ValueError:
                    alvo = False
                if alvo:
                    vs = node.get("workExample", [])
                    vs = vs if isinstance(vs, list) else [vs]
                    if estado == "diverge_estado":
                        node["workExample"] = [{"legislationType": "Repeal_Version"}]
                    elif estado == "diverge_texto":
                        for v in vs:
                            if v.get("text"):
                                v["text"] += " 9"
                    elif estado == "nao_comparavel":
                        node["workExample"] = []
            visitar(node.get("hasPart", []))
    visitar(payload)
    body = original if estado == "concorda" else json.dumps(payload, ensure_ascii=False).encode()
    resp = resposta("https://normas.leg.br/api/public/normas", body, mime="application/json")
    _guardar(svc.conn, rw.work_key, {"resposta": resp, "status": status,
             "urn_pedida": payload["legislationIdentifier"], "urn_fonte": payload["legislationIdentifier"]}, svc.home)
    return resp.sha256


def chamar(env, fachada, **kw):
    svc, rw, path, cite, _ = env
    texto = rw.document.provision(path).redactions[-1].text
    if fachada == "python":
        return _result_to_json(verificar(cite, trecho=texto, repo=svc.conn,
                                        resolver=svc._resolver, persistir=False, **kw))
    if fachada == "citacao":
        return svc.verificar_citacao(cite, trecho=texto, **kw)
    return svc.obter_dispositivo(citacao=cite, **kw)


@pytest.mark.parametrize("fachada", ["python", "citacao", "obter"])
@pytest.mark.parametrize("estado", ["concorda", "diverge_texto", "diverge_estado", "ausente", "nao_comparavel"])
def test_veto_em_todas_as_fachadas(ambiente, fachada, estado):
    base = chamar(ambiente, fachada)
    sha = guardar(ambiente, estado) if estado != "ausente" else None
    out = chamar(ambiente, fachada)
    assert out.get("concordancia", {}).get("estado") == estado
    assert out["concordancia"]["independencia_editorial"] == "nao_provada"
    assert out["concordancia"]["cotejo_sha256"] == sha
    if estado == "diverge_texto":
        dim = out if fachada == "obter" else out["text"]
        assert (dim["status"], dim["reason_code"]) == ("unknown", "divergencia_entre_fontes")
    elif estado == "diverge_estado":
        dim = out["vigencia" if fachada == "obter" else "temporal"]
        assert (dim["status"], dim["reason_code"]) == ("unknown", "estado_divergente_entre_fontes")
        if fachada != "python":
            assert out["vigencia_tipada"] == "nao_informada"
    else:
        for key in ("texto", "vigencia") if fachada == "obter" else ("identity", "text", "temporal", "support"):
            assert out[key] == base[key]
    if fachada == "obter":
        assert out["texto"] == base["texto"]


@pytest.mark.parametrize("fachada", ["python", "citacao", "obter"])
def test_data_explicita_nao_coteja(ambiente, fachada, monkeypatch):
    # Redação histórica distinta: data isolada não é mais uma dispensa (N10).
    from dataclasses import replace
    from freoa_verifica.parsers.model import Redaction
    _, rw, path, _, _ = ambiente
    prov = rw.document.provision(path)
    historica = Redaction("Redação histórica sintética", True, 999)
    prov.redactions.insert(0, historica)
    selecionar = __import__("freoa_verifica.verify", fromlist=["temporal_select"]).temporal_select
    def historico(*args, **kwargs):
        return replace(selecionar(*args, **kwargs), redaction_id="r999")
    monkeypatch.setattr("freoa_verifica.verify.temporal_select", historico)
    guardar(ambiente, "diverge_texto")
    out = chamar(ambiente, fachada, data="2026-10-17")
    assert out.get("concordancia", {}).get("estado") == "nao_comparavel"
    assert out["concordancia"]["motivo"] == "versao_historica_fora_do_cotejo"


@pytest.mark.parametrize("status", ["sem_haspart", "ausente_na_fonte", "identidade_divergente", "resposta_inesperada"])
def test_status_nao_ok_nao_e_concordancia(ambiente, status):
    guardar(ambiente, status=status)
    assert chamar(ambiente, "python").get("concordancia", {}).get("estado") == "ausente"


@pytest.mark.parametrize("fachada", ["python", "citacao", "obter"])
def test_duas_evidencias_e_sem_rede(ambiente, fachada, monkeypatch):
    svc, rw, path, _, _ = ambiente
    sha = guardar(ambiente, "diverge_texto")
    from freoa_verifica import transport
    def proibido(*args, **kwargs):
        pytest.fail("rede na verificação")
    monkeypatch.setattr(transport, "fetch", proibido)
    monkeypatch.setenv("FV_CONCORDANCIA", "0")
    monkeypatch.setenv("FV_COTEJO_VETO", "0")
    out = chamar(ambiente, fachada)
    ev = out["concordancia"]["evidencias"]
    assert ev[0]["texto"] == rw.document.current_text(path)
    assert ev[0]["sha256"] == rw.sha256 and ev[0]["capturado_em"] == rw.fetched_at
    assert ev[1]["texto"].endswith(" 9") and ev[1]["sha256"] == sha
    assert ev[1]["capturado_em"] and "sem valor oficial" in ev[1]["atribuicao"]["texto"]
    assert "CC BY 4.0" in ev[1]["atribuicao"]["texto"]


def test_api_sem_repo_nao_desliga_veto(ambiente):
    svc, rw, path, cite, _ = ambiente
    guardar(ambiente, "diverge_texto")
    r = verificar(cite, trecho=rw.document.current_text(path), resolver=svc._resolver, persistir=False)
    assert (r.text.status, r.text.reason_code) == ("unknown", "divergencia_entre_fontes")


@pytest.mark.parametrize("estado,dimensao,motivo", [
    ("diverge_texto", "text", "divergencia_entre_fontes"),
    ("diverge_estado", "temporal", "estado_divergente_entre_fontes"),
])
@pytest.mark.parametrize("entrada", ["obter", "citacao", "resolver"])
def test_api_sem_repo_preserva_veto_apos_reabertura(ambiente, estado, dimensao, motivo, entrada):
    svc, rw, path, cite, _ = ambiente
    sha = guardar(ambiente, estado)
    texto = rw.document.current_text(path)
    outro = Verifica(home=svc.home)
    try:
        if entrada == "obter":
            assert outro.obter_dispositivo(citacao=cite)["concordancia"]["estado"] == estado
        elif entrada == "citacao":
            assert outro.verificar_citacao(cite, trecho=texto)["concordancia"]["estado"] == estado
        else:
            outro._resolver.add(outro._rebuild_from_db(rw.work_key))
        out = _result_to_json(verificar(cite, trecho=texto, resolver=outro._resolver, persistir=False))
        assert (out[dimensao]["status"], out[dimensao]["reason_code"]) == ("unknown", motivo)
        assert out["concordancia"]["estado"] == estado
        assert out["concordancia"]["cotejo_sha256"] == sha
    finally:
        outro.close()


def test_ultima_ok_sem_fallback_e_blob_corrompido(ambiente):
    from freoa_verifica.store import blobs
    svc, _, _, _, _ = ambiente
    guardar(ambiente)
    sha = guardar(ambiente, "diverge_texto")
    guardar(ambiente, status="resposta_inesperada")
    assert chamar(ambiente, "python")["text"]["reason_code"] == "divergencia_entre_fontes"
    blobs.blob_path(sha, svc.home).write_bytes(b"corrompido")
    for fachada in ("python", "citacao", "obter"):
        out = chamar(ambiente, fachada)
        dim = out if fachada == "obter" else out["text"]
        assert (dim["status"], dim["reason_code"]) == ("unknown", "cotejo_indisponivel")


def test_texto_integral_e_verificar_texto(ambiente):
    svc, rw, path, cite, _ = ambiente
    guardar(ambiente, "diverge_texto")
    out = svc.obter_dispositivo(work_id=rw.work_id, caminho=path.split(".")[0], abrangencia="integral")
    filho = next(i for i in out["subdispositivos"] if i["caminho"] == path)
    assert filho["status"] == "unknown" and filho["concordancia"]["estado"] == "diverge_texto"
    out = svc.verificar_texto(cite + ': "' + rw.document.current_text(path) + '"')
    item = next(i for i in out["citacoes"] if i["caminho"] == path)
    assert item["text"]["status"] == "unknown"
    assert item["verificacao"]["concordancia"]["estado"] == "diverge_texto"


def test_versao_original_nao_coteja(ambiente):
    base = chamar(ambiente, "obter", versao="publicacao_original")
    guardar(ambiente, "diverge_texto")
    out = chamar(ambiente, "obter", versao="publicacao_original")
    assert out["concordancia"]["motivo"] == "principal_nao_comparavel"
    assert out["status"] == base["status"] == "indisponivel"
    assert out["motivo"] == base["motivo"] == "versao_nao_capturada"
    assert out.get("reason_code") == base.get("reason_code")
    assert out.get("texto") == base.get("texto") is None
    assert ("texto" in out) == ("texto" in base)
    assert out["concordancia"]["vetos"] == []


@pytest.mark.parametrize("versao", ["vigente", "publicacao_original"])
@pytest.mark.parametrize("data_explicita", [False, True])
@pytest.mark.parametrize("selecao", ["ausente", "ambigua"])
def test_ausencia_de_redacao_nao_usa_excecao_historica(ambiente, versao, data_explicita, selecao):
    from freoa_verifica import temporal
    from freoa_verifica.verify import recibo_concordancia, aplicar_veto_concordancia
    svc, rw, path, _, _ = ambiente
    guardar(ambiente)
    red = None
    if selecao == "ambigua":
        prov = rw.document.provision(path)
        red = prov.current_redaction()
        prov.ambiguous = True
    recibo = recibo_concordancia(
        rw, path, {"status": "unknown"}, conn=svc.conn, versao=versao, redacao=red,
        data=temporal.today_sp().isoformat() if data_explicita else None)
    # Pré-condição futura sintética: saída conclusiva sem seleção inequívoca.
    out = {"text": {"status": "verified", "reason_code": "base"},
           "temporal": {"status": "unknown", "reason_code": "base"}}
    aplicar_veto_concordancia(out, recibo)
    assert out["text"] == {"status": "unknown", "reason_code": "cotejo_nao_executado"}
    assert out["temporal"] == {"status": "unknown", "reason_code": "base"}
    assert recibo["motivo"] == "principal_nao_comparavel"


@pytest.mark.parametrize("base", ["verified", "vigente_na_fonte", "divergent", "not_found", "unavailable",
                                 "unknown", "not_assessed", "ambiguous"])
@pytest.mark.parametrize("estado", ["concorda", "ausente", "nao_comparavel", "diverge_texto", "diverge_estado"])
def test_monotonia_todas_as_dimensoes(base, estado):
    from freoa_verifica.verify import aplicar_veto_concordancia
    out = {k: {"status": base, "reason_code": "base", "evidence": []}
           for k in ("identity", "text", "temporal", "support")}
    aplicar_veto_concordancia(out, {"estado": estado, "motivo": None})
    for k in ("identity", "text", "temporal", "support"):
        alvo = k == {"diverge_texto": "text", "diverge_estado": "temporal"}.get(estado)
        expected = "unknown" if alvo and base in {"verified", "vigente_na_fonte", "divergent"} else base
        assert out[k]["status"] == expected
        if expected == base:
            assert out[k]["reason_code"] == "base"


@pytest.mark.parametrize("bloqueio", ["quarentena", "ambigua", "identidade", "leitura"])
def test_recusas_anteriores_preservadas(ambiente, bloqueio):
    from freoa_verifica.parsers.model import Issue
    svc, rw, path, _, _ = ambiente
    if bloqueio == "quarentena":
        rw.quarantined = True
    elif bloqueio == "ambigua":
        rw.document.provision(path).ambiguous = True
    elif bloqueio == "identidade":
        rw.document.title = "LEI Nº 1, DE 1 DE JANEIRO DE 2000"
    else:
        rw.document.issues.append(Issue(code="UNCERTAIN_CONTINUATION", detail="sintético", path=path))
    base = chamar(ambiente, "python")
    guardar(ambiente)
    out = chamar(ambiente, "python")
    assert base["identity"]["status"] != "verified"
    for k in ("identity", "text", "temporal", "support"):
        assert out[k] == base[k]


def test_estado_revogado_apurado_pelo_servico(ambiente):
    from freoa_verifica.verify import recibo_concordancia
    from freoa_verifica.situacao import REVOGADO_NA_FONTE
    svc, rw, path, _, _ = ambiente
    guardar(ambiente)
    out = recibo_concordancia(rw, path, {"status": "divergent", "reason_code": REVOGADO_NA_FONTE},
                             conn=svc.conn, home=svc.home)
    assert out["estado"] == "diverge_estado"


@pytest.mark.parametrize("adaptador", ["mcp", "rest", "cli"])
@pytest.mark.parametrize("ferramenta", ["verificar_citacao", "obter_dispositivo", "verificar_texto"])
def test_veto_nos_adaptadores_publicos(ambiente, adaptador, ferramenta, monkeypatch, capsys):
    svc, rw, path, cite, _ = ambiente
    guardar(ambiente, "diverge_texto")
    args = {"citacao": cite}
    if ferramenta == "verificar_citacao":
        args["trecho"] = rw.document.current_text(path)
    elif ferramenta == "verificar_texto":
        args = {"texto": cite + ': "' + rw.document.current_text(path) + '"'}
    if adaptador == "mcp":
        from freoa_verifica import mcp_server
        from tests.contrato.harness import chamar_mcp
        monkeypatch.setitem(mcp_server._servicos, str(svc.home), svc)
        out = chamar_mcp(mcp_server.create_mcp(home=str(svc.home)), ferramenta, args)
    elif adaptador == "rest":
        from fastapi.testclient import TestClient
        from freoa_verifica.rest import create_app
        from tests.contrato.harness import chamar_rest
        app = create_app(home=str(svc.home), token=None)
        with TestClient(app, client=("127.0.0.1", 50000), base_url="http://127.0.0.1") as client:
            out = chamar_rest(client, ferramenta, args)
    else:
        from freoa_verifica.cli import main
        cmd = ["verifica" if ferramenta == "verificar_citacao" else "lei", cite, "--json"]
        if ferramenta == "verificar_texto":
            import io
            import sys
            monkeypatch.setattr(sys, "stdin", io.StringIO(args["texto"]))
            cmd = ["verifica-texto", "-", "--json"]
        if "trecho" in args:
            cmd.extend(["--trecho", args["trecho"]])
        with pytest.raises(SystemExit):
            main(cmd)
        out = json.loads(capsys.readouterr().out)
    if ferramenta == "verificar_texto":
        out = next(i["verificacao"] for i in out["citacoes"] if i["caminho"] == path)
    assert out["concordancia"]["estado"] == "diverge_texto"
    dim = out if ferramenta == "obter_dispositivo" else out["text"]
    assert (dim["status"], dim["reason_code"]) == ("unknown", "divergencia_entre_fontes")


def test_recibo_integral_conserva_veto(ambiente):
    svc, _, _, _, _ = ambiente
    svc.registro = "integral"
    guardar(ambiente, "diverge_texto")
    for fachada in ("citacao", "obter"):
        out = chamar(ambiente, fachada)
        registro = svc.conn.execute("SELECT result_json FROM run WHERE id=?", (out["run_id"],)).fetchone()
        assert json.loads(registro[0])["concordancia"] == out["concordancia"]


def test_banco_em_memoria_sem_cotejo_preserva_ausencia(ambiente):
    from dataclasses import replace
    from freoa_verifica.store.db import connect
    from freoa_verifica.verify import recibo_concordancia
    _, rw, path, _, _ = ambiente
    conn = connect(":memory:")
    try:
        out = recibo_concordancia(replace(rw, acervo_home=None), path,
                                 {"status": "vigente_na_fonte"}, conn=conn)
        assert out["estado"] == "ausente" and out["motivo"] is None
    finally:
        conn.close()


@pytest.mark.parametrize("apurado,cotejo_estado,esperado", [
    ("revogado", "concorda", ["temporal"]),
    ("unknown", "diverge_estado", ["temporal"]),
    ("revogado", "diverge_estado", []),
    ("revogado", "diverge_texto", ["texto", "temporal"]),
])
def test_texto_e_estado_comparados_separadamente(ambiente, apurado, cotejo_estado, esperado):
    from freoa_verifica.verify import recibo_concordancia, aplicar_veto_concordancia
    svc, rw, path, _, _ = ambiente
    guardar(ambiente, cotejo_estado)
    recibo = recibo_concordancia(rw, path, {"status": apurado, "reason_code": "base"}, conn=svc.conn)
    assert recibo["vetos"] == esperado
    if not esperado:
        assert recibo["estado"] == "concorda"
    out = {"text": {"status": "verified", "reason_code": "base"},
           "temporal": {"status": apurado, "reason_code": "base"}}
    aplicar_veto_concordancia(out, recibo)
    if apurado == "unknown":
        assert out["temporal"] == {"status": "unknown", "reason_code": "base"}
    elif "temporal" in esperado:
        assert out["temporal"]["reason_code"] == "estado_divergente_entre_fontes"
    else:
        assert out["temporal"]["status"] == apurado


@pytest.mark.parametrize("versao", ["vigente", "publicacao_original"])
@pytest.mark.parametrize("historica", [False, True])
def test_identidade_do_objeto_redacao_define_comparabilidade(ambiente, versao, historica):
    from dataclasses import replace
    from freoa_verifica.verify import recibo_concordancia
    svc, rw, path, _, _ = ambiente
    guardar(ambiente, "diverge_texto")
    red = rw.document.provision(path).redactions[-1]
    # Mesmo texto, mas outro objeto: impede atalho por igualdade textual.
    out = recibo_concordancia(rw, path, {"status": "vigente_na_fonte"}, conn=svc.conn,
                             redacao=replace(red) if historica else red, versao=versao, data="2026-12-13")
    if historica:
        assert out["motivo"] == "versao_historica_fora_do_cotejo"
        assert out["vetos"] == []
    else:
        assert out["estado"] == "diverge_texto"
        assert out["vetos"] == ["texto"]


@pytest.mark.parametrize("base", ["verified", "vigente_na_fonte", "revogado", "nao_existia", "divergent", "encontrada",
                                  "unknown", "ambiguous", "unavailable", "not_found", "not_assessed",
                                  "ambigua", "indisponivel", "inexistente", "formato_invalido",
                                  "nao_encontrada", "requer_conferencia", "futuro_conclusivo"])
@pytest.mark.parametrize("vetos", [[], ["texto"], ["temporal"], ["texto", "temporal"]])
@pytest.mark.parametrize("estado", ["concorda", "ausente", "nao_comparavel", "diverge_texto", "diverge_estado"])
@pytest.mark.parametrize("obtencao", [False, True])
def test_monotonia_por_complemento(base, vetos, estado, obtencao):
    from freoa_verifica.verify import aplicar_veto_concordancia
    recusas = {"unknown", "ambiguous", "unavailable", "not_found", "not_assessed",
               "ambigua", "indisponivel", "inexistente", "formato_invalido", "nao_encontrada", "requer_conferencia"}
    out = ({"status": base, "reason_code": "base", "vigencia": {"status": base, "reason_code": "base"}}
           if obtencao else {k: {"status": base, "reason_code": "base"} for k in ("text", "temporal")})
    aplicar_veto_concordancia(out, {"estado": estado, "motivo": None, "vetos": vetos}, obtencao=obtencao)
    efetivos = set(vetos) | ({"texto"} if estado == "diverge_texto" else
                            {"temporal"} if estado == "diverge_estado" else set())
    for nome, veto in (("text", "texto"), ("temporal", "temporal")):
        dim = (out if nome == "text" else out["vigencia"]) if obtencao else out[nome]
        if veto in efetivos and base not in recusas:
            assert dim["status"] == "unknown"
            assert dim["reason_code"] == ("divergencia_entre_fontes" if veto == "texto" else "estado_divergente_entre_fontes")
        else:
            assert (dim["status"], dim["reason_code"]) == (base, "base")


def test_varredura_caminhos_e_condicoes_temporais(ambiente, monkeypatch, record_property):
    from collections import Counter
    from datetime import timedelta
    from freoa_verifica import temporal
    from freoa_verifica.parsers.model import Annotation
    from freoa_verifica.service import _caminho_para_texto
    from freoa_verifica.verify import recibo_concordancia
    svc, rw, _, _, n = ambiente
    guardar(ambiente)
    from freoa_verifica.concordancia import ler_haspart
    payload = json.loads(load_fixture(f"normas_leg_meta_lei{n}"))
    leitura = ler_haspart(payload, urn_esperada=payload["legislationIdentifier"])
    caminhos = [p for p in rw.document.provisions if p.redactions]
    amostra = {p.path for p in caminhos if "." not in p.path}
    amostra.update(p.path for p in caminhos[:40])
    assert len(amostra) >= 40
    vetos = {}
    janela = temporal._CAPTURE_MAX_AGE
    for condicao in ("fresca", "envelhecida", "vide"):
        monkeypatch.setattr(temporal, "_CAPTURE_MAX_AGE", timedelta(days=30) if condicao == "envelhecida" else janela)
        adicionadas = []
        if condicao == "vide":
            for p in caminhos:
                for r in p.redactions:
                    a = Annotation("vide", "Vide regra pendente")
                    r.annotations.append(a)
                    adicionadas.append((r, a))
        contagens = Counter()
        vetos[condicao] = set()
        for p in caminhos:
            candidatos = [p.path] + ([p.path + ".caput"] if "." not in p.path else [])
            candidato_com_texto = any(
                d.estado == "vigente" and bool(d.texto and d.texto.strip())
                for caminho in candidatos if (d := leitura.dispositivos.get(caminho)) is not None)
            cite = f"{_caminho_para_texto(p.path)} da Lei {n}/{rw.work_key.year}"
            texto = p.redactions[-1].text
            out = _result_to_json(verificar(cite, trecho=texto, resolver=svc._resolver, persistir=False))
            assert out["citation"]["path"] == p.path
            recibo = out.get("concordancia", {})
            contagens[recibo.get("estado", "sem_recibo")] += 1
            if "texto" in recibo.get("vetos", []):
                vetos[condicao].add(p.path)
            respostas = [out]
            if p.path in amostra:
                respostas.extend([svc.verificar_citacao(cite, trecho=texto),
                                  svc.obter_dispositivo(work_id=rw.work_id, caminho=p.path)])
            for r in respostas:
                dim = r.get("text", r)
                c = r.get("concordancia", {})
                if dim.get("status") in {"verified", "encontrada"}:
                    assert c.get("estado") == "concorda" or not c.get("candidato_vigente_com_texto"), (p.path, r)
                    assert c.get("estado") == "concorda" or not candidato_com_texto, (p.path, r)
        for r, a in adicionadas:
            r.annotations.remove(a)
        record_property(f"{n}_{condicao}", dict(contagens))
    assert vetos["fresca"] == vetos["envelhecida"] == vetos["vide"]
    # Insumo Porta L: todos os caminhos mapeados, inclusive recusas prévias.
    contagens = Counter(recibo_concordancia(rw, p.path, {"status": "unknown"}, conn=svc.conn)["estado"] for p in caminhos)
    record_property(f"porta_l_{n}", dict(contagens))


def test_artigo_concordante_preserva_base(ambiente):
    svc, rw, _, _, n = ambiente
    artigo = "art8" if n == 14195 else "art1"
    env = svc, rw, artigo, f"art. {artigo[3:]} da Lei {n}/{rw.work_key.year}", n
    bases = [chamar(env, f) for f in ("python", "citacao", "obter")]
    guardar(env)
    for f, base in zip(("python", "citacao", "obter"), bases):
        out = chamar(env, f)
        assert out.get("concordancia", {}).get("estado") == "concorda", (f, out)
        if f == "obter":
            assert out["status"] == base["status"] == "encontrada"
        else:
            assert out["text"] == base["text"]
    integral = svc.obter_dispositivo(work_id=rw.work_id, caminho="art15" if n == 14195 else "art1",
                                    abrangencia="integral")
    assert integral["status"] == "encontrada"
    assert integral["concordancia"]["subdispositivos_com_veto"] == []
    assert len(integral["subdispositivos"]) == (5 if n == 14195 else 3)


def test_estado_final_do_servico_tambem_e_cotejado(ambiente, monkeypatch):
    from freoa_verifica import situacao
    guardar(ambiente)
    aplicar = situacao.aplicar_situacao_dict
    def revogacao(*args, **kwargs):
        return {**aplicar(*args, **kwargs), "status": "divergent", "reason_code": situacao.REVOGADO_NA_FONTE}
    monkeypatch.setattr(situacao, "aplicar_situacao_dict", revogacao)
    out = chamar(ambiente, "citacao")
    assert out["temporal"]["status"] == "unknown"
    assert out["temporal"]["reason_code"] == "estado_divergente_entre_fontes"
    assert out["concordancia"]["vetos"] == ["temporal"]


def test_integral_conserva_motivo_de_falha_do_cotejo(ambiente, monkeypatch):
    svc, rw, path, _, _ = ambiente
    # Saída sintética em memória: recusa prévia do filho conserva seu motivo;
    # a indisponibilidade adicional deve chegar ao pai pelo recibo.
    def filho(*args):
        return {"status": "unknown", "reason_code": "recusa_anterior", "texto": "Texto da captura",
                "concordancia": {"estado": "nao_comparavel", "motivo": "cotejo_indisponivel", "vetos": []}}
    monkeypatch.setattr(svc, "_resposta_dispositivo", filho)
    out = {"status": "encontrada", "texto": "Cabeça da captura", "concordancia": {"estado": "concorda"}}
    svc._anexar_subdispositivos(out, rw, path.split(".")[0], None)
    assert out["status"] == "unknown"
    assert out["reason_code"] == "cotejo_indisponivel"
    assert path in out["concordancia"]["subdispositivos_com_veto"]


@pytest.mark.parametrize("fachada", ["python", "citacao", "texto"])
@pytest.mark.parametrize("condicao", ["fresca", "envelhecida", "vide", "hoje"])
def test_descendente_usado_no_diagnostico_tambem_e_cotejado(ambiente, fachada, condicao, monkeypatch):
    from datetime import timedelta
    from freoa_verifica import temporal
    from freoa_verifica.parsers.model import Annotation
    svc, rw, _, _, n = ambiente
    pai = "art15" if n == 14195 else "art1"
    filho = next(p for p in rw.document.provisions if p.path.startswith(pai + "."))
    texto = filho.current_text()
    cite = f"art. {pai[3:]} da Lei {n}/{rw.work_key.year}"
    if condicao == "envelhecida":
        monkeypatch.setattr(temporal, "_CAPTURE_MAX_AGE", timedelta(days=30))
    elif condicao == "vide":
        for caminho in (pai, filho.path):
            rw.document.provision(caminho).redactions[-1].annotations.append(
                Annotation(kind="vide", raw="Vide regra pendente"))
    kw = {"data": temporal.today_sp().isoformat()} if condicao == "hoje" else {}
    def executar():
        if fachada == "python":
            return _result_to_json(verificar(cite, trecho=texto, resolver=svc._resolver, persistir=False, **kw))
        if fachada == "texto":
            out = svc.verificar_texto(cite + ': "' + texto + '"', **kw)
            return next(i["verificacao"] for i in out["citacoes"] if i["caminho"] == pai)
        return svc.verificar_citacao(cite, trecho=texto, **kw)
    base = executar()
    assert base["text"]["reason_code"] == "TRECHO_EM_OUTRO_DISPOSITIVO"
    assert base["text"]["evidence"][-1]["path"] == filho.path
    guardar((svc, rw, filho.path, cite, n), "diverge_texto")
    out = executar()
    assert out["text"]["status"] == "unknown"
    assert out["text"]["reason_code"] == "divergencia_entre_fontes"
    assert filho.path in [c["caminho"] for c in out["concordancia"]["caminhos_cotejados"]]
    assert out["concordancia"]["vetos"] == ["texto"]
