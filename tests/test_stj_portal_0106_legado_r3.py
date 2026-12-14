"""0106, rodada 3: registro legado em `sem_conteudo`.

Regressão: a conferência não atribui compromissos a dimensões. Fora do formato que o fluxo ordinário produz (confirmação
de decisão só na identidade, demais dimensões `not_assessed`), a conferência fica indisponível; o varrer das capturas
isola cada linha; e sem dimensão `verified` o sinal `invalidado_por` do veto é mantido.
"""
from __future__ import annotations

import hashlib

import pytest

from freoa_verifica import registro as reg
from freoa_verifica.registro import politica_atual
from freoa_verifica.verify import persistir_resultado
from tests import test_stj_portal_0106 as t

INDISPONIVEL = "CONFERENCIA_DO_VETO_INDISPONIVEL"
DECISAO = "DECISAO_CONFIRMADA_NA_CAPTURA"
PROCESSO = "PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO"
_CODIGOS = {"identity": "IDENTIDADE_CONFERE", "text": "TRECHO_CONFERE", "temporal": "VIGENTE_NA_DATA", "support": "SUPORTE_CONFERE"}
_NAO_AVALIADO = {"identity": "SEM_CONFRONTO", "text": "SEM_TRECHO", "temporal": "NAO_APLICAVEL_A_DECISAO",
                 "support": "SUPPORT_NOT_ASSESSED"}


def _gravar(svc, politica, **dims):
    """Grava, como a versão anterior gravava, um registro. `dims`: dimensão -> (status, reason_code, evidências); a que
    não é dada fica `not_assessed` sem evidência."""
    resultado = {d: {"status": "not_assessed", "reason_code": _NAO_AVALIADO[d], "evidence": []} for d in _CODIGOS}
    for d, (status, codigo, evidencias) in dims.items():
        resultado[d] = {"status": status, "reason_code": codigo, "evidence": evidencias}
    token = politica_atual.set(politica)
    try:
        return persistir_resultado(svc.conn, t.CITACAO, None, None, "literal", resultado)
    finally:
        politica_atual.reset(token)


def _simples(svc, nome):
    corpo = nome.encode()
    url = f"https://exemplo.invalid/{nome}"
    cid = t.repo.save_capture(svc.conn, t._resposta(url, url, corpo), "stj", home=svc.home)
    return t._evidencia(svc, cid, url)


def _ruim_nao_marcada(svc, nome):
    """Captura NÃO marcada com a URL em TEXT de UTF-8 inválido (o driver estoura ao ler a linha)."""
    modelo = dict(svc.conn.execute("SELECT * FROM capture LIMIT 1").fetchone())
    modelo.update(id=nome, fetched_at=f"2026-12-12T00:00:00+00:00#{nome}")
    cols = list(modelo)
    marcas = ["CAST(x'ff' AS TEXT)" if c == "url" else "?" for c in cols]
    svc.conn.execute(f"INSERT INTO capture({','.join(cols)}) VALUES ({','.join(marcas)})",
                     tuple(v for c, v in modelo.items() if c != "url"))


# ---- formato misto: identidade de decisão + outra dimensão `verified` ------------------------------------------------
@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("outra", ["text", "temporal", "support"])
def test_confirmacao_de_decisao_com_outra_dimensao_verified_e_formato_que_o_fluxo_nao_produz(tmp_path, monkeypatch, via, codigo, outra):
    """Mesmo com todos os compromissos casando com recibos não vetados: sem atribuição por dimensão não se prova de qual
    decisão a identidade foi confirmada."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")  # há marca no acervo
        ev_i, ev_o = _simples(svc, "ident"), _simples(svc, "outra")
        run = _gravar(svc, "sem_conteudo", identity=("verified", codigo, [ev_i]), **{outra: ("verified", _CODIGOS[outra], [ev_o])})
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["invalidado_por"] == "0106" and out["conferencia_veto"] == "indisponivel"
        assert out["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert out["estado"][outra] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_identidade_que_nao_e_de_decisao_com_outra_dimensao_verified_segue_verified(tmp_path, monkeypatch, politica):
    """O formato misto só vale para confirmação de decisão: legislação (identidade e texto verificados) não é tocada."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev_i, ev_o = _simples(svc, "ident"), _simples(svc, "texto")
        r = t._estado_publico(svc, _gravar(svc, politica, identity=("verified", "IDENTIDADE_CONFERE", [ev_i]),
                                           text=("verified", "TRECHO_CONFERE", [ev_o])))
        assert r["estado"]["identity"]["status"] == r["estado"]["text"]["status"] == "verified"
        assert "invalidado_por" not in r and "conferencia_veto" not in r


