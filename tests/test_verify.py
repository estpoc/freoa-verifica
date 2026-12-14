"""Verificação ponta a ponta — LSA e RCVM 160; mutantes críticos."""

from __future__ import annotations

import json

import pytest

from freoa_verifica.aliases import WorkKey
from freoa_verifica.parsers.cvm_docx import parse_cvm_docx
from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.store.db import connect
from freoa_verifica.verify import MemoryResolver, populate_from_parsed, verificar
from tests.fixture_util import load_fixture, load_meta

LSA_KEY = WorkKey("federal", "lei", "6404", 1976)
RCVM160_KEY = WorkKey("cvm", "resolucao", "160", 2022)
WORK_DATE_LSA = "1976-12-15"
WORK_DATE_RCVM160 = "2022-07-13"


@pytest.mark.parametrize("apelidos", [False, True])
@pytest.mark.parametrize("padding", ["", "  "])
@pytest.mark.parametrize("persistir", [False, True])
def test_r2_lista_eca_nao_verifica_texto_so_do_primeiro(tmp_path, apelidos, padding, persistir):
    from hashlib import sha256

    from freoa_verifica.verify import ResolvedWork

    # Sintética, gerada aqui em memória para isolar a guarda de confiança;
    # não representa captura oficial nem prova o conteúdo real do ECA.
    body = (
        b'<html><head><title>Lei 8.069/1990</title></head><body>'
        b'<p>LEI 8.069, DE 13 DE JULHO DE 1990</p>'
        b'<p>Art. 3. Texto sintetico primeiro.</p><p>Art. 4. Texto sintetico segundo.</p></body></html>'
    )
    document = parse_planalto(body)
    assert {p.path for p in document.provisions} >= {'art3', 'art4'}
    resolver = MemoryResolver()
    resolver.add(ResolvedWork(
        work_id='sintetica-eca', work_key=WorkKey('federal', 'lei', '8069', 1990),
        document=document, work_date='1990-07-13', capture_id='sintetica',
        sha256=sha256(body).hexdigest(), url='https://www.planalto.gov.br/sintetica',
        fetched_at='2026-12-01T00:00:00Z', quarantined=False,
    ))
    trecho = document.provision('art3').current_text()
    control = verificar('art. 3º da Lei nº 8.069/1990', trecho=trecho, resolver=resolver, persistir=False)
    assert control.identity.status == 'verified', control.identity
    assert control.text.status == 'verified'
    conn = connect(tmp_path / 'r2.sqlite3')
    try:
        result = verificar(
            f'{padding}arts. 3º e 4º da Lei nº 8.069/1990{padding}', trecho=trecho,
            resolver=resolver, repo=conn, persistir=persistir, apelidos_novos=apelidos,
        )
        assert result.identity.status == 'unknown'
        assert result.identity.reason_code == 'ASSOCIACAO_REQUER_CONFERENCIA'
        assert result.text.status == 'not_assessed'
        if persistir:
            saved = json.loads(conn.execute('SELECT result_json FROM run WHERE id=?', (result.run_id,)).fetchone()[0])
            assert saved['identity']['status'] == 'unknown'
            assert saved['text']['status'] == 'not_assessed'
        else:
            assert result.run_id is None
    finally:
        conn.close()


@pytest.mark.parametrize("dispositivo", [
    "art. 62, inciso I e II, alínea a",
    "art. 109, inciso iI",
    "art. 109, iI",
    "art. 109, lXxViIi",
    "art. 100, I, C, alínea a",
    "art. 137, III, C, alínea a",
    "art. 188, I, C, alínea a",
    "art. 206, I, C, alínea a",
])
@pytest.mark.parametrize("persistir", [False, True])
def test_residuo_d5_r2_nao_confirma_com_captura_real(env, dispositivo, persistir):
    conn, resolver, _, _ = env
    result = verificar(
        f"{dispositivo}, da Lei 6.404/1976", repo=conn,
        resolver=resolver, persistir=persistir,
    )
    assert result.identity.status != "verified"
    assert result.identity.reason_code == "ASSOCIACAO_REQUER_CONFERENCIA"
    assert result.text.status == "not_assessed"
    assert result.temporal.status == "unknown"
    if persistir:
        row = conn.execute("SELECT result_json FROM run WHERE id=?", (result.run_id,)).fetchone()
        saved = json.loads(row[0])
        assert saved["identity"]["status"] == "unknown"
        assert saved["text"]["status"] == "not_assessed"
        assert saved["temporal"]["status"] == "unknown"
    else:
        assert result.run_id is None


@pytest.mark.parametrize("dispositivo", [
    "art. 62, inciso I, alínea a", "art. 109, inciso II",
])
def test_controle_d5_r2_confirma_dispositivo_com_captura_real(env, dispositivo):
    _, resolver, _, _ = env
    result = verificar(
        f"{dispositivo}, da Lei 6.404/1976", resolver=resolver, persistir=False,
    )
    assert result.identity.status == "verified"
    assert result.identity.reason_code == "OBRA_E_CAMINHO_OK"


