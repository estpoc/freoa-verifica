"""0148: par oficial imutável; mutações somente em tmp_path, sem rede."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from freoa_verifica.captura import capturar, importar_fixture_offline
from freoa_verifica.connectors.base import Unavailable

CHAVE = "planalto_cf_1988_compilada_0098"
ORIGEM = Path(__file__).parent / "fixtures" / "planalto"


@pytest.fixture(scope="module")
def par_real():
    registro = ORIGEM / f"{CHAVE}.captura.json"
    reg = json.loads(registro.read_text("utf-8"))
    assert reg["importacao_offline"]["recibo_sha256"] == "d551d50f5318cac290c040dd7891d33e2c29bc4d039af27d0e9eb2b56aeecdcc"
    meta = reg["importacao_offline"]["recibo_original"]
    body = (ORIGEM / f"{CHAVE}.html").read_bytes()
    assert hashlib.sha256(body).hexdigest() == meta["sha256"] == reg["sha256"]
    return meta, body


def importar(tmp_path, meta, body):
    tmp_path.mkdir(exist_ok=True)
    destino = tmp_path / "fixtures"
    destino.mkdir(exist_ok=True)
    manifesto = destino / "FIXTURES.json"
    if not manifesto.exists():
        manifesto.write_text("{}\n", encoding="utf-8")
    recibo = tmp_path / "entrada.json"
    corpo = tmp_path / meta["arquivo"]
    recibo.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    corpo.write_bytes(body)
    return importar_fixture_offline(recibo, corpo, CHAVE, tmp_path / "fixtures")


def test_importa_real_e_repete_sem_reescrever(tmp_path, par_real):
    meta, body = par_real
    reg = importar(tmp_path, meta, body)
    assert reg.conector == "planalto"
    assert reg.sha256 == hashlib.sha256(body).hexdigest() == meta["navegador_automatizado"]["sha256"]
    manifesto = tmp_path / "fixtures/FIXTURES.json"
    antes = manifesto.read_bytes()
    assert importar(tmp_path, meta, body).meta() == reg.meta()
    assert manifesto.read_bytes() == antes
    entradas = json.loads(antes)
    assert entradas[CHAVE]["categoria"] == "captura_real"
    assert entradas[CHAVE + "__captura"]["categoria"] == "metadados_captura"


@pytest.mark.parametrize("caso", ["corpo", "hash", "url", "query", "classico", "robots", "ua_headless",
                                      "ua_projeto", "cookie", "extra", "fuso"])
def test_recusa_adulteracao(tmp_path, par_real, caso):
    original, body = par_real
    meta = copy.deepcopy(original)
    if caso == "corpo":
        body += b"x"
    elif caso == "hash":
        meta["sha256"] = "0" * 64
    elif caso in {"url", "query", "classico"}:
        meta["url"] = {"url": "https://www.planalto.gov.br/ccivil_03/leis/l6404consol.htm",
                       "query": meta["url"] + "?x=1",
                       "classico": meta["url"].replace("www.planalto", "planalto")}[caso]
    elif caso == "robots":
        del meta["navegador_automatizado"]["robots"]
    elif caso.startswith("ua_"):
        alvo = "HeadlessChrome/" if caso == "ua_headless" else "freoa-verifica/"
        meta["navegador_automatizado"]["user_agent"] = meta["navegador_automatizado"]["user_agent"].replace(alvo, "outro/")
    elif caso == "cookie":
        meta["cabecalhos"]["Set-Cookie"] = "sintetico"
    elif caso == "extra":
        meta["extra"] = True
    else:
        meta["capturado_em"] = "2026-12-16T03:40:21"
    motivo = "recibo_corpo_divergente" if caso in {"corpo", "hash"} else ".+"
    with pytest.raises(ValueError, match=motivo):
        importar(tmp_path, meta, body)


def test_repeticao_divergente(tmp_path, par_real):
    original, body = par_real
    importar(tmp_path, original, body)
    meta = copy.deepcopy(original)
    body += b" "
    meta["sha256"] = meta["navegador_automatizado"]["sha256"] = hashlib.sha256(body).hexdigest()
    meta["bytes"] = len(body)
    with pytest.raises(ValueError, match="fixture_existente_divergente"):
        importar(tmp_path, meta, body)


def test_importacao_nao_habilita_captura(tmp_path, par_real):
    meta, body = par_real
    importar(tmp_path, meta, body)
    with pytest.raises(Unavailable, match="acervo_legado_sem_nova_captura"):
        capturar("planalto", url=meta["url"], destino=tmp_path / "captura", sonda=False)