# ---- cada compromisso, e cada dimensão -------------------------------------------------------------------------------
@pytest.mark.parametrize("ordem", ["valido_primeiro", "valido_depois"])
def test_todo_compromisso_precisa_casar_nao_so_o_primeiro(tmp_path, monkeypatch, ordem):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        valido = _simples(svc, "valido")
        sem_casar = {**_simples(svc, "sem-casar"), "url": "https://exemplo.invalid/divergente"}
        evs = [valido, sem_casar] if ordem == "valido_primeiro" else [sem_casar, valido]
        run = _gravar(svc, "sem_conteudo", identity=("verified", "IDENTIDADE_CONFERE", [evs[0]]),
                      text=("verified", "TRECHO_CONFERE", [evs[1]]))
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["estado"]["text"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("dim", ["text", "temporal", "support"])
def test_qualquer_dimensao_verified_aciona_a_conferencia_nao_so_a_identidade(tmp_path, monkeypatch, dim):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        sem_casar = {**_simples(svc, "sem-casar"), "url": "https://exemplo.invalid/divergente"}
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", **{dim: ("verified", _CODIGOS[dim], [sem_casar])}))
        assert r["estado"][dim] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["invalidado_por"] == "0106" and r["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_recibo_da_mesma_decisao_mista_e_veto_provado_nao_conferencia_indisponivel(tmp_path, monkeypatch, via):
    """Identidade sem compromisso próprio e outra dimensão com compromisso do recibo permitido da MESMA decisão mista
    (URL real): o recibo é candidato, o veto está provado (motivo `OBTENCAO_EM_CAMINHO_VETADO`, sem `conferencia_veto`)."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (permitido,)).fetchone()[0]
        run = _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [{"capture_id": veto, "sha256": "", "url": ""}]),
                      text=("verified", "TRECHO_CONFERE", [t._evidencia(svc, permitido, url)]))
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", "OBTENCAO_EM_CAMINHO_VETADO")
        assert "conferencia_veto" not in out


# ---- sem dimensão `verified`: o sinal de auditoria fica -----------------------------------------------------------------
@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_sem_dimensao_verified_o_compromisso_vetado_ainda_marca_invalidado_por(tmp_path, monkeypatch, via):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (veto,)).fetchone()[0]
        run = _gravar(svc, "sem_conteudo", identity=("unknown", "NAO_CONFIRMADO_NO_ACERVO", [t._evidencia(svc, veto, url)]))
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["invalidado_por"] == "0106" and "conferencia_veto" not in out
        assert out["estado"]["identity"] == {"status": "unknown", "reason_code": "NAO_CONFIRMADO_NO_ACERVO"}


def test_sem_dimensao_verified_e_sem_vetado_nao_marca_nada(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", identity=("unknown", "NAO_CONFIRMADO_NO_ACERVO", [_simples(svc, "x")])))
        assert "invalidado_por" not in r and "conferencia_veto" not in r


# ---- varredura: uma linha ilegível não decide por todas -------------------------------------------------------------------
@pytest.mark.parametrize("reverso", ["ON", "OFF"])
@pytest.mark.parametrize("onde", ["antes", "depois"])
def test_captura_ilegivel_nao_marcada_nao_derruba_o_registro_legitimo(tmp_path, monkeypatch, onde, reverso):
    """A ordem da varredura não é a de inserção (o SQLite pode usar um índice): vale nas duas ordens de leitura."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        svc.conn.execute(f"PRAGMA reverse_unordered_selects={reverso}")
        t._misto(svc, "ementa")
        if onde == "antes":
            _ruim_nao_marcada(svc, "CAP-RUIM")
        ev = _simples(svc, "legitima")
        if onde == "depois":
            _ruim_nao_marcada(svc, "CAP-RUIM")
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [ev])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}
        assert "invalidado_por" not in r


def test_captura_ilegivel_nao_marcada_com_compromisso_sem_prova_fica_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        _ruim_nao_marcada(svc, "CAP-RUIM")
        sem_casar = {**_simples(svc, "sem-casar"), "url": "https://exemplo.invalid/divergente"}
        r = t._estado_publico(svc, _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [sem_casar])))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("reverso", ["ON", "OFF"])