@pytest.mark.parametrize('persistir', [False, True])
def test_r5_prosa_sem_atomo_preserva_confronto(env, persistir):
    conn, resolver, _, _ = env
    simple = 'art. 109, inciso II, da Lei 6.404/1976'
    a = verificar(simple, resolver=resolver, repo=conn, persistir=persistir)
    b = verificar('zebra ' + simple, resolver=resolver, repo=conn, persistir=persistir)
    assert a.identity == b.identity
    assert a.text == b.text
    assert a.temporal == b.temporal


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "fv"
    home.mkdir()
    monkeypatch.setenv("FV_HOME", str(home))
    conn = connect(home / "verifica.sqlite3")
    resolver = MemoryResolver()
    meta = load_meta()

    # LSA
    body_lsa = load_fixture("planalto_lei_6404_1976")
    doc_lsa = parse_planalto(
        body_lsa,
        base_url="https://www.planalto.gov.br/ccivil_03/leis/",
    )
    entry = meta["planalto_lei_6404_1976"]
    rw_lsa = populate_from_parsed(
        conn,
        source_id="planalto",
        work_key=LSA_KEY,
        document=doc_lsa,
        body=body_lsa,
        url=entry["url"],
        fetched_at=entry.get("capturado_em"),
        work_date=WORK_DATE_LSA,
        label="Lei nº 6.404/1976",
        # cp1252 sem declaração nos bytes; a indexação exige a decisão de interpretação (0066).
        content_type="text/html; charset=windows-1252",
    )
    resolver.add(rw_lsa)

    # RCVM 160
    body_160 = load_fixture("cvm_resol_160_consolid_docx")
    doc_160 = parse_cvm_docx(body_160)
    entry160 = meta["cvm_resol_160_consolid_docx"]
    rw_160 = populate_from_parsed(
        conn,
        source_id="cvm",
        work_key=RCVM160_KEY,
        document=doc_160,
        body=body_160,
        url=entry160["url"],
        fetched_at=entry160.get("capturado_em"),
        work_date=WORK_DATE_RCVM160,
        label="Resolução CVM nº 160/2022",
    )
    # também sob year=0 para citações sem ano
    resolver.add(
        type(rw_160)(
            **{
                **rw_160.__dict__,
                "work_key": WorkKey("cvm", "resolucao", "160", 0),
            }
        )
    )
    resolver.add(rw_160)

    yield conn, resolver, doc_lsa, doc_160
    conn.close()


def test_positivo_art254a_literal(env):
    conn, resolver, doc_lsa, _ = env
    trecho = doc_lsa.current_text("art254-A")
    assert trecho
    # Prefixo em fronteira lexical (item 7: não cortar no meio da palavra)
    cut = trecho[:180]
    trecho = cut.rsplit(" ", 1)[0] if " " in cut else cut
    res = verificar(
        "art. 254-A da Lei 6.404/76",
        trecho=trecho,
        data=None,
        modo="literal",
        repo=conn,
        resolver=resolver,
    )
    assert res.identity.status == "verified"
    assert res.text.status == "verified"
    assert res.support.status == "not_assessed"
    assert res.run_id is not None


def test_mutante_digito(env):
    conn, resolver, doc_lsa, _ = env
    trecho = doc_lsa.current_text("art254-A")
    assert trecho
    # Mutação no prefixo enviado: "80%"→"70%" se houver; senão troca letra por dígito
    sample = trecho[:240]
    if "companhia" in sample:
        mut = sample.replace("companhia", "companh1a", 1)
    else:
        mut = sample.replace("alienação", "alienaçã0", 1)
    assert mut != sample
    res = verificar(
        "art. 254-A da Lei 6.404/76",
        trecho=mut,
        repo=conn,
        resolver=resolver,
    )
    assert res.text.status != "verified"


def test_mutante_nao(env):
    conn, resolver, doc_lsa, _ = env
    trecho = doc_lsa.current_text("art254-A")
    assert trecho
    assert "poder" in trecho.lower()
    # Inserção de negação no trecho comparado
    anchor = "somente poder"
    idx = trecho.lower().find(anchor)
    assert idx >= 0
    # preserva capitalização original ao inserir "não "
    mut = trecho[: idx + len("somente ")] + "não " + trecho[idx + len("somente ") :]
    res = verificar(
        "art. 254-A da Lei 6.404/76",
        trecho=mut[:240],
        repo=conn,
        resolver=resolver,
    )
    assert res.text.status != "verified"


