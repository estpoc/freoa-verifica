"""Regressão: a captura canônica de um ato não pode ser escolhida pela ordenação de BLOB do SQLite.

O SQLite ordena BLOB depois de todo TEXT; em `ORDER BY fetched_at DESC` uma captura antiga com `fetched_at` em bytes
passaria à frente da mais nova e seria a canônica do ato. Dois caminhos, ponta a ponta pelo serviço, sem rede:
(a) `save_capture`, o escritor normal, recusa o recibo fora de texto (decisão 0112, item 8; `test_recibo_tipos.py`
cobre a recusa em si, aqui só a consequência na verificação); (b) linha legada já gravada com `fetched_at` em BLOB,
anterior ao item 8. Dados sintéticos.

Os casos de (b) com a data antiga falham na `main` e ficam marcados `xfail(strict=True)` até a correção: a citação com
a data antiga sai `verified` em `sem_conteudo` (registro gravado, MAC válido) e quebra a serialização em `completo`.
Os testes só fixam o invariante (data antiga nunca confirma, nenhuma resposta leva bytes, nada levanta), não o
código de motivo nem a forma da correção."""
from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from freoa_verifica.parsers.planalto import parse_planalto
from freoa_verifica.service import Verifica
from tests.test_0091_cf_entrega import KEY

URL = "https://example.invalid/l9999.htm"
ANTIGA, NOVA = "2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00"
# Duas capturas do mesmo ato com data de assinatura divergente no cabeçalho (a antiga leu 1º de janeiro; a nova, 2 de
# fevereiro). A citação com a data antiga só confere com a captura antiga.
DATA_ANTIGA = "art. 1º da Lei nº 9.999, de 1 de janeiro de 2000"
DATA_NOVA = "art. 1º da Lei nº 9.999, de 2 de fevereiro de 2000"
TRECHO = "Fica instituido o teste sintetico."
POLITICAS = ["sem_conteudo", "completo", "somente_leitura"]