def test_varredura_para_no_ultimo_compromisso_provado(tmp_path, monkeypatch, reverso):
    """Depois do casamento que prova o último compromisso pendente nenhuma outra captura é lida nem tem HMAC calculado: a
    última captura conferida, em qualquer ordem de leitura, é a que provou o compromisso, e cada uma é conferida uma vez."""
    import json
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "legitima")
        for i in range(40):
            _simples(svc, f"depois-{i}")
        svc.conn.execute(f"PRAGMA reverse_unordered_selects={reverso}")
        run = _gravar(svc, "sem_conteudo", identity=("verified", DECISAO, [ev]))
        candidatos = {r[0] for r in svc.conn.execute("SELECT capture_id FROM capture_marca")} | {
            r[0] for r in svc.conn.execute("SELECT capture_id FROM decision_document_historico")}
        vistas = []
        real = reg.hmac_com_chave

        def contando(chave, campo, valor):
            if campo == "evidencia":
                vistas.append(json.loads(valor)["capture_id"])
            return real(chave, campo, valor)

        monkeypatch.setattr(reg, "hmac_com_chave", contando)
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"]["status"] == "verified"
        varridas = [c for c in vistas if c not in candidatos]
        assert varridas[-1] == ev["capture_id"]  # nenhuma captura é conferida depois da que provou o último compromisso
        assert len(varridas) == len(set(varridas))  # cada captura é conferida uma vez (todas têm uma só URL)


# ---- controles positivos pelo fluxo real: confirmações que nunca criam `decision_document` -------------------------------
def _stf(has_docs):
    from freoa_verifica.connectors.base import Candidate, ParsedDecision
    from freoa_verifica.transport import Response
    corpo = b"official decision listing"

    class Conector:
        id, authority, hosts = "stf", "STF", frozenset({"portal.stf.jus.br"})

        def resolve(self, key):
            return Candidate("stf", "process", "Process", "https://portal.stf.jus.br/processos/test", metadata={"incidente": "765432"})

        def fetch(self, c):
            return Response(c.url, c.url, 200, {}, corpo, hashlib.sha256(corpo).hexdigest(), "2026-01-01T00:00:00+00:00", [], "text/html")

        def parse(self, r):
            return ParsedDecision("stf_decisoes", "decisao", "STF", "listing", metadata={"items": [
                {"data_iso": "2024-03-07", "julgador": "Tribunal Pleno", "docs": [{"url": "official.pdf"}] if has_docs else []}]})
    return Conector()


class _TjspSemRede:
    """TJSP indisponível, sem rede: a confirmação segue para o DataJud simulado."""
    id, authority, hosts = "tjsp", "TJSP", frozenset({"esaj.tjsp.jus.br"})

    def search(self, *a, **kw):
        from freoa_verifica.connectors.base import Unavailable
        raise Unavailable("sem_rede_no_teste")


def _datajud():
    from types import SimpleNamespace
    from freoa_verifica.connectors.base import Candidate
    from freoa_verifica.transport import Response

    class DataJud:
        id, authority, hosts = "datajud", "cnj", frozenset({"api-publica.datajud.cnj.jus.br"})

        def resolve(self, key):
            return Candidate("datajud", "k", "t", "https://api-publica.datajud.cnj.jus.br/x")

        def fetch(self, cand):
            return Response(cand.url, cand.url, 200, {}, b"{}", hashlib.sha256(b"{}").hexdigest(), "2026-01-01T00:00:00+00:00", [],
                            "application/json")

        def parse(self, resp):
            return SimpleNamespace(cnj_number="0000001-78.2020.8.26.0100")
    return DataJud()


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("caso,citacao,codigo", [
    ("stf_direta", "ADI 7654", DECISAO), ("stf_processo", "ADI 7654", PROCESSO), ("datajud", "0000001-78.2020.8.26.0100", PROCESSO)])
def test_confirmacao_direta_de_outra_fonte_com_marca_do_stj_no_acervo_segue_verified(tmp_path, monkeypatch, politica, caso, citacao, codigo,
                                                                                         proibir_rede):
    """Confirmações do STF e do DataJud não criam `decision_document`; uma marca independente do STJ não as recusa."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        if caso.startswith("stf"):
            conector = _stf(caso == "stf_direta")
            monkeypatch.setattr(svc, "_get", lambda nome: conector)
        else:
            svc._connectors["datajud"] = _datajud()
            svc._connectors["tjsp"] = _TjspSemRede()  # o CNJ é do TJSP: a fonte é consultada antes do DataJud
        out = svc.verificar_citacao(citacao)
        assert proibir_rede == []  # nenhuma conexão real, inclusive as engolidas por `except`
        assert out["identity"]["status"] == "verified" and out["identity"]["reason_code"] == codigo, out["identity"]
        r = t._estado_publico(svc, out["run_id"])
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": codigo}
        assert "invalidado_por" not in r and "conferencia_veto" not in r