def test_mutante_suspensiva_resolutiva(env):
    conn, resolver, doc_lsa, _ = env
    trecho = doc_lsa.current_text("art254-A")
    assert trecho and "suspensiva" in trecho
    mut = trecho.replace("suspensiva ou resolutiva", "resolutiva", 1)
    res = verificar(
        "art. 254-A da Lei 6.404/76",
        trecho=mut[:240],
        repo=conn,
        resolver=resolver,
    )
    assert res.text.status != "verified"


def test_mutante_outro_paragrafo(env):
    conn, resolver, doc_lsa, _ = env
    par1 = doc_lsa.current_text("art254-A.par1")
    if par1 is None:
        # fallback: outro dispositivo da mesma obra
        par1 = doc_lsa.current_text("art116")
    assert par1
    res = verificar(
        "art. 254-A da Lei 6.404/76",
        trecho=par1[:200],
        repo=conn,
        resolver=resolver,
    )
    assert res.text.status != "verified"
    assert res.text.status in ("divergent", "not_found")


def test_mutante_redacao_riscada_data_atual(env):
    conn, resolver, _, doc_160 = env
    prov = doc_160.provision("art2.inc16")
    struck = next(r for r in prov.redactions if r.struck)
    res = verificar(
        "art. 2º, XVI, da Resolução CVM nº 160",
        trecho=struck.text,
        data="2023-01-01",  # vigente ≠ riscada em data histórica
        repo=conn,
        resolver=resolver,
    )
    assert res.text.status == "unknown"
    assert res.text.reason_code == "sem_fundamento_do_periodo"
    assert res.correspondencia_textual is not None
    assert res.correspondencia_textual["resultado"] == "coincide"
    assert res.correspondencia_textual["riscada"] is True

    # na data atual sem `data`, o texto riscado continua divergente
    res_atual = verificar(
        "art. 2º, XVI, da Resolução CVM nº 160",
        trecho=struck.text,
        repo=conn,
        resolver=resolver,
    )
    assert res_atual.text.status == "divergent"
    assert res_atual.text.reason_code in (
        "TRECHO_DE_OUTRA_REDACAO",
        "TEXTO_DIVERGENTE",
        "TEXTO_PARCIAL",
    )


def test_mutante_caminho_inexistente(env):
    conn, resolver, _, _ = env
    res = verificar(
        "art. 254-Z da Lei 6.404/76",
        trecho="qualquer",
        repo=conn,
        resolver=resolver,
    )
    assert res.identity.status == "not_found"
    assert res.text.status != "verified"


def test_mutante_obra_inexistente(env):
    conn, resolver, _, _ = env
    res = verificar(
        "art. 1º da Lei 99.999/2099",
        trecho="qualquer",
        repo=conn,
        resolver=resolver,
    )
    assert res.identity.status == "not_found"
    assert res.text.status != "verified"


def test_rcvm160_temporal_causal(env):
    conn, resolver, _, doc_160 = env
    prov = doc_160.provision("art2.inc16")
    struck = next(r for r in prov.redactions if r.struck)
    current = next(r for r in prov.redactions if not r.struck)
    # C2: obra CVM sem situação lida seria `ilegivel`; aqui a página do ato declara vigente.
    from freoa_verifica import situacao
    from freoa_verifica.aliases import WorkKey
    rw160 = resolver.resolve(WorkKey("cvm", "resolucao", "160", 2022))
    situacao.gravar(conn, situacao.WorkStatus(rw160.work_id, "vigente_declarada"))

    r1 = verificar(
        "art. 2º, XVI da RCVM 160",
        trecho=struck.text,
        data="2022-08-01",
        repo=conn,
        resolver=resolver,
    )
    r2 = verificar(
        "art. 2º, XVI da RCVM 160",
        trecho=current.text,
        data="2023-01-01",
        repo=conn,
        resolver=resolver,
    )
    # Decisão 0075: em data histórica sem fundamento documental do período,
    # text e temporal são unknown com sem_fundamento_do_periodo.
    assert r1.text.status == "unknown"
    assert r1.text.reason_code == "sem_fundamento_do_periodo"
    assert r1.correspondencia_textual == {
        "resultado": "coincide",
        "redaction_id": "r0",
        "riscada": True,
        "origem": "rasura_compilada",
    }
    assert r1.temporal.status == "unknown"
    assert r1.temporal.reason_code == "sem_fundamento_do_periodo"

    assert r2.text.status == "unknown"
    assert r2.text.reason_code == "sem_fundamento_do_periodo"
    assert r2.correspondencia_textual == {
        "resultado": "coincide",
        "redaction_id": "r1",
        "riscada": False,
        "origem": "redacao_atual",
    }
    assert r2.temporal.status == "unknown"

    # IL.0-R, C2: nenhum caminho aceita fundamento temporal (ver tests/test_il0r.py).

    # trocar datas → texto deixa de verified
    bad = verificar(
        "art. 2º, XVI da RCVM 160",
        trecho=struck.text,
        data="2023-01-01",
        repo=conn,
        resolver=resolver,
    )
    assert bad.text.status != "verified"
