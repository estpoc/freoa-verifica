"""Issue #160: `obter_registro` com `run_id` que não é codificável em UTF-8 (substituto isolado).

O valor chegava sem conferência à consulta SQL e levantava `UnicodeEncodeError`. Agora responde pelo caminho de
registro inválido, com motivo próprio, sem devolver o valor bruto.
"""

from __future__ import annotations

import json

import pytest

from freoa_verifica.service import Verifica

MOTIVO = "IDENTIFICADOR_NAO_CODIFICAVEL"


@pytest.mark.parametrize("run_id", ["\ud800", "\ud800abc", "abc\udfff"])
def test_run_id_com_substituto_isolado_responde_registro_invalido_sem_valor_bruto(tmp_path, run_id):
    with Verifica(home=tmp_path) as svc:
        resp = svc.obter_registro(run_id)
    assert resp["status"] == "encontrada"
    assert resp["integridade"] == {"algoritmo": "hmac-sha256", "confere": False, "motivo": MOTIVO}
    assert resp["ferramenta"] is None and resp["estado"] is None and resp["evidencias"] is None
    corpo = json.dumps(resp, ensure_ascii=False).encode("utf-8")  # não levanta
    assert corpo
    assert not any(0xD800 <= ord(c) <= 0xDFFF for c in json.dumps(resp, ensure_ascii=False))
    assert resp["run_id"] != run_id
    assert resp["run_id"] == ascii(run_id)


def test_run_id_valido_inexistente_responde_como_antes(tmp_path):
    with Verifica(home=tmp_path) as svc:
        assert svc.obter_registro("nao-existe-ç") == {"status": "inexistente", "run_id": "nao-existe-ç"}
