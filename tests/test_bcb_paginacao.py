"""BCB: paginação conferida contra o total da fonte e `NormasVinculadas` como WorkKey.

Respostas sintéticas geradas no próprio teste (rotuladas: gerador = `_servir`, propósito = exercitar a soma das
páginas contra `TotalRows`); a ficha real usada em `NormasVinculadas` é `bcb_res_cmn_4966.json`. Sem rede.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from freoa_verifica.aliases import WorkKey
from freoa_verifica.connectors import bcb
from freoa_verifica.parsers.bcb_json import normas_vinculadas_bcb
from freoa_verifica.transport import Response

FIXTURES = Path(__file__).parent / "fixtures"


def _resp(url: str, corpo: bytes) -> Response:
    agora = datetime.now(timezone.utc).isoformat()
    return Response(url, url, 200, {}, corpo, hashlib.sha256(corpo).hexdigest(), agora, [], "application/json")


def _linha(n, tipo: str = "Resolução BCB") -> dict:
    """`n` inteiro (Resolução BCB) ou `(n, tipo)`; listItemId = número, como identidade da linha."""
    if isinstance(n, tuple):
        n, tipo = n
    return {"title": f"{tipo} {n}", "TipodoNormativoOWSCHCS": tipo, "listItemId": str(n),
            "NumeroOWSNMBR": f"{n}.00000000000", "RevogadoOWSBOOL": "0"}


def _servir(monkeypatch, total, paginas: dict[int, list]) -> list[int]:
    """`paginas` mapeia startrow → números devolvidos; startrow ausente = página vazia.

    `total` inteiro, ou dicionário startrow → `TotalRows` anunciado naquela página (total variável).
    """
    pedidos: list[int] = []

    def fake(url, **kw):
        startrow = int(parse_qs(urlparse(url).query)["startrow"][0])
        pedidos.append(startrow)
        linhas = [_linha(n) for n in paginas.get(startrow, [])]
        anunciado = total[startrow] if isinstance(total, dict) else total
        return _resp(url, json.dumps({"TotalRows": anunciado, "Rows": linhas}).encode())

    monkeypatch.setattr(bcb, "connector_fetch", fake)
    return pedidos


def _todas(**kw):
    return bcb.BcbConnector().search_paginado("", tipo="Resolução BCB", limite=2, **kw)


def test_soma_das_paginas_igual_ao_total_nao_e_parcial(monkeypatch):
    pedidos = _servir(monkeypatch, 4, {0: [1, 2], 2: [3, 4]})
    out = _todas()
    assert [c.metadata["numero"] for c in out] == ["1", "2", "3", "4"]
    assert out.parcial_motivo is None and out.parcial_motivo is None
    assert pedidos == [0, 2]


def test_soma_diferente_do_total_e_parcial(monkeypatch):
    # total 4, mas a segunda página traz 3 linhas: a soma (5) não fecha com o total
    _servir(monkeypatch, 4, {0: [1, 2], 2: [3, 4, 5]})
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "soma_divergente"


def test_pagina_curta_antes_do_total_e_parcial_por_soma(monkeypatch):
    # total 5; a segunda página vem curta (1 < limite) e a fonte não entrega mais nada
    _servir(monkeypatch, 5, {0: [1, 2], 2: [3]})
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "soma_divergente"
    assert len(out) == 3


def test_pagina_vazia_antes_do_total_e_parcial_com_truncamento(monkeypatch):
    pedidos = _servir(monkeypatch, 5, {0: [1, 2], 2: [3, 4]})  # startrow 4 vazio
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "truncamento"
    assert [c.metadata["numero"] for c in out] == ["1", "2", "3", "4"]
    assert pedidos == [0, 2, 4]


def test_primeira_pagina_vazia_com_total_positivo_continua_indisponivel(monkeypatch):
    import pytest

    from freoa_verifica.connectors.base import Unavailable

    _servir(monkeypatch, 3, {})
    with pytest.raises(Unavailable) as exc:
        _todas()
    assert exc.value.reason == "resposta_invalida"


def test_teto_de_paginas_nao_vira_completo(monkeypatch):
    _servir(monkeypatch, 100, {i: [i + 1, i + 2] for i in range(0, 100, 2)})
    out = bcb.BcbConnector().search_paginado("", tipo="Resolução BCB", limite=2, max_paginas=3)
    assert out.parcial_motivo is not None and out.parcial_motivo == "truncamento"
    assert len(out) == 6


def _ficha_4966() -> dict:
    return json.loads((FIXTURES / "bcb_res_cmn_4966.json").read_text(encoding="utf-8"))


_ESPECIES_ESPERADAS = {
    "INSTRUÇÃO NORMATIVA BCB": ("bcb", "instrucao_normativa"),
    "RESOLUÇÃO BCB": ("bcb", "resolucao_bcb"),
    "RESOLUÇÃO CMN": ("cmn", "resolucao"),
    "RESOLUÇÃO": ("cmn", "resolucao"),  # série antiga do CMN
    "CIRCULAR": ("bcb", "circular"),
}


def test_normas_vinculadas_da_ficha_real_confrontam_todas_as_identidades():
    """Esperado montado aqui, entrada por entrada, a partir do texto bruto da ficha (independente do parser)."""
    bruto = _ficha_4966()["conteudo"][0]["NormasVinculadas"]
    esperado: list[WorkKey] = []
    for parte in (p for p in bruto.split(";#") if p.strip()):
        tipo, numero, ano = parte.split(";@")
        autoridade, especie = _ESPECIES_ESPERADAS[tipo.strip()]
        chave = WorkKey(autoridade, especie, str(int(numero)), int(ano))
        if chave not in esperado:
            esperado.append(chave)
    chaves, nao_resolvidas = normas_vinculadas_bcb(_ficha_4966())
    assert nao_resolvidas == []
    assert len(esperado) > 50
    assert chaves == esperado  # ordem, espécie, número e ano de cada obra
    assert chaves[0] == WorkKey("bcb", "instrucao_normativa", "643", 2025)
    assert WorkKey("cmn", "resolucao", "5146", 2024) in chaves
    assert WorkKey("cmn", "resolucao", "4818", 2020) in chaves


def test_normas_vinculadas_todas_as_especies_suportadas_com_ano_proprio():
    ficha = {"conteudo": [{"NormasVinculadas": (
        "RESOLUÇÃO CMN;@5146;@2024;#RESOLUÇÃO;@2682;@1999;#RESOLUÇÃO BCB;@485;@2025;#CIRCULAR;@3150;@2002;#"
        "CARTA CIRCULAR;@4001;@2021;#INSTRUÇÃO NORMATIVA BCB;@643;@2026;#")}]}
    chaves, nao_resolvidas = normas_vinculadas_bcb(ficha)
    assert nao_resolvidas == []
    assert chaves == [
        WorkKey("cmn", "resolucao", "5146", 2024),
        WorkKey("cmn", "resolucao", "2682", 1999),
        WorkKey("bcb", "resolucao_bcb", "485", 2025),
        WorkKey("bcb", "circular", "3150", 2002),
        WorkKey("bcb", "carta_circular", "4001", 2021),
        WorkKey("bcb", "instrucao_normativa", "643", 2026),
    ]


def test_normas_vinculadas_tipo_desconhecido_nao_vira_chave():
    ficha = {"conteudo": [{"NormasVinculadas": "CIRCULAR;@3150;@2002;#PORTARIA XYZ;@1;@2020;#RESOLUÇÃO BCB;@x;@2020;#"}]}
    chaves, nao_resolvidas = normas_vinculadas_bcb(ficha)
    assert chaves == [WorkKey("bcb", "circular", "3150", 2002)]
    assert len(nao_resolvidas) == 2


def test_normas_vinculadas_ausente_ou_vazio_e_lista_vazia():
    assert normas_vinculadas_bcb({"conteudo": [{"NormasVinculadas": None}]}) == ([], [])
    assert normas_vinculadas_bcb({"conteudo": [{}]}) == ([], [])


# --- rodada 2: unicidade, total estável, contagem filtrada, página filtrada ---------------------------------


def test_paginas_repetidas_nao_declaram_completude(monkeypatch):
    _servir(monkeypatch, 4, {0: [1, 2], 2: [1, 2]})
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "identidade_repetida"
    assert out.total_exato is False
    assert [c.metadata["numero"] for c in out] == ["1", "2"]


def test_linha_repetida_na_mesma_pagina_e_parcial(monkeypatch):
    _servir(monkeypatch, 2, {0: [7, 7]})
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "identidade_repetida"


def test_total_que_cai_durante_a_travessia_e_parcial(monkeypatch):
    _servir(monkeypatch, {0: 6, 2: 4}, {0: [1, 2], 2: [3, 4]})
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "total_variavel"
    assert out.total_exato is False


def test_pagina_vazia_com_outro_total_nao_declara_completude(monkeypatch):
    _servir(monkeypatch, {0: 4, 2: 2}, {0: [1, 2]})
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "total_variavel"


def test_total_que_cresce_durante_a_travessia_e_parcial(monkeypatch):
    _servir(monkeypatch, {0: 4, 2: 5}, {0: [1, 2], 2: [3, 4]})
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "total_variavel"


def test_contagem_exata_depois_da_filtragem_local(monkeypatch):
    # quatro linhas em duas páginas; a Circular 3 sai pelo filtro de espécie
    _servir(monkeypatch, 4, {0: [1, 2], 2: [(3, "Circular"), 4]})
    out = _todas()
    assert [c.metadata["numero"] for c in out] == ["1", "2", "4"]
    assert out.parcial_motivo is None and out.total_exato is True
    assert out.total == 3 and out.truncado is False


def test_zero_explicito_e_total_zero_exato(monkeypatch):
    _servir(monkeypatch, 0, {})
    out = _todas()
    assert len(out) == 0 and out.total == 0 and out.total_exato is True and out.parcial_motivo is None


def test_parcial_com_filtro_mantem_cota_superior_nao_exata(monkeypatch):
    _servir(monkeypatch, 5, {0: [1, (2, "Circular")], 2: [3, 4]})  # startrow 4 vazio
    out = _todas()
    assert out.parcial_motivo is not None and out.parcial_motivo == "truncamento"
    assert out.total == 5 and out.total_exato is False and out.truncado is True


def test_pagina_inteira_filtrada_nao_interrompe_a_travessia(monkeypatch):
    pedidos = _servir(monkeypatch, 6, {0: [1, 2], 2: [(3, "Circular"), (4, "Circular")], 4: [5, 6]})
    out = _todas()
    assert pedidos == [0, 2, 4]
    assert [c.metadata["numero"] for c in out] == ["1", "2", "5", "6"]
    assert out.parcial_motivo is None and out.total == 4 and out.total_exato is True


def test_search_de_uma_pagina_mantem_a_protecao_de_pagina_filtrada(monkeypatch):
    import pytest

    from freoa_verifica.connectors.base import Unavailable

    _servir(monkeypatch, 6, {0: [(3, "Circular"), (4, "Circular")]})
    with pytest.raises(Unavailable) as exc:
        bcb.BcbConnector().search("", tipo="Resolução BCB", limite=2)
    assert exc.value.reason == "resposta_parcial_sem_correspondencia"


# --- rodada 2: o serviço percorre as páginas ----------------------------------------------------------------


def _servico(tmp_path, monkeypatch):
    from freoa_verifica.service import Verifica

    s = Verifica(home=tmp_path)
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    monkeypatch.setattr(s, "_index_candidate_legis", lambda c, cand: {"capture_id": "x", "trecho": ""})
    s._connectors["bcb"] = bcb.BcbConnector()
    return s


def test_servico_percorre_as_paginas_e_declara_completo(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_OFFLINE", "1")
    s = _servico(tmp_path, monkeypatch)
    try:
        # limite padrão do conector (15): páginas de 15, 15 e 5
        pedidos = _servir(monkeypatch, 35, {0: list(range(1, 16)), 15: list(range(16, 31)), 30: list(range(31, 36))})
        out = s._buscar_normas("bcb", "", "Resolução BCB", max_indexar=100)
        assert pedidos == [0, 15, 30]
        assert out["total"] == 35 and out["truncado"] is False and out["status"] == "ok"
        assert "motivo_parcial" not in out
    finally:
        s.close()


def test_servico_soma_divergente_vira_parcial_com_motivo(tmp_path, monkeypatch):
    s = _servico(tmp_path, monkeypatch)
    try:
        _servir(monkeypatch, 20, {0: list(range(1, 16)), 15: [16, 17]})  # página curta antes do total
        out = s._buscar_normas("bcb", "", "Resolução BCB", max_indexar=100)
        assert out["status"] == "parcial" and out["motivo_parcial"] == "soma_divergente"
        assert len(out["itens"]) == 17
    finally:
        s.close()


def test_paginacao_direta_mantem_guarda_entre_paginas_e_encerra(monkeypatch):
    from freoa_verifica.connectors import guarda

    pedidos = _servir(monkeypatch, 4, {0: [1, 2], 2: [3, 4]})
    servir = bcb.connector_fetch
    vistas = []

    def observar(url, **kw):
        vistas.append(guarda.ativa())
        assert vistas[-1] is not None
        return servir(url, **kw)

    monkeypatch.setattr(bcb, "connector_fetch", observar)
    assert guarda.ativa() is None
    assert len(_todas()) == 4
    assert pedidos == [0, 2]
    assert vistas[0] is vistas[1]
    assert guarda.ativa() is None
    _todas()
    assert vistas[2] is not vistas[0]
    with guarda.da_chamada() as externa:
        _todas()
        assert vistas[-1] is externa
        assert guarda.ativa() is externa
    assert guarda.ativa() is None


def test_paginacao_direta_propaga_recusa_e_encerra_guarda(monkeypatch):
    import pytest

    from freoa_verifica.connectors import guarda
    from freoa_verifica.connectors.base import Unavailable

    def recusar(*args, **kwargs):
        assert guarda.ativa() is not None
        raise Unavailable("desafio", categoria="ambiental_desafio")

    monkeypatch.setattr(bcb, "connector_fetch", recusar)
    with pytest.raises(Unavailable) as exc:
        _todas()
    assert exc.value.categoria == "ambiental_desafio"
    assert guarda.ativa() is None


def test_servico_excesso_de_linhas_rebaixa_sem_truncamento(tmp_path, monkeypatch):
    s = _servico(tmp_path, monkeypatch)
    try:
        _servir(monkeypatch, 20, {0: list(range(1, 16)), 15: list(range(16, 36))})
        out = s._buscar_normas("bcb", "", "Resolução BCB", max_indexar=100)
        assert out["status"] == "parcial"
        assert out["motivo_parcial"] == "soma_divergente"
        assert out["truncado"] is False
        assert out["nao_indexados"] == 0 and out["falhas"] == []
        assert len(out["itens"]) == 35
    finally:
        s.close()


def test_fachada_excesso_de_linhas_preserva_motivo(tmp_path, monkeypatch):
    s = _servico(tmp_path, monkeypatch)
    try:
        _servir(monkeypatch, 20, {0: list(range(1, 16)), 15: list(range(16, 36))})
        out = s.buscar_normas_bcb("", tipo="Resolução BCB")
        assert out["status"] == "parcial"
        assert out["motivo_parcial"] == "soma_divergente"
        assert out["truncado"] is False
        assert len(out["itens"]) == 35
    finally:
        s.close()


def test_orcamento_esgotado_na_travessia_nao_vira_completo(monkeypatch):
    from freoa_verifica import limites

    pedidos = _servir(monkeypatch, 4, {0: [1, 2], 2: [3, 4]})
    monkeypatch.setattr(limites, "restante", lambda padrao: 0)
    out = _todas()
    assert pedidos == [0]
    assert out.parcial_motivo == "truncamento"
    assert out.total == 4 and out.total_exato is False
