"""Task 3.2b r2: captura de sonda normas_leg entra no manifesto só por importação offline.

Recibos sintéticos (gerados aqui, só em tmp_path), com a estrutura que o instrumento grava em `--sonda`.
Nenhuma rede.
"""
import hashlib
import json

import pytest

from freoa_verifica.captura import importar_fixture_offline

UA = "freoa-verifica/1.4.0a13 (+https://github.com/rickfreoa/freoa-verifica)"
ROBOTS = b"User-agent: *\nAllow: /\n"
SCRIPT = b"/* script sintetico */ http.get(x)"


def par(tmp_path, url="https://normas.leg.br/robots.txt", corpo=ROBOTS, mime="text/plain", nome="r1_robots.txt"):
    meta = {
        "conector": None, "versao": "1.4.0a13", "url": url, "metodo": "GET", "parametros": None,
        "user_agent": UA, "capturado_em": "2026-12-06T12:03:47.986329+00:00", "sonda": True,
        "fonte_sonda": "normas_leg", "confirmacao_host": "A", "confirmado_por_titular": False,
        "unavailable": False, "motivo": None, "categoria": None, "evidencia": {}, "url_final": url,
        "status": 200, "content_type": mime,
        "cabecalhos": {"content-length": str(len(corpo)), "content-type": mime},
        "sha256": hashlib.sha256(corpo).hexdigest(), "bytes": len(corpo), "arquivo": nome,
    }
    recibo = tmp_path / "recibo.captura.json"
    recibo.write_text(json.dumps(meta, indent=1), encoding="utf-8", newline="")
    arq = tmp_path / nome
    arq.write_bytes(corpo)
    dest = tmp_path / "fixtures"
    dest.mkdir()
    (dest / "FIXTURES.json").write_text("{}", encoding="utf-8")
    return recibo, arq, dest


def test_importa_robots_e_script_sem_rede(tmp_path, monkeypatch):
    monkeypatch.setattr("freoa_verifica.captura.connector_fetch", lambda *a, **k: pytest.fail("rede"))
    r, b, dest = par(tmp_path)
    reg = importar_fixture_offline(r, b, "normas_leg_sonda_robots", dest)
    assert reg.conector == "normas_leg"
    m = json.loads((dest / "FIXTURES.json").read_bytes())
    e = m["normas_leg_sonda_robots"]
    assert e["categoria"] == "captura_real" and e["file"] == "normas_leg/normas_leg_sonda_robots.txt"
    assert e["sha256"] == hashlib.sha256(ROBOTS).hexdigest()
    assert e["importacao_offline"]["recibo_original"]["fonte_sonda"] == "normas_leg"
    assert e["importacao_offline"]["recibo_sha256"] == hashlib.sha256(r.read_bytes()).hexdigest()
    assert m["normas_leg_sonda_robots__captura"]["categoria"] == "metadados_captura"
    assert (dest / e["file"]).read_bytes() == ROBOTS
    # idempotente
    antes = {p: p.read_bytes() for p in dest.rglob("*") if p.is_file()}
    importar_fixture_offline(r, b, "normas_leg_sonda_robots", dest)
    assert antes == {p: p.read_bytes() for p in dest.rglob("*") if p.is_file()}

    d2 = tmp_path / "s"
    d2.mkdir()
    r2, b2, dest2 = par(d2, "https://normas.leg.br/987.9451176cf8cb4e12.js", SCRIPT, "text/javascript", "js_987.bin")
    importar_fixture_offline(r2, b2, "normas_leg_sonda_script_987", dest2)
    m2 = json.loads((dest2 / "FIXTURES.json").read_bytes())
    assert m2["normas_leg_sonda_script_987"]["content_type"] == "text/javascript"


@pytest.mark.parametrize("campo,valor", [
    ("sha256", "0" * 64), ("bytes", 1), ("status", 404), ("metodo", "POST"), ("unavailable", True),
    ("capturado_em", "2026-12-06"), ("url", "https://normas.leg.br/api/public/normas?urn=x"),
    ("url_final", "https://normas.leg.br/outra"), ("content_type", "application/pdf"),
    ("user_agent", "Mozilla/5.0"), ("arquivo", "../fora.txt"), ("fonte_sonda", "lexml"), ("sonda", False),
    ("conector", "normas_leg"), ("confirmado_por_titular", True),
])
def test_recibo_divergente_recusado(tmp_path, campo, valor):
    r, b, dest = par(tmp_path)
    meta = json.loads(r.read_bytes())
    meta[campo] = valor
    r.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises((ValueError, OSError)):
        importar_fixture_offline(r, b, "x_robots", dest)
    assert (dest / "FIXTURES.json").read_text() == "{}"
    assert not (dest / "normas_leg").exists()


def test_host_barrado_recusado(tmp_path):
    r, b, dest = par(tmp_path, url="https://legis.senado.leg.br/robots.txt")
    with pytest.raises(ValueError):
        importar_fixture_offline(r, b, "x_robots", dest)


def test_corpo_editado_recusado_e_reimportacao_nao_oculta_corrupcao(tmp_path):
    r, b, dest = par(tmp_path)
    b.write_bytes(ROBOTS + b"X")
    with pytest.raises(ValueError, match="recibo_corpo_divergente"):
        importar_fixture_offline(r, b, "x_robots", dest)
    b.write_bytes(ROBOTS)
    importar_fixture_offline(r, b, "x_robots", dest)
    (dest / "normas_leg" / "x_robots.txt").write_bytes(b"adulterado")
    with pytest.raises(ValueError, match="fixture_existente_divergente"):
        importar_fixture_offline(r, b, "x_robots", dest)


def test_corpo_fora_do_recibo_recusado(tmp_path):
    r, b, dest = par(tmp_path)
    outro = tmp_path / "outro.txt"
    outro.write_bytes(ROBOTS)
    with pytest.raises(ValueError, match="corpo_fora_do_recibo"):
        importar_fixture_offline(r, outro, "x_robots", dest)
