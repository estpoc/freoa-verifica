"""`resolve` do TCU por número e ano (decisão XXXX-unicidade-do-julgado, item 6): todas as correspondências, candidato só
quando há uma, varredura no limite é indisponibilidade. Itens sintéticos; nenhum dado real."""
from __future__ import annotations

import pytest

from freoa_verifica.connectors import tcu as tcu_mod
from freoa_verifica.connectors.base import Unavailable
from freoa_verifica.connectors.tcu import TcuConnector


def _item(num, ano, colegiado, seq):
    return {"key": f"ACORDAO-COMPLETO-{seq}", "numeroAcordao": num, "anoAcordao": ano, "dataSessao": f"01/02/{ano}",
            "colegiado": colegiado, "titulo": f"Acórdão {num}/{ano}", "urlAcordao": f"https://example.invalid/{seq}"}


def _conector(monkeypatch, itens):
    con = TcuConnector.__new__(TcuConnector)
    paginas = []

    def page(*, inicio, quantidade):
        paginas.append(inicio)
        return itens[inicio:inicio + quantidade]
    monkeypatch.setattr(con, "_page", page, raising=False)
    return con, paginas


def test_numero_e_ano_com_dois_colegiados_nao_escolhe_o_primeiro(monkeypatch):
    con, _ = _conector(monkeypatch, [_item("123", "2020", "Plenário", 1), _item("123", "2020", "Primeira Câmara", 2)])
    assert con.resolve("123/2020") is None
    assert [c.key for c in con.ultimos_acertos] == ["ACORDAO-COMPLETO-1", "ACORDAO-COMPLETO-2"]


def test_correspondencia_unica_alem_dos_200_primeiros_itens(monkeypatch):
    itens = [_item(str(1000 + i), "2019", "Plenário", i) for i in range(250)] + [_item("123", "2020", "Plenário", 999)]
    con, paginas = _conector(monkeypatch, itens)
    cand = con.resolve("123/2020")
    assert cand is not None and cand.key == "ACORDAO-COMPLETO-999"
    assert len(con.ultimos_acertos) == 1 and max(paginas) >= 200


def test_varredura_que_atinge_o_limite_e_indisponibilidade(monkeypatch):
    itens = [_item(str(5000 + i), "2019", "Plenário", i) for i in range(tcu_mod.MAX_SCAN + 50)]
    con, _ = _conector(monkeypatch, itens)
    with pytest.raises(Unavailable) as exc:
        con.resolve("123/2020")
    assert exc.value.reason == "tcu_resolucao_incompleta_limite_de_varredura"


def test_lista_esgotada_sem_correspondencia_devolve_none(monkeypatch):
    con, _ = _conector(monkeypatch, [_item("7", "2020", "Plenário", 1)])
    assert con.resolve("123/2020") is None and con.ultimos_acertos == []
