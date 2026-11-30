"""Ensaio 0098 nas origens oficiais; opt-in, sem persistir corpus no repositório."""

import json
from urllib.parse import urlsplit

import pytest

from freoa_verifica import transport as t
from freoa_verifica.identidade_http import USER_AGENT_IDENTIFICADO

pytestmark = [pytest.mark.navegador_automatizado, pytest.mark.live]


@pytest.mark.parametrize("url", [
    "https://www.planalto.gov.br/ccivil_03/leis/l6404consol.htm",
    "https://portaldalegislacao.presidencia.gov.br/robots.txt",
])
def test_captura_real_brave(tmp_path, url):
    resp = t.capturar_navegador(url, home=tmp_path)
    r = resp.navegador_automatizado
    print(json.dumps(r, ensure_ascii=False, sort_keys=True))
    assert resp.status == 200
    assert resp.body and resp.sha256
    assert r["documentos"] == 1
    assert r["user_agent"].endswith(" " + USER_AGENT_IDENTIFICADO)
    assert "HeadlessChrome/" in r["user_agent"]
    assert r["cabecalhos"] == {"Accept-Language": "pt-BR,pt;q=0.9"}
    assert f"--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE {urlsplit(url).hostname}" in r["argumentos_lancamento"]
    assert "--no-proxy-server" in r["argumentos_lancamento"]