@pytest.fixture(autouse=True)
def _ambiente(monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    monkeypatch.delenv("FV_READ_ONLY", raising=False)


def _html(dia: str) -> bytes:
    return (f"<html><head><title>Lei 9.999</title></head><body><p>LEI Nº 9.999, DE {dia.upper()} DE 2000</p>"
            f'<p>Dispõe sobre testes.</p><font face="Arial"><p>Art. 1º {TRECHO}</p></font></body></html>').encode()


def _indexar(svc, dia: str, fetched_at, work_date: str):
    html = _html(dia)
    doc = parse_planalto(html, base_url=URL)
    return svc.indexar_obra(source_id="planalto", work_key=KEY, document=doc, body=html, url=URL,
                            label="Lei 9.999/2000", fetched_at=fetched_at, work_date=work_date,
                            content_type="text/html; charset=utf-8")


def _duas_capturas(home) -> dict[str, str]:
    """Grava a antiga e a nova pelo escritor normal; devolve {fetched_at: id}."""
    with Verifica(home=home) as svc:
        _indexar(svc, "1º de janeiro", ANTIGA, "2000-01-01")
        _indexar(svc, "2 de fevereiro", NOVA, "2000-02-02")
        return {r["fetched_at"]: r["id"] for r in svc.conn.execute("SELECT id, fetched_at FROM capture")}


def _legado_em_blob(home) -> None:
    """Simula banco gravado antes do item 8: a captura antiga passa a ter `fetched_at` em BLOB, por SQL direto."""
    with Verifica(home=home) as svc:
        gatilho = svc.conn.execute("SELECT sql FROM sqlite_master WHERE name='capture_no_update'").fetchone()[0]
        svc.conn.execute("DROP TRIGGER capture_no_update")
        try:
            svc.conn.execute("UPDATE capture SET fetched_at=CAST(fetched_at AS BLOB) WHERE fetched_at=?", (ANTIGA,))
        finally:  # o gatilho volta mesmo se o UPDATE falhar
            svc.conn.execute(gatilho)
            svc.conn.commit()
        tipos = {r["t"] for r in svc.conn.execute("SELECT typeof(fetched_at) t FROM capture")}
        assert tipos == {"blob", "text"}


def _verificar(home, monkeypatch, politica: str, citacao: str) -> dict:
    if politica == "somente_leitura":
        monkeypatch.setenv("FV_READ_ONLY", "1")
    else:
        monkeypatch.delenv("FV_READ_ONLY", raising=False)
    with Verifica(home=home, registro=None if politica == "somente_leitura" else politica) as svc:
        out = svc.verificar_citacao(citacao, trecho=TRECHO)
    json.dumps(out)  # a resposta serializa: bytes na evidência quebrava o registro `completo`
    return out


def _capturas_citadas(out: dict) -> set[str]:
    return {e["capture_id"] for dim in ("identity", "text", "temporal") for e in out[dim].get("evidence", [])}


def _tipos_das_evidencias(out: dict) -> set[type]:
    return {type(e["fetched_at"]) for dim in ("identity", "text", "temporal") for e in out[dim].get("evidence", [])}


# --- controle positivo: os dois recibos em texto -----------------------------------------------------------------

@pytest.mark.parametrize("politica", POLITICAS)
def test_controle_recibos_em_texto_a_mais_nova_e_canonica(tmp_path, monkeypatch, politica):
    ids = _duas_capturas(tmp_path)
    antiga = _verificar(tmp_path, monkeypatch, politica, DATA_ANTIGA)
    assert antiga["identity"]["status"] == "not_found" and antiga["identity"]["reason_code"] == "IDENTIDADE_DIVERGENTE"
    assert antiga["text"]["status"] != "verified" and not _capturas_citadas(antiga)
    nova = _verificar(tmp_path, monkeypatch, politica, DATA_NOVA)
    assert nova["identity"]["status"] == "verified" and nova["text"]["status"] == "verified"
    assert _capturas_citadas(nova) == {ids[NOVA]}


# --- (a) escritor normal: o recibo em bytes é recusado, a citação com a data antiga nunca confirma ----------------

@pytest.mark.parametrize("politica", POLITICAS)
def test_save_capture_recusa_fetched_at_em_bytes_e_a_data_antiga_nao_confirma(tmp_path, monkeypatch, politica):
    with Verifica(home=tmp_path) as svc:
        nova = _indexar(svc, "2 de fevereiro", NOVA, "2000-02-02")
        with pytest.raises(ValueError, match="RECIBO_TIPO_INVALIDO:fetched_at"):
            _indexar(svc, "1º de janeiro", ANTIGA.encode(), "2000-01-01")
        linhas = svc.conn.execute("SELECT id, typeof(fetched_at) t FROM capture").fetchall()
        assert [(r["id"], r["t"]) for r in linhas] == [(nova.capture_id, "text")]
    antiga = _verificar(tmp_path, monkeypatch, politica, DATA_ANTIGA)
    assert antiga["identity"]["status"] != "verified" and antiga["text"]["status"] != "verified"
    assert not _capturas_citadas(antiga)
    atual = _verificar(tmp_path, monkeypatch, politica, DATA_NOVA)
    assert atual["text"]["status"] == "verified" and _capturas_citadas(atual) == {nova.capture_id}


# --- (b) linha legada em BLOB, gravada antes do item 8 ----------------------------------------------------------------

MOTIVO = "decisão 0112, item 8: captura legada com fetched_at em BLOB decide a canônica (correção pendente)"
LEGADO = pytest.mark.xfail(strict=True, reason=MOTIVO)


class _VerificacaoLegada(AssertionError):
    """Falha da verificação sobre a linha legada; só ela é coberta pelo xfail do caso somente leitura."""


def _sem_bytes(out: dict) -> None:
    assert "b'" not in json.dumps(out) and bytes not in _tipos_das_evidencias(out)


def _data_antiga_nao_confirma(out: dict) -> None:
    _sem_bytes(out)
    assert all(out[dim]["status"] != "verified" for dim in ("identity", "text", "temporal"))
    assert "b'" not in json.dumps(out)


@LEGADO
@pytest.mark.parametrize("politica", POLITICAS)
def test_legado_blob_a_data_antiga_nao_confirma_nem_vaza(tmp_path, monkeypatch, politica):
    _duas_capturas(tmp_path)
    _legado_em_blob(tmp_path)
    _data_antiga_nao_confirma(_verificar(tmp_path, monkeypatch, politica, DATA_ANTIGA))


@LEGADO
def test_legado_blob_acervo_ate_nao_leva_bytes(tmp_path):
    _duas_capturas(tmp_path)
    _legado_em_blob(tmp_path)
    with Verifica(home=tmp_path) as svc:
        assert "b'" not in str(svc._acervo_ate_planalto())


# O xfail cobre só o resultado da verificação (`raises=_VerificacaoLegada`); a contagem de `run` é checada sempre e,
# se houver escrita em modo somente leitura, falha de verdade.
@pytest.mark.xfail(strict=True, raises=_VerificacaoLegada, reason=MOTIVO)
def test_legado_blob_somente_leitura_nao_grava(tmp_path, monkeypatch):
    _duas_capturas(tmp_path)
    _legado_em_blob(tmp_path)
    antes = sqlite3.connect(tmp_path / "verifica.sqlite3").execute("SELECT COUNT(*) FROM run").fetchone()[0]
    erro = None
    try:
        _data_antiga_nao_confirma(_verificar(tmp_path, monkeypatch, "somente_leitura", DATA_ANTIGA))
    except Exception as exc:  # a verificação falha enquanto a correção não chega; a contagem abaixo ainda roda
        erro = exc
    depois = sqlite3.connect(tmp_path / "verifica.sqlite3").execute("SELECT COUNT(*) FROM run").fetchone()[0]
    assert depois == antes
    if erro is not None:
        raise _VerificacaoLegada(str(erro)) from erro


# --- cenário do relato: ato do Senado só com identificação (sem texto de artigo), citação da lei com a data ----------

LEI_ANTIGA = "Lei nº 9.999, de 1 de janeiro de 2000"
LEI_NOVA = "Lei nº 9.999, de 2 de janeiro de 2000"


def _indexar_senado(svc, dia: int, fetched_at: str):
    from freoa_verifica.connectors.senado import SenadoConnector
    from freoa_verifica.transport import Response
    url = "https://legis.senado.leg.br/dadosabertos/legislacao/9999"
    corpo = json.dumps({"documento": [{"identificacao": {
        "numero": "9999", "tipo": "LEI", "dataassinatura": f"0{dia}/01/2000"}}]}).encode()
    resp = Response(url, url, 200, {}, corpo, hashlib.sha256(corpo).hexdigest(), fetched_at, [], "application/json")
    return svc.indexar_obra(source_id="senado", work_key=KEY, document=SenadoConnector().parse(resp), body=corpo,
                            resposta=resp)


def _duas_do_senado(home) -> dict[str, str]:
    with Verifica(home=home) as svc:
        _indexar_senado(svc, 1, ANTIGA)
        _indexar_senado(svc, 2, NOVA)
        return {r["fetched_at"]: r["id"] for r in svc.conn.execute("SELECT id, fetched_at FROM capture")}


def _lei(home, monkeypatch, politica: str, citacao: str) -> dict:
    if politica == "somente_leitura":
        monkeypatch.setenv("FV_READ_ONLY", "1")
    else:
        monkeypatch.delenv("FV_READ_ONLY", raising=False)
    with Verifica(home=home, registro=None if politica == "somente_leitura" else politica) as svc:
        out = svc.verificar_citacao(citacao)
    json.dumps(out)
    return out


@pytest.mark.parametrize("politica", POLITICAS)
def test_senado_controle_recibos_em_texto(tmp_path, monkeypatch, politica):
    ids = _duas_do_senado(tmp_path)
    antiga = _lei(tmp_path, monkeypatch, politica, LEI_ANTIGA)
    assert antiga["identity"]["status"] == "not_found" and antiga["identity"]["reason_code"] == "IDENTIDADE_DIVERGENTE"
    nova = _lei(tmp_path, monkeypatch, politica, LEI_NOVA)
    assert nova["identity"]["status"] == "verified" and _capturas_citadas(nova) == {ids[NOVA]}


@LEGADO
@pytest.mark.parametrize("politica", POLITICAS)
def test_senado_legado_blob_a_data_antiga_nao_confirma_nem_vaza(tmp_path, monkeypatch, politica):
    """Cenário do relato: em `sem_conteudo` a data antiga saía `verified`, com registro e MAC válidos."""
    _duas_do_senado(tmp_path)
    _legado_em_blob(tmp_path)
    _data_antiga_nao_confirma(_lei(tmp_path, monkeypatch, politica, LEI_ANTIGA))
