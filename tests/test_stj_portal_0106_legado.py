"""0106: registro legado em `sem_conteudo` nunca sustenta `verified` quando a conferência não prova que o recibo não é vetado.

Regressão: ausência de correspondência com os recibos vetados (URL final divergente, chave divergente) e compromisso de
outra dimensão não são prova de ausência de veto. A conferência não atribui compromissos a dimensões: fora do formato que o
fluxo ordinário produz (confirmação de decisão só na identidade, demais dimensões `not_assessed`) ela fica indisponível; a
varredura das capturas isola cada linha; sem dimensão `verified` o sinal `invalidado_por` do veto é mantido. Em `completo`,
a confirmação de decisão sem recibo recuperável e existente não fica `verified`, e o veto provado prevalece sobre a
indisponibilidade acumulada. O registro legítimo, com compromisso que casa com um recibo conferido como não vetado, segue
`verified` nas duas políticas. Na confirmação múltipla (decisão 0112) há UMA evidência por julgado na identidade e o produtor
real (conector STJ sobre índice sintético, sem rede) alimenta os testes.
"""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3

import pytest

from freoa_verifica import registro as reg
from freoa_verifica.registro import politica_atual
from freoa_verifica.verify import persistir_resultado
from tests import test_stj_portal_0106 as t
from tests.test_unicidade_do_julgado import MAIS_DE_UM, _item_stj, _stj_com


INDISPONIVEL = "CONFERENCIA_DO_VETO_INDISPONIVEL"
VETADO = "OBTENCAO_EM_CAMINHO_VETADO"
DECISAO = "DECISAO_CONFIRMADA_NA_CAPTURA"
PROCESSO = "PROCESSO_CONFIRMADO_MAIS_DE_UM_REGISTRO"
_CODIGOS = {"identity": "IDENTIDADE_CONFERE", "text": "TRECHO_CONFERE", "temporal": "VIGENTE_NA_DATA", "support": "SUPORTE_CONFERE"}
_NAO_AVALIADO = {"identity": "SEM_CONFRONTO", "text": "SEM_TRECHO", "temporal": "NAO_APLICAVEL_A_DECISAO",
                 "support": "SUPPORT_NOT_ASSESSED"}
INCOMPLETA = {"sha256": "", "url": ""}
INEXISTENTE = {"capture_id": "CAP-NAO-EXISTE", "sha256": "a" * 64, "url": "https://exemplo.invalid/x"}
CITACAO_MULTIPLA = "REsp 1234567/SP, do STJ"
ITENS_MULTIPLA = [_item_stj("dup-1", "REsp", "1234567", 1), _item_stj("dup-2", "REsp", "1234567", 1)]


def _reescrever_com_mac(svc, run, coluna, valor):
    from freoa_verifica.service import _COLUNAS_DO_MAC
    trigger = svc.conn.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='run_no_update'").fetchone()[0]
    svc.conn.execute("DROP TRIGGER run_no_update")
    svc.conn.execute(f"UPDATE run SET {coluna}=? WHERE id=?", (valor, run))
    row = svc.conn.execute("SELECT * FROM run WHERE id=?", (run,)).fetchone()
    mac = reg.hmac_entrada(svc.conn, "registro", json.dumps(
        {c: row[c] for c in _COLUNAS_DO_MAC}, ensure_ascii=False, sort_keys=True))
    svc.conn.execute("UPDATE run SET registro_mac=? WHERE id=?", (mac, run))
    svc.conn.execute(trigger)
    svc.conn.commit()


@pytest.mark.parametrize("via", ["python", "rest", "mcp"])
@pytest.mark.parametrize("veto", [False, True])
@pytest.mark.parametrize("trecho,motivo,confirma", [
    (None, "CONFRONTO_DE_DECISAO_NAO_REALIZADO", False),
    ("texto", "SEM_TRECHO", False), ("", "SEM_TRECHO", True),
    ("", "CONFRONTO_DE_DECISAO_NAO_REALIZADO", False)])
def test_forma_canonica_coerencia_trecho(tmp_path, monkeypatch, via, veto, trecho, motivo, confirma):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        cid, _, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (cid,)).fetchone()[0]
        ev = t._evidencia(svc, cid, url)
        resultado = _resultado([ev if veto else {**ev, **INCOMPLETA}])
        resultado["text"].update(reason_code=motivo, evidence=[_simples(svc, "permitida")])
        out = t._registro_por(svc, monkeypatch, via, _gravar_resultado(svc, "sem_conteudo", resultado, trecho))
        if confirma and not veto:
            assert out["estado"]["identity"]["status"] == "verified"
        else:
            t._sem_verified(out, "sem_conteudo", VETADO if veto else INDISPONIVEL)


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("veto", [False, True])
@pytest.mark.parametrize("dim", ["text", "temporal", "support"])
@pytest.mark.parametrize("motivo", ["OUTRO", None, [], {}])
def test_forma_canonica_motivos(tmp_path, monkeypatch, codigo, veto, dim, motivo):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        ev = _nomeada(svc, "marcada", vetada=True)
        resultado = _resultado([ev if veto else _simples(svc, "permitida")], codigo)
        resultado[dim]["reason_code"] = motivo
        out = t._estado_publico(svc, _gravar_resultado(svc, "sem_conteudo", resultado))
        t._sem_verified(out, "sem_conteudo", VETADO if veto else INDISPONIVEL)


@pytest.mark.parametrize("veto", [False, True])
@pytest.mark.parametrize("caso", ["identity", "text", "temporal", "support", "topo", "registro",
                                   "trecho_ausente", "trecho_numero", "request_ilegivel"])
def test_forma_canonica_linha_autenticada(tmp_path, monkeypatch, veto, caso):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        ev = _nomeada(svc, "marcada", vetada=True)
        run = _gravar_resultado(svc, "sem_conteudo", _resultado([ev if veto else _simples(svc, "permitida")]))
        coluna = "request_json" if caso.startswith(("trecho", "request")) else "result_json"
        valor = json.loads(svc.conn.execute(f"SELECT {coluna} FROM run WHERE id=?", (run,)).fetchone()[0])
        if caso in ("identity", "text", "temporal", "support"):
            valor[caso]["extra"] = None
        elif caso == "topo":
            valor["extra"] = None
        elif caso == "registro":
            valor["registro"] = None
        elif caso == "trecho_ausente":
            del valor["trecho_sha256"]
        elif caso == "trecho_numero":
            valor["trecho_sha256"] = 7
        _reescrever_com_mac(svc, run, coluna, "{" if caso == "request_ilegivel" else json.dumps(valor))
        out = t._estado_publico(svc, run)
        t._sem_verified(out, "sem_conteudo", VETADO if veto else INDISPONIVEL)


@pytest.mark.parametrize("via", ["python", "rest", "mcp"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("veto", [False, True])
@pytest.mark.parametrize("campo,valor", [
    ("request_json", v) for v in ("{", "null", "[]", "7", '"texto"', "")
] + [(d, v) for d in ("text", "temporal", "support") for v in (None, [], [1], 7, "texto")])
def test_forma_canonica_estrutura_invalida_autenticada(tmp_path, monkeypatch, via, codigo, veto, campo, valor):
    """A validação estrutural não pode ocultar o veto nem substituir sua indisponibilidade por erro de MAC."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        ev = _nomeada(svc, "marcada", vetada=True)
        run = _gravar_resultado(svc, "sem_conteudo", _resultado([ev if veto else _simples(svc, "permitida")], codigo))
        if campo == "request_json":
            _reescrever_com_mac(svc, run, campo, valor)
        else:
            res = json.loads(svc.conn.execute("SELECT result_json FROM run WHERE id=?", (run,)).fetchone()[0])
            res[campo] = valor
            _reescrever_com_mac(svc, run, "result_json", json.dumps(res))
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["integridade"]["confere"] is True
        t._sem_verified(out, "sem_conteudo", VETADO if veto else INDISPONIVEL)


@pytest.mark.parametrize("via", ["python", "rest", "mcp"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("coluna", ["request_json", "result_json"])
@pytest.mark.parametrize("codificacao", ["utf-8", "utf-16", "utf-32", "invalida"])
def test_forma_canonica_blob_preserva_rejeicao_estrutural(tmp_path, monkeypatch, via, codigo, coluna, codificacao):
    """JSON decodificável em BLOB não autoriza normalizar o tipo SQLite antes do MAC."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        _nomeada(svc, "marcada", vetada=True)
        run = _gravar_resultado(svc, "sem_conteudo", _resultado([_simples(svc, "permitida")], codigo))
        original = svc.conn.execute(f"SELECT {coluna} FROM run WHERE id=?", (run,)).fetchone()[0]
        blob = b"\xff" if codificacao == "invalida" else original.encode(codificacao)
        svc.conn.execute("DROP TRIGGER run_no_update")
        svc.conn.execute(f"UPDATE run SET {coluna}=? WHERE id=?", (blob, run))
        svc.conn.commit()
        assert svc.conn.execute(f"SELECT typeof({coluna}) FROM run WHERE id=?", (run,)).fetchone()[0] == "blob"
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["estado"] is None
        assert out["integridade"] == {
            "algoritmo": "hmac-sha256", "confere": False, "motivo": "ESTRUTURA_INVALIDA",
        }


@pytest.mark.parametrize("controle", ["sem_marca", "completo", "outra_identidade", "mac_incorreto"])
@pytest.mark.parametrize("campo", ["request_json", "text", "temporal", "support"])
def test_forma_canonica_estrutura_invalida_preserva_limites(tmp_path, monkeypatch, controle, campo):
    politica = "completo" if controle == "completo" else "sem_conteudo"
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        if controle != "sem_marca":
            _nomeada(svc, "marcada", vetada=True)
        codigo = "IDENTIDADE_CONFERE" if controle == "outra_identidade" else DECISAO
        run = _gravar_resultado(svc, politica, _resultado([_simples(svc, "permitida")], codigo))
        if campo == "request_json":
            _reescrever_com_mac(svc, run, campo, "{")
        else:
            res = json.loads(svc.conn.execute("SELECT result_json FROM run WHERE id=?", (run,)).fetchone()[0])
            res[campo] = [1]
            _reescrever_com_mac(svc, run, "result_json", json.dumps(res))
        if controle == "mac_incorreto":
            svc.conn.execute("DROP TRIGGER run_no_update")
            svc.conn.execute("UPDATE run SET registro_mac=? WHERE id=?", ("incorreto", run))
        out = svc.obter_registro(run)
        assert out["estado"] is None
        assert out["integridade"] == {
            "algoritmo": "hmac-sha256", "confere": False,
            "motivo": "MAC_NAO_CONFERE" if controle == "mac_incorreto" else "ESTRUTURA_INVALIDA",
        }


@pytest.mark.parametrize("veto", [False, True])
def test_forma_canonica_dimensao_invalida_e_politica_so_na_requisicao(tmp_path, monkeypatch, veto):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        ev = _nomeada(svc, "marcada", vetada=True)
        run = _gravar_resultado(svc, "sem_conteudo", _resultado([ev if veto else _simples(svc, "permitida")]))
        res = json.loads(svc.conn.execute("SELECT result_json FROM run WHERE id=?", (run,)).fetchone()[0])
        res.update(registro=None, text=[1])
        _reescrever_com_mac(svc, run, "result_json", json.dumps(res))
        t._sem_verified(svc.obter_registro(run), "sem_conteudo", VETADO if veto else INDISPONIVEL)


def test_forma_canonica_hmac_vazio_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        _nomeada(svc, "marcada", vetada=True)
        run = _gravar_resultado(svc, "sem_conteudo", _resultado([_simples(svc, "permitida")]))
        real = reg.hmac_com_chave

        def sem_trecho(chave, campo, valor):
            if campo == "trecho" and valor == "":
                raise RuntimeError("HMAC indisponível")
            return real(chave, campo, valor)

        monkeypatch.setattr(reg, "hmac_com_chave", sem_trecho)
        t._sem_verified(t._estado_publico(svc, run), "sem_conteudo", INDISPONIVEL)


@pytest.mark.parametrize("trecho", [None, "", "texto"])
@pytest.mark.parametrize("status", ["encontrada", "processo_confirmado"])
def test_forma_canonica_espelha_produtor(trecho, status):
    from freoa_verifica.citation import parse_one
    from freoa_verifica.service import Verifica, _FORMA_CANONICA_DECISAO
    resultado = Verifica._decisao_para_verificacao(parse_one("ADI 7654"), status, None, trecho, None)
    forma = {d: {k: resultado[d][k] for k in ("status", "reason_code")} for d in _NAO_AVALIADO}
    assert forma == _FORMA_CANONICA_DECISAO[resultado["identity"]["reason_code"]][bool(trecho)]


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("fonte", ["stf_direta", "stf_processo", "datajud", "tcu", "cvm", "stj", "multipla"])
@pytest.mark.parametrize("trecho", [None, "texto"])
@pytest.mark.parametrize("em_texto", [False, True])
def test_forma_canonica_fluxos_ordinarios(tmp_path, monkeypatch, politica, fonte, trecho, em_texto, proibir_rede):
    from tests.test_unicidade_do_julgado import _Cvm, _Tcu
    monkeypatch.setenv("FV_REGISTRO", politica)
    if fonte == "multipla":
        svc, _ = _stj_com(tmp_path, monkeypatch, politica, ITENS_MULTIPLA, ["dup-1", "dup-2"])
    else:
        svc = t._acervo_stj(tmp_path, monkeypatch)
    with svc:
        _nomeada(svc, "marca_independente", vetada=True)
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        citacao = {"stf_direta": "ADI 7654", "stf_processo": "ADI 7654", "datajud": "0000001-78.2020.8.26.0100",
                   "tcu": "Acórdão 123/2020", "cvm": "PAS CVM RJ2020/1234", "stj": t.CITACAO,
                   "multipla": CITACAO_MULTIPLA}[fonte]
        if fonte.startswith("stf"):
            con = _stf(fonte == "stf_direta")
            monkeypatch.setattr(svc, "_get", lambda nome: con)
        elif fonte == "datajud":
            svc._connectors["datajud"] = _datajud()
            svc._connectors["tjsp"] = _TjspSemRede()
        elif fonte in ("tcu", "cvm"):
            con = (_Tcu if fonte == "tcu" else _Cvm)(ns=(1,))
            if fonte == "tcu":
                def resolver(chave, *, listagem=None):
                    candidatos = con.search("123")
                    if listagem is not None:
                        listagem.update(acertos=candidatos, completa=True)
                    return candidatos[0]
                monkeypatch.setattr(con, "resolve", resolver)
            monkeypatch.setattr(svc, "_get", lambda nome: con)
        if em_texto:
            texto = citacao + (f': "{trecho}"' if trecho else ".")
            itens = svc.verificar_texto(texto, data="2026-01-01")["citacoes"]
            assert len(itens) == 1
            out = itens[0]["verificacao"]
        else:
            out = svc.verificar_citacao(citacao, trecho=trecho, data="2026-01-01")
        assert out["identity"]["status"] == "verified", out
        registro = t._estado_publico(svc, out["run_id"])
        assert registro["estado"]["identity"]["status"] == "verified", registro
        assert proibir_rede == []


def _gravar_resultado(svc, politica, resultado, trecho=None):
    token = politica_atual.set(politica)
    try:
        return persistir_resultado(svc.conn, t.CITACAO, trecho, None, "literal", resultado)
    finally:
        politica_atual.reset(token)


def _resultado(identity_ev, codigo=DECISAO, **extra):
    r = {d: {"status": "not_assessed", "reason_code": _NAO_AVALIADO[d], "evidence": []} for d in _NAO_AVALIADO}
    r["identity"] = {"status": "verified", "reason_code": codigo, "evidence": identity_ev}
    r.update(extra)
    return r


def _gravar_evidencias(svc, politica, identity_ev, text_ev=None, text_status="verified", identity_codigo="DECISAO_CONFIRMADA_NA_CAPTURA"):
    """Grava, como a versão anterior gravava, um registro com a evidência de cada dimensão dada."""
    resultado = {
        "identity": {"status": "verified", "reason_code": identity_codigo, "evidence": identity_ev},
        "text": {"status": text_status, "reason_code": "TRECHO_CONFERE" if text_status == "verified" else "SEM_TRECHO",
                 "evidence": text_ev or []},
        "temporal": {"status": "not_assessed", "reason_code": "NAO_APLICAVEL_A_DECISAO", "evidence": []},
        "support": {"status": "not_assessed", "reason_code": "SUPPORT_NOT_ASSESSED", "evidence": []},
    }
    return _gravar_resultado(svc, politica, resultado)


def _gravar_dimensoes(svc, politica, **dims):
    """Grava, como a versão anterior gravava, um registro. `dims`: dimensão -> (status, reason_code, evidências); a que
    não é dada fica `not_assessed` sem evidência."""
    resultado = {d: {"status": "not_assessed", "reason_code": _NAO_AVALIADO[d], "evidence": []} for d in _CODIGOS}
    for d, (status, codigo, evidencias) in dims.items():
        resultado[d] = {"status": status, "reason_code": codigo, "evidence": evidencias}
    return _gravar_resultado(svc, politica, resultado)


def _captura_simples(svc, nome):
    corpo = nome.encode()
    url = f"https://exemplo.invalid/{nome}"
    cid = t.repo.save_capture(svc.conn, t._resposta(url, url, corpo), "stj", home=svc.home)
    return cid, url


def _simples(svc, nome):
    cid, url = _captura_simples(svc, nome)
    return t._evidencia(svc, cid, url)


def _ruim_nao_marcada(svc, nome):
    """Captura NÃO marcada com a URL em TEXT de UTF-8 inválido (o driver estoura ao ler a linha)."""
    modelo = dict(svc.conn.execute("SELECT * FROM capture LIMIT 1").fetchone())
    modelo.update(id=nome, fetched_at=f"2026-12-12T00:00:00+00:00#{nome}")
    cols = list(modelo)
    marcas = ["CAST(x'ff' AS TEXT)" if c == "url" else "?" for c in cols]
    svc.conn.execute(f"INSERT INTO capture({','.join(cols)}) VALUES ({','.join(marcas)})",
                     tuple(v for c, v in modelo.items() if c != "url"))


def _nomeada(svc, nome, *, vetada, url=None):
    """Captura de id escolhido (a ordem de iteração dos recibos depende do id), marcada ou não; devolve a evidência."""
    url = url or f"https://exemplo.invalid/{nome}"
    cid = t._captura_marcada_com(svc, nome, url=url, final_url=url)
    if not vetada:
        svc.conn.execute("DELETE FROM capture_marca WHERE capture_id=?", (cid,))
    return t._evidencia(svc, cid, url)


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


def _confirmacao_multipla(tmp_path, monkeypatch, politica):
    """Confirmação múltipla real (duas evidências), com marca independente no acervo. Devolve (svc, resposta)."""
    svc, _con = _stj_com(tmp_path, monkeypatch, politica, ITENS_MULTIPLA, ["dup-1", "dup-2"])
    cid = t.repo.save_capture(svc.conn, t._resposta("https://exemplo.invalid/api/x", "https://exemplo.invalid/api/x", b"v"),
                              "stj", home=svc.home)
    svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
    r = svc.verificar_citacao(CITACAO_MULTIPLA)
    ident = r["identity"]
    assert (ident["status"], ident["reason_code"]) == ("verified", MAIS_DE_UM), ident
    assert len(ident["evidence"]) == 2  # uma evidência por julgado
    return svc, r


# ---- Registro legado em `sem_conteudo`: recusa quando a conferência não prova que o recibo não é vetado --------------


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("caso", ["url_legada_divergente", "compromisso_outra_dimensao", "chave_legada_divergente"])
def test_legado_deve_recusar(tmp_path, monkeypatch, via, caso):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        if caso == "chave_legada_divergente":
            real = reg.hmac_com_chave
            monkeypatch.setattr(reg, "hmac_com_chave",
                                lambda chave, campo, valor: real(b"\x09" * 32 if campo == "evidencia" else chave, campo, valor))
            veto, permitido, run = t._misto(svc, "inteiro_teor")
            monkeypatch.setattr(reg, "hmac_com_chave", real)
        else:
            veto, permitido, _ = t._misto(svc, "inteiro_teor")
            if caso == "url_legada_divergente":
                run = t._gravar_registro(svc, "sem_conteudo", [t._evidencia(svc, veto, "https://exemplo.invalid/final-legado")])
            else:
                run = _gravar_evidencias(svc, "sem_conteudo", [{"capture_id": veto, "sha256": "", "url": ""}],
                              [t._evidencia(svc, permitido, "https://exemplo.invalid/outra")])
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)
        assert out["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_dimensao_verified_sem_compromisso_nenhum_recusa(tmp_path, monkeypatch, via):
    """Nenhum compromisso no registro e uma dimensão `verified`: a conferência não tem o que provar."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "inteiro_teor")
        run = _gravar_evidencias(svc, "sem_conteudo", [], [{"capture_id": "CAP-SEM-TRIPLA", "sha256": "", "url": ""}],
                      identity_codigo="IDENTIDADE_CONFERE")
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["estado"]["text"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert out["invalidado_por"] == "0106" and out["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("compartilhado", [False, True])
def test_legado_legitimo_com_compromisso_por_dimensao_segue_verified(tmp_path, monkeypatch, politica, compartilhado):
    """Há marca no acervo, mas cada compromisso casa com um recibo não vetado (URL final numa dimensão, URL pedida na outra,
    ou o mesmo recibo nas duas) e a identidade não é confirmação de decisão: nada é recusado."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        a, final = t._captura_com_redirecionamento(svc, "ident")
        ev_a = t._evidencia(svc, a, final)
        if compartilhado:
            ev_b = t._evidencia(svc, a, final)
        else:
            b, url_b = _captura_simples(svc, "texto")
            ev_b = t._evidencia(svc, b, url_b)
        r = t._estado_publico(svc, _gravar_evidencias(svc, politica, [ev_a], [ev_b], identity_codigo="IDENTIDADE_CONFERE"))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": "IDENTIDADE_CONFERE"}
        assert r["estado"]["text"] == {"status": "verified", "reason_code": "TRECHO_CONFERE"}
        assert "invalidado_por" not in r and "conferencia_veto" not in r


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_identidade_sem_compromisso_proprio_e_outra_dimensao_com_recibo_de_outra_origem_recusa(tmp_path, monkeypatch, via):
    """Resíduo: a identidade perdeu o compromisso (tripla incompleta de recibo vetado) e outra dimensão tem compromisso
    completo que casa com recibo não vetado. Formato misto que o fluxo ordinário não produz: não se prova de qual recibo veio
    a identidade."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        b, url_b = _captura_simples(svc, "texto")
        run = _gravar_evidencias(svc, "sem_conteudo", [{"capture_id": veto, "sha256": "", "url": ""}], [t._evidencia(svc, b, url_b)])
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)
        assert out["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_identidade_sem_compromisso_proprio_e_outra_dimensao_com_recibo_da_mesma_decisao_recusa(tmp_path, monkeypatch, via):
    """Resíduo, variante em que o compromisso da outra dimensão casa de fato (URL real) com o recibo permitido da MESMA
    decisão mista: o recibo é candidato e o registro nunca fica `verified`."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (permitido,)).fetchone()[0]
        run = _gravar_evidencias(svc, "sem_conteudo", [{"capture_id": veto, "sha256": "", "url": ""}], [t._evidencia(svc, permitido, url)])
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["invalidado_por"] == "0106"
        for d in ("identity", "text", "temporal", "support"):
            assert out["estado"][d]["status"] != "verified"


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_acervo_sem_marca_nao_recusa_registro_legado(tmp_path, monkeypatch, politica):
    """Sem nenhum recibo marcado no acervo a conferência não tem o que provar: o registro segue como estava."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        a, url = _captura_simples(svc, "ident")
        r = t._estado_publico(svc, _gravar_evidencias(svc, politica, [{**t._evidencia(svc, a, url + "/divergente")}]))
        assert r["estado"]["identity"]["status"] == "verified" and "invalidado_por" not in r


# ---- Formato misto: confirmação de decisão e outra dimensão `verified` -----------------------------------------------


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
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", codigo, [ev_i]), **{outra: ("verified", _CODIGOS[outra], [ev_o])})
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
        r = t._estado_publico(svc, _gravar_dimensoes(svc, politica, identity=("verified", "IDENTIDADE_CONFERE", [ev_i]),
                                           text=("verified", "TRECHO_CONFERE", [ev_o])))
        assert r["estado"]["identity"]["status"] == r["estado"]["text"]["status"] == "verified"
        assert "invalidado_por" not in r and "conferencia_veto" not in r


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_formato_misto_com_recibo_vinculado_a_decisao_nao_vetada_continua_indisponivel(tmp_path, monkeypatch, via):
    """Com vínculo histórico explícito: o recibo da outra dimensão é de uma decisão sem vínculo vetado."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        ev = _simples(svc, "ligada")
        d = svc.conn.execute("SELECT id FROM decision WHERE official_id!='tema:14' LIMIT 1").fetchone()[0]
        modelo = svc.conn.execute("SELECT extract_id, nivel_prova FROM decision_document LIMIT 1").fetchone()
        svc.conn.execute(
            "INSERT INTO decision_document(id, decision_id, capture_id, extract_id, kind, text, sha256, nivel_prova, created_at) "
            "VALUES ('DOC-LIGADA', ?, ?, ?, 'ementa', 'x', ?, ?, '2026-12-05 00:00:00')",
            (d, ev["capture_id"], modelo["extract_id"], "b" * 64, modelo["nivel_prova"]))
        assert svc.conn.execute("SELECT 1 FROM decision_document_historico WHERE capture_id=?", (ev["capture_id"],)).fetchone()
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [{"capture_id": veto, **INCOMPLETA}]),
                      text=("verified", "TRECHO_CONFERE", [ev]))
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("outra", ["text", "temporal", "support"])
def test_formato_misto_com_recibo_compartilhado_e_um_so_compromisso_continua_indisponivel(tmp_path, monkeypatch, codigo, outra):
    """Os dois códigos de confirmação, com o MESMO recibo nas duas dimensões (um único compromisso deduplicado)."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "compartilhado")
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", codigo, [ev]),
                                           **{outra: ("verified", _CODIGOS[outra], [ev])}))
        assert svc.conn.execute("SELECT evidencias_compromissos FROM run ORDER BY id DESC LIMIT 1").fetchone()[0].count("hmac") == 1
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_recibo_da_mesma_decisao_mista_e_veto_provado_nao_conferencia_indisponivel(tmp_path, monkeypatch, via):
    """Identidade sem compromisso próprio e outra dimensão com compromisso do recibo permitido da MESMA decisão mista
    (URL real): o recibo é candidato, o veto está provado (motivo `OBTENCAO_EM_CAMINHO_VETADO`, sem `conferencia_veto`)."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (permitido,)).fetchone()[0]
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [{"capture_id": veto, "sha256": "", "url": ""}]),
                      text=("verified", "TRECHO_CONFERE", [t._evidencia(svc, permitido, url)]))
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", "OBTENCAO_EM_CAMINHO_VETADO")
        assert "conferencia_veto" not in out


# ---- Cada compromisso e cada dimensão --------------------------------------------------------------------------------


@pytest.mark.parametrize("ordem", ["valido_primeiro", "valido_depois"])
def test_todo_compromisso_precisa_casar_nao_so_o_primeiro(tmp_path, monkeypatch, ordem):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        valido = _simples(svc, "valido")
        sem_casar = {**_simples(svc, "sem-casar"), "url": "https://exemplo.invalid/divergente"}
        evs = [valido, sem_casar] if ordem == "valido_primeiro" else [sem_casar, valido]
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", "IDENTIDADE_CONFERE", [evs[0]]),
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
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", **{dim: ("verified", _CODIGOS[dim], [sem_casar])}))
        assert r["estado"][dim] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["invalidado_por"] == "0106" and r["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("dim,codigo", [("temporal", "VIGENTE_NA_DATA"), ("support", "SUPORTE_CONFERE"), ("text", "TRECHO_CONFERE")])
def test_dimensao_verified_sozinha_sem_compromisso_nao_fica_verified(tmp_path, monkeypatch, dim, codigo):
    """Só uma dimensão que não é a identidade `verified`, e sem compromisso nenhum: não há o que conferir."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("unknown", "NAO_CONFIRMADO_NO_ACERVO", []),
                      **{dim: ("verified", codigo, [{"capture_id": "CAP-SEM-TRIPLA", **INCOMPLETA}])})
        r = t._estado_publico(svc, run)
        assert r["estado"][dim] == {"status": "unknown", "reason_code": INDISPONIVEL}


def test_dois_compromissos_um_permitido_e_um_vetado_dao_o_veto_provado(tmp_path, monkeypatch):
    """Basta UM compromisso casar com recibo vetado: o veto é provado (não é "todos os compromissos")."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        permitido = _nomeada(svc, "CAP-P", vetada=False)
        vetado = _nomeada(svc, "CAP-V", vetada=True)
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", "IDENTIDADE_CONFERE", [permitido]),
                      text=("verified", "TRECHO_CONFERE", [vetado]))
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}
        assert "conferencia_veto" not in r


# ---- Sem dimensão `verified`: o sinal de auditoria permanece ---------------------------------------------------------


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_sem_dimensao_verified_o_compromisso_vetado_ainda_marca_invalidado_por(tmp_path, monkeypatch, via):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (veto,)).fetchone()[0]
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("unknown", "NAO_CONFIRMADO_NO_ACERVO", [t._evidencia(svc, veto, url)]))
        out = t._registro_por(svc, monkeypatch, via, run)
        assert out["invalidado_por"] == "0106" and "conferencia_veto" not in out
        assert out["estado"]["identity"] == {"status": "unknown", "reason_code": "NAO_CONFIRMADO_NO_ACERVO"}


def test_sem_dimensao_verified_e_sem_vetado_nao_marca_nada(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", identity=("unknown", "NAO_CONFIRMADO_NO_ACERVO", [_simples(svc, "x")])))
        assert "invalidado_por" not in r and "conferencia_veto" not in r


# ---- Varredura das capturas: uma linha ilegível não decide por todas -------------------------------------------------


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
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [ev])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}
        assert "invalidado_por" not in r


def test_captura_ilegivel_nao_marcada_com_compromisso_sem_prova_fica_indisponivel(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        _ruim_nao_marcada(svc, "CAP-RUIM")
        sem_casar = {**_simples(svc, "sem-casar"), "url": "https://exemplo.invalid/divergente"}
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [sem_casar])))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("campo,valor", [("url", b"\xff\xfe"), ("final_url", b"\x80"), ("sha256", b"\x00\x01")])
def test_candidato_vetado_ilegivel_com_evidencia_legitima_ao_lado_continua_indisponivel(tmp_path, monkeypatch, campo, valor):
    """O recibo marcado ilegível não prova ausência de veto nem quando outra evidência, independente e com a URL certa,
    casa com um recibo não vetado."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "independente")
        t._capturas_ruins(svc, campo, valor)
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [ev])))
        assert r["conferencia_veto"] == "indisponivel"
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("usa", ["url_original", "url_final"])
def test_redirecionamento_com_compromisso_da_url_original_segue_verified(tmp_path, monkeypatch, usa):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        cid, final = t._captura_com_redirecionamento(svc, "redir")
        original = svc.conn.execute("SELECT url FROM capture WHERE id=?", (cid,)).fetchone()[0]
        assert original != final
        ev = t._evidencia(svc, cid, original if usa == "url_original" else final)
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [ev])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}


@pytest.mark.parametrize("posicao", ["vetado_antes_do_ilegivel", "vetado_depois_do_ilegivel"])
def test_candidato_ilegivel_nao_esconde_o_veto_provado(tmp_path, monkeypatch, posicao):
    """Desfecho atual: o veto provado vence a indisponibilidade do candidato ilegível, qualquer que seja a ordem."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        t._capturas_ruins(svc, "url", b"\xff\xfe")  # candidato marcado e ilegível, id `CAP-RUIM`
        ev = _nomeada(svc, "CAP-0-VETO" if posicao == "vetado_antes_do_ilegivel" else "CAP-Z-VETO", vetada=True)
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [ev])))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}
        assert "conferencia_veto" not in r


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
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [ev]))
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


@pytest.mark.parametrize("indice", ["sem_indice", "indice_de_cobertura"])
@pytest.mark.parametrize("reverso", ["ON", "OFF"])
def test_varredura_para_de_consumir_linhas_no_casamento(tmp_path, monkeypatch, reverso, indice):
    """Conta as linhas entregues pelo cursor da varredura (por `row_factory`): a última é a que provou o compromisso e
    nenhuma outra é consumida, independente da ordem de leitura e do plano do SQLite."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "primeira")
        modelo = dict(svc.conn.execute("SELECT * FROM capture LIMIT 1").fetchone())
        cols = list(modelo)
        svc.conn.executemany(f"INSERT INTO capture({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [
            tuple(dict(modelo, id=f"CAP-X{i}", fetched_at=f"2026-12-12T00:00:00+00:00#{i}").values()) for i in range(300)])
        if indice == "indice_de_cobertura":  # o plano pode varrer só o índice, em outra ordem
            svc.conn.execute("CREATE INDEX idx_teste_cobertura ON capture(url, final_url, id, sha256)")
        svc.conn.execute(f"PRAGMA reverse_unordered_selects={reverso}")
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [ev]))
        entregues = []
        original = svc.conn.row_factory

        def fabrica(cursor, linha):
            if cursor.description and cursor.description[0][0].startswith("CAST(id AS BLOB)"):
                entregues.append(linha[0].decode("utf-8"))
            return original(cursor, linha) if original else linha

        svc.conn.row_factory = fabrica
        try:
            r = svc.obter_registro(run)
        finally:
            svc.conn.row_factory = original
        assert r["estado"]["identity"]["status"] == "verified"
        assert entregues and entregues[-1] == ev["capture_id"]
        assert entregues.count(ev["capture_id"]) == 1  # a última linha entregue é a do casamento: o resto não foi consumido


# ---- Controles positivos pelo fluxo real: confirmações que nunca criam `decision_document` ---------------------------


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


# ---- Limites declarados do formato legado ----------------------------------------------------------------------------


def test_evidencia_de_dimensao_unknown_nao_mascara_identidade_vetada(tmp_path, monkeypatch):
    """Identidade `verified` com tripla incompleta de recibo vetado e evidência completa e permitida numa dimensão `unknown`:
    os compromissos são os de um registro legítimo, mas o `result_json` difere dele pelo estado e pelo `reason_code` da dimensão
    de texto. Nenhum produtor ordinário grava essa forma (texto, vigência e suporte ficam `not_assessed`): a conferência a recusa."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        r = t._estado_publico(svc, _gravar_dimensoes(
            svc, "sem_conteudo", identity=("verified", DECISAO, [{"capture_id": veto, **INCOMPLETA}]),
            text=("unknown", "TRECHO_NAO_CONFERE", [_simples(svc, "outra")])))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["invalidado_por"] == "0106" and r["conferencia_veto"] == "indisponivel"


def test_limite_declarado_duas_evidencias_na_identidade_uma_incompleta_e_vetada_outra_permitida(tmp_path, monkeypatch):
    """LIMITE DECLARADO: duas evidências na identidade (uma incompleta e vetada, sem compromisso; outra completa e
    permitida) têm os mesmos compromissos de um registro legítimo de uma só evidência e ficam `verified`."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        r = t._estado_publico(svc, _gravar_dimensoes(
            svc, "sem_conteudo", identity=("verified", PROCESSO, [{"capture_id": veto, **INCOMPLETA}, _simples(svc, "outra")])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": PROCESSO}


@pytest.mark.parametrize("posicao", ["evidencia_na_raiz", "ultima_versao_oficial_anterior", "cadeia_alteracoes",
                                     "dimensao_not_assessed", "segunda_evidencia_da_identidade"])
def test_limite_declarado_evidencia_permitida_em_outra_posicao_nao_se_distingue_do_registro_legitimo(tmp_path, monkeypatch, posicao):
    """LIMITE DECLARADO: o formato legado não guarda a posição dos compromissos, e `persistir_resultado` também os coleta da
    raiz (`evidencia`), de `ultima_versao_oficial_anterior` e de `cadeia_alteracoes`. Identidade `verified` com tripla
    incompleta de recibo vetado e a evidência permitida em qualquer dessas posições grava os mesmos compromissos de um
    registro legítimo de uma só evidência: fica `verified`, e não se distingue só pelo formato legado."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        ev = _simples(svc, "permitida")
        vetada = {"capture_id": veto, **INCOMPLETA}
        extra = {}
        identidade = [vetada]
        if posicao == "evidencia_na_raiz":
            extra = {"evidencia": ev}
        elif posicao == "ultima_versao_oficial_anterior":
            extra = {"ultima_versao_oficial_anterior": {"evidencia": ev}}
        elif posicao == "cadeia_alteracoes":
            extra = {"cadeia_alteracoes": [{"evidencia": ev}]}
        elif posicao == "dimensao_not_assessed":
            extra = {"text": {"status": "not_assessed", "reason_code": "SEM_TRECHO", "evidence": [ev]}}
        else:
            identidade = [vetada, ev]
        r = t._estado_publico(svc, _gravar_resultado(svc, "sem_conteudo", _resultado(identidade, **extra)))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}
        legitimo = t._estado_publico(svc, _gravar_resultado(svc, "sem_conteudo", _resultado([ev])))
        assert legitimo["estado"]["identity"] == r["estado"]["identity"]


@pytest.mark.parametrize("posicao", ["evidencia_na_raiz", "ultima_versao_oficial_anterior", "cadeia_alteracoes",
                                     "dimensao_not_assessed", "segunda_evidencia_da_identidade"])
def test_limite_declarado_registro_forjado_e_identico_byte_a_byte_ao_legitimo_do_fluxo_real(tmp_path, monkeypatch, posicao, proibir_rede):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        monkeypatch.delenv("FV_OFFLINE", raising=False)
        conector = _stf(True)
        monkeypatch.setattr(svc, "_get", lambda nome: conector)
        legitimo = svc.verificar_citacao("ADI 7654")
        assert legitimo["identity"]["status"] == "verified" and legitimo["identity"]["reason_code"] == DECISAO
        assert proibir_rede == []
        ev = dict(legitimo["identity"]["evidence"][0])
        forjado = copy.deepcopy({k: v for k, v in legitimo.items() if k != "run_id"})
        vetada = {"capture_id": veto, **INCOMPLETA}
        forjado["identity"]["evidence"] = [vetada]
        if posicao == "evidencia_na_raiz":
            forjado["evidencia"] = ev
        elif posicao == "ultima_versao_oficial_anterior":
            forjado["ultima_versao_oficial_anterior"] = {"evidencia": ev}
        elif posicao == "cadeia_alteracoes":
            forjado["cadeia_alteracoes"] = [{"evidencia": ev}]
        elif posicao == "dimensao_not_assessed":
            forjado["text"]["evidence"] = [ev]
        else:
            forjado["identity"]["evidence"] = [vetada, ev]
        token = politica_atual.set("sem_conteudo")
        try:
            run = persistir_resultado(svc.conn, "ADI 7654", None, None, "literal", forjado)
        finally:
            politica_atual.reset(token)
        colunas = "request_json, result_json, evidencias_compromissos"
        a = tuple(svc.conn.execute(f"SELECT {colunas} FROM run WHERE id=?", (legitimo["run_id"],)).fetchone())
        b = tuple(svc.conn.execute(f"SELECT {colunas} FROM run WHERE id=?", (run,)).fetchone())
        assert a == b  # byte a byte: nada no registro gravado distingue o forjado do legítimo
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}


# ---- Política `completo`: recibo existente, ordem de leitura e veto provado ------------------------------------------


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("politica", ["completo", "sem_conteudo"])
@pytest.mark.parametrize("caso", ["lista_vazia", "capture_id_vazio", "capture_id_inexistente"])
def test_confirmacao_de_decisao_sem_recibo_recuperavel_e_existente_fica_indisponivel(tmp_path, monkeypatch, politica, caso, codigo):
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")  # há marca no acervo
        evid = {"lista_vazia": [], "capture_id_vazio": [{"capture_id": "", "sha256": "a" * 64, "url": "https://exemplo.invalid/x"}],
                "capture_id_inexistente": [{"capture_id": "CAP-NAO-EXISTE", "sha256": "a" * 64, "url": "https://exemplo.invalid/x"}]}[caso]
        r = t._estado_publico(svc, _gravar_dimensoes(svc, politica, identity=("verified", codigo, evid)))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["conferencia_veto"] == "indisponivel" and r["invalidado_por"] == "0106"


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
def test_completo_confirmacao_ordinaria_com_recibo_existente_segue_verified(tmp_path, monkeypatch, codigo):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "completo", identity=("verified", codigo, [_simples(svc, "ordinaria")])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": codigo}
        assert "invalidado_por" not in r and "conferencia_veto" not in r


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("ordem", ["vetada_primeiro", "vetada_depois"])
@pytest.mark.parametrize("outra", ["inexistente", "vazia"])
def test_completo_veto_provado_tem_precedencia_sobre_evidencia_sem_recibo(tmp_path, monkeypatch, via, codigo, ordem, outra):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (veto,)).fetchone()[0]
        evs = [t._evidencia(svc, veto, url), INEXISTENTE if outra == "inexistente" else {}]
        run = _gravar_resultado(svc, "completo", _resultado(evs if ordem == "vetada_primeiro" else evs[::-1], codigo))
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "completo", VETADO)
        assert "conferencia_veto" not in out


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("ordem", ["valida_primeiro", "valida_depois"])
@pytest.mark.parametrize("invalida", ["inexistente", "vazia", "capture_id_vazio"])
def test_completo_uma_evidencia_valida_e_uma_invalida_fica_indisponivel(tmp_path, monkeypatch, codigo, ordem, invalida):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ruim = {"inexistente": INEXISTENTE, "vazia": {}, "capture_id_vazio": {**INEXISTENTE, "capture_id": ""}}[invalida]
        evs = [_simples(svc, "valida"), ruim]
        r = t._estado_publico(svc, _gravar_resultado(svc, "completo", _resultado(evs if ordem == "valida_primeiro" else evs[::-1], codigo)))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
def test_completo_duas_evidencias_validas_e_existentes_seguem_verified(tmp_path, monkeypatch, codigo):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar_resultado(svc, "completo", _resultado([_simples(svc, "um"), _simples(svc, "dois")], codigo)))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": codigo}
        assert "invalidado_por" not in r and "conferencia_veto" not in r


@pytest.mark.parametrize("vetada_primeiro", [True, False])
def test_completo_ordem_dos_recibos_e_deterministica_com_decision_id_ilegivel(tmp_path, monkeypatch, vetada_primeiro):
    """Recibo vetado e recibo legível com `decision_id` ilegível no histórico: os recibos são lidos em ordem de id, então o
    desfecho é sempre o mesmo para os mesmos dados (vetado se o vetado vem antes; indisponível se o ilegível vem antes)."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev_veto = _nomeada(svc, "CAP-0-VETO" if vetada_primeiro else "CAP-9-VETO", vetada=True)
        ev_ruim = _nomeada(svc, "CAP-9-RUIM" if vetada_primeiro else "CAP-0-RUIM", vetada=False)
        svc.conn.execute("INSERT INTO decision_document_historico(decision_id, capture_id) VALUES (CAST(x'ff' AS TEXT), ?)",
                         (ev_ruim["capture_id"],))
        run = _gravar_resultado(svc, "completo", _resultado([ev_veto, ev_ruim], DECISAO))
        r = t._estado_publico(svc, run)
        motivo = VETADO if vetada_primeiro else INDISPONIVEL
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": motivo}


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("ordem_da_lista", ["permitida_primeiro", "vetada_primeiro"])
@pytest.mark.parametrize("ordem_de_id", ["vetada_antes", "vetada_depois"])
def test_completo_dois_recibos_existentes_um_permitido_e_um_vetado_nunca_fica_verified(tmp_path, monkeypatch, codigo, ordem_da_lista, ordem_de_id):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        vetada = _nomeada(svc, "CAP-0-V" if ordem_de_id == "vetada_antes" else "CAP-9-V", vetada=True)
        permitida = _nomeada(svc, "CAP-9-P" if ordem_de_id == "vetada_antes" else "CAP-0-P", vetada=False)
        evs = [permitida, vetada] if ordem_da_lista == "permitida_primeiro" else [vetada, permitida]
        r = t._estado_publico(svc, _gravar_resultado(svc, "completo", _resultado(evs, codigo)))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}


def test_completo_recibos_sao_examinados_em_ordem_de_id(tmp_path, monkeypatch):
    """Seis recibos permitidos, em ordem de lista embaralhada: a sequência de ids examinados é exatamente a ordenada."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        nomes = ["CAP-4", "CAP-1", "CAP-6", "CAP-3", "CAP-5", "CAP-2"]
        evs = [_nomeada(svc, n, vetada=False) for n in nomes]
        run = _gravar_resultado(svc, "completo", _resultado(evs, DECISAO))
        vistos = []
        real = svc._recibo_vetado
        svc._recibo_vetado = lambda cid: (vistos.append(cid), real(cid))[1]
        try:
            r = t._estado_publico(svc, run)
        finally:
            del svc._recibo_vetado
        assert r["estado"]["identity"]["status"] == "verified"
        assert vistos[:6] == sorted(nomes)


@pytest.mark.parametrize("reverso", ["ON", "OFF"])
def test_completo_vinculos_do_recibo_sao_examinados_em_ordem_de_decision_id(tmp_path, monkeypatch, reverso):
    """Recibo permitido da decisão mista (decisão com vínculo vetado) e um vínculo histórico extra, do MESMO recibo, com
    `decision_id` ilegível: o veto é provado antes do vínculo ilegível, nas duas ordens de leitura."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        _veto, permitido, _ = t._misto(svc, "inteiro_teor")
        svc.conn.execute("INSERT INTO decision_document_historico(decision_id, capture_id) VALUES (CAST(x'ff' AS TEXT), ?)", (permitido,))
        svc.conn.execute(f"PRAGMA reverse_unordered_selects={reverso}")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (permitido,)).fetchone()[0]
        run = _gravar_resultado(svc, "completo", _resultado([t._evidencia(svc, permitido, url)], DECISAO))
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
def test_completo_evidencia_completa_permitida_ao_lado_de_incompleta_vetada_nao_fica_verified(tmp_path, monkeypatch, codigo):
    """`evidencias_claro` só traz a tripla completa; o recibo da evidência incompleta vem de `result_json`: os dois conjuntos
    se unem (não se escolhe um)."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        run = _gravar_resultado(svc, "completo", _resultado([{"capture_id": veto, **INCOMPLETA}, _simples(svc, "permitida")], codigo))
        r = t._estado_publico(svc, run)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}


# ---- Codificação do banco --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("resposta", ["DENY", "IGNORE"])
def test_codificacao_do_banco_indeterminada_e_conferencia_indisponivel(tmp_path, monkeypatch, resposta):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [_simples(svc, "legitima")]))
        negar = sqlite3.SQLITE_DENY if resposta == "DENY" else sqlite3.SQLITE_IGNORE

        def autorizador(acao, arg1, arg2, banco, origem):
            return negar if acao == sqlite3.SQLITE_PRAGMA and str(arg1).lower() == "encoding" else sqlite3.SQLITE_OK

        svc.conn.set_authorizer(autorizador)
        try:
            r = svc.obter_registro(run)  # não levanta
        finally:
            svc.conn.set_authorizer(None)
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("codificacao", ["UTF-16le", "UTF-16be"])
def test_banco_em_utf16_confere_capturas_com_url_nao_ascii(tmp_path, monkeypatch, codificacao):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    db = sqlite3.connect(str(tmp_path / "verifica.sqlite3"))
    db.execute(f"PRAGMA encoding='{codificacao}'")
    db.execute("CREATE TABLE fixa_codificacao(x)")  # a codificação só vale antes da primeira tabela
    db.commit()
    db.close()
    from freoa_verifica.service import Verifica
    with Verifica(tmp_path) as svc:
        assert svc.conn.execute("PRAGMA encoding").fetchone()[0].upper().replace("-", "") == codificacao.upper().replace("-", "")
        svc.conn.execute("INSERT OR IGNORE INTO source(id,authority,profile,hosts_json) VALUES ('stj','STJ','stj','[]')")
        vetada = t.repo.save_capture(svc.conn, t._resposta("https://exemplo.invalid/api/x", "https://exemplo.invalid/api/x", b"v"),
                                     "stj", home=svc.home)
        svc.conn.execute("INSERT OR IGNORE INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (vetada,))  # há marca no acervo
        url = "https://exemplo.invalid/ação-ß"
        cid = t.repo.save_capture(svc.conn, t._resposta(url, url, "ação".encode()), "stj", home=svc.home)
        r = t._estado_publico(svc, _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [t._evidencia(svc, cid, url)])))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": DECISAO}
        assert "invalidado_por" not in r


# ---- Confirmação múltipla: uma evidência por julgado -----------------------------------------------------------------


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_confirmacao_multipla_real_com_marca_no_acervo_segue_verified(tmp_path, monkeypatch, politica, proibir_rede):
    svc, r = _confirmacao_multipla(tmp_path, monkeypatch, politica)
    with svc:
        lido = t._estado_publico(svc, r["run_id"])
        assert lido["estado"]["identity"] == {"status": "verified", "reason_code": MAIS_DE_UM}
        assert "invalidado_por" not in lido and "conferencia_veto" not in lido
        assert proibir_rede == []


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("vetado", [0, 1])
def test_confirmacao_multipla_com_um_recibo_depois_vetado_nao_fica_verified(tmp_path, monkeypatch, politica, vetado, proibir_rede):
    svc, r = _confirmacao_multipla(tmp_path, monkeypatch, politica)
    with svc:
        cid = r["identity"]["evidence"][vetado]["capture_id"]
        svc.conn.execute("INSERT INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
        lido = t._estado_publico(svc, r["run_id"])
        assert lido["estado"]["identity"] == {"status": "unknown", "reason_code": VETADO}
        assert lido["invalidado_por"] == "0106"


def test_confirmacao_multipla_com_um_julgado_ja_vetado_antes_da_verificacao_nunca_afirma_o_vetado(tmp_path, monkeypatch, proibir_rede):
    """Com o acervo apenas (sem recoleta), julgado com vínculo vetado é AUSENTE (0106): a verificação nova nunca traz o
    recibo vetado, qualquer que seja o desfecho para o julgado restante."""
    monkeypatch.setenv("FV_REGISTRO", "completo")
    svc, _con = _stj_com(tmp_path, monkeypatch, "completo", ITENS_MULTIPLA, ["dup-1", "dup-2"])
    with svc:
        cid = svc.conn.execute("SELECT dd.capture_id FROM decision_document dd JOIN decision d ON d.id=dd.decision_id "
                               "WHERE d.official_id='dup-2'").fetchone()[0]
        svc.conn.execute("INSERT INTO capture_marca(capture_id, marca) VALUES (?, 'api')", (cid,))
        monkeypatch.setenv("FV_OFFLINE", "1")
        ident = svc.verificar_citacao(CITACAO_MULTIPLA)["identity"]
        assert cid not in [e.get("capture_id") for e in ident.get("evidence") or []]
        assert "local://stj/dup-2" not in str(ident.get("evidence"))


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("posicao", [0, 1])
def test_confirmacao_multipla_com_evidencia_irrecuperavel_fica_indisponivel(tmp_path, monkeypatch, politica, posicao, proibir_rede):
    """A mesma resposta real, com UMA das evidências trocada por recibo inexistente: recusa (não é `verified`)."""
    svc, r = _confirmacao_multipla(tmp_path, monkeypatch, politica)
    with svc:
        forjado = copy.deepcopy({k: v for k, v in r.items() if k != "run_id"})
        forjado["identity"]["evidence"][posicao] = {"capture_id": "CAP-NAO-EXISTE", "sha256": "a" * 64,
                                                    "url": "https://exemplo.invalid/x"}
        token = politica_atual.set(politica)
        try:
            run = persistir_resultado(svc.conn, CITACAO_MULTIPLA, None, None, "literal", forjado)
        finally:
            politica_atual.reset(token)
        lido = t._estado_publico(svc, run)
        assert lido["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


# ---- Confirmação de decisão fora do que o fluxo ordinário grava (recusa pelo próprio formato) -------------------------

_FORA_DE_NOT_ASSESSED = [("text", "unavailable", "EVIDENCIA_INDISPONIVEL"), ("text", "unknown", "TRECHO_NAO_CONFERE"),
                         ("temporal", "unknown", "SEM_FUNDAMENTO"), ("temporal", "unavailable", "FONTE_INDISPONIVEL"),
                         ("support", "unknown", "SUPORTE_NAO_CONFERE"), ("support", "unavailable", "FONTE_INDISPONIVEL")]


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("dim,status,motivo", _FORA_DE_NOT_ASSESSED)
def test_confirmacao_de_decisao_com_dimensao_fora_de_not_assessed_e_recusada(tmp_path, monkeypatch, via, codigo, dim, status, motivo):
    """Texto, vigência e suporte `not_assessed` é o que o fluxo ordinário grava; qualquer outro estado, mesmo sem ser `verified`
    e com todos os compromissos casando com recibos não vetados, é forma sintética: a conferência fica indisponível."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "ident")  # a mesma evidência nas duas dimensões: um só compromisso, e só o estado decide
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", codigo, [ev]), **{dim: (status, motivo, [ev])})
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)
        assert out["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("dim", ["text", "temporal", "support"])
@pytest.mark.parametrize("forma", ["ausente", "status_nulo", "status_lista", "status_numero", "status_objeto"])
def test_confirmacao_de_decisao_com_dimensao_ausente_ou_ilegivel_e_recusada_sem_excecao(tmp_path, monkeypatch, codigo, dim, forma):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        resultado = _resultado([_simples(svc, "ident")], codigo)
        if forma == "ausente":
            del resultado[dim]
        else:
            resultado[dim]["status"] = {"status_nulo": None, "status_lista": ["not_assessed"], "status_numero": 7,
                                        "status_objeto": {"x": 1}}[forma]
        r = t._estado_publico(svc, _gravar_resultado(svc, "sem_conteudo", resultado))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        assert r["conferencia_veto"] == "indisponivel"


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("dim", ["text", "temporal", "support"])
def test_confirmacao_de_decisao_com_dimensao_nao_objeto_nao_levanta_excecao(tmp_path, monkeypatch, codigo, dim):
    """Mesmo recebendo diretamente uma dimensão que não é objeto, o auxiliar devolve conferência indisponível sem levantar exceção."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        ev = _simples(svc, "ident")
        res = {**{d: {"status": v["status"], "reason_code": v["reason_code"]}
                  for d, v in _resultado([ev], codigo).items()}, "registro": "sem_conteudo"}

        def compromisso(_conn, _tipo, texto):  # determinístico: o recibo permitido casa, e só o formato pode recusar
            return hashlib.sha256(texto.encode()).hexdigest()
        gravado = compromisso(None, "evidencia", json.dumps(
            {k: ev[k] for k in ("capture_id", "sha256", "url")}, ensure_ascii=False, sort_keys=True))
        assert svc._registro_com_vinculo_vetado(
            {"result": res, "compromissos": [gravado], "request": {"trecho_sha256": None}}, "sem_conteudo", compromisso) is False
        campos = {"result": {**res, dim: "texto"}, "compromissos": [gravado], "request": {"trecho_sha256": None}}
        assert svc._registro_com_vinculo_vetado(campos, "sem_conteudo", compromisso) is None


@pytest.mark.parametrize("codigo", [[DECISAO], {"x": DECISAO}, None, 7])
@pytest.mark.parametrize("quantas", [1, 2])
def test_identidade_verified_com_codigo_que_nao_e_texto_fica_indisponivel(tmp_path, monkeypatch, codigo, quantas):
    """Evidências completas e permitidas: o código ilegível não permite descartar a confirmação de decisão nem conferir a contagem."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        evidencias = [_simples(svc, nome) for nome in ("um", "dois")[:quantas]]
        r = t._estado_publico(svc, _gravar_resultado(svc, "sem_conteudo", _resultado(evidencias, codigo)))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("trecho", [None, "texto"])
def test_confirmacao_ordinaria_com_dimensoes_not_assessed_de_qualquer_motivo_segue_verified(tmp_path, monkeypatch, politica, codigo, trecho):
    """Em sem_conteudo o motivo precisa corresponder ao trecho; completo conserva a regra anterior."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        resultado = _resultado([_simples(svc, "ident")], codigo)
        resultado["text"]["reason_code"] = "CONFRONTO_DE_DECISAO_NAO_REALIZADO"
        r = t._estado_publico(svc, _gravar_resultado(svc, politica, resultado, trecho))
        if politica == "sem_conteudo" and trecho is None:
            assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}
        else:
            assert r["estado"]["identity"] == {"status": "verified", "reason_code": codigo}
            assert "invalidado_por" not in r and "conferencia_veto" not in r


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
def test_decisao_confirmada_com_dois_recibos_distintos_na_identidade_e_recusada(tmp_path, monkeypatch, via):
    """`DECISAO_CONFIRMADA_NA_CAPTURA` traz uma só evidência (o fluxo ordinário grava um compromisso): dois recibos distintos
    na identidade, ambos permitidos e casando, não são o formato ordinário."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        run = _gravar_dimensoes(svc, "sem_conteudo", identity=("verified", DECISAO, [_simples(svc, "um"), _simples(svc, "dois")]))
        assert len(svc.conn.execute("SELECT evidencias_compromissos FROM run WHERE id=?", (run,)).fetchone()[0].split("hmac1")) == 3
        out = t._registro_por(svc, monkeypatch, via, run)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)
        assert out["conferencia_veto"] == "indisponivel"


def test_decisao_confirmada_com_dois_recibos_um_deles_de_outra_dimensao_e_recusada(tmp_path, monkeypatch):
    """O compromisso extra pode vir de qualquer posição (`evidencia` na raiz, por exemplo): o número gravado é 2."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar_resultado(svc, "sem_conteudo", _resultado(
            [_simples(svc, "um")], evidencia=_simples(svc, "dois"))))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": INDISPONIVEL}


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_confirmacao_multipla_com_dois_recibos_distintos_segue_verified(tmp_path, monkeypatch, politica):
    """Os dois recibos distintos só são recusados com o código de decisão única: o de processo (por julgado) fica como estava."""
    monkeypatch.setenv("FV_REGISTRO", politica)
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar_resultado(svc, politica, _resultado([_simples(svc, "um"), _simples(svc, "dois")], PROCESSO)))
        assert r["estado"]["identity"] == {"status": "verified", "reason_code": PROCESSO}
        assert "invalidado_por" not in r and "conferencia_veto" not in r


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("forma", ["text_unavailable", "temporal_unknown", "dimensao_ausente", "dois_recibos"])
def test_veto_provado_tem_precedencia_sobre_a_recusa_do_formato(tmp_path, monkeypatch, via, codigo, forma):
    """Com compromisso casando com recibo vetado o desfecho é `OBTENCAO_EM_CAMINHO_VETADO` (sem `conferencia_veto`), mesmo que o
    formato também seja recusado (dois recibos só o são com o código de decisão única)."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        veto, _permitido, _ = t._misto(svc, "inteiro_teor")
        url = svc.conn.execute("SELECT url FROM capture WHERE id=?", (veto,)).fetchone()[0]
        vetada = t._evidencia(svc, veto, url)
        resultado = _resultado([vetada, _simples(svc, "outra")] if forma == "dois_recibos" else [vetada], codigo)
        if forma == "text_unavailable":
            resultado["text"]["status"] = "unavailable"
        elif forma == "temporal_unknown":
            resultado["temporal"]["status"] = "unknown"
        elif forma == "dimensao_ausente":
            del resultado["support"]
        out = t._registro_por(svc, monkeypatch, via, _gravar_resultado(svc, "sem_conteudo", resultado))
        t._sem_verified(out, "sem_conteudo", VETADO)
        assert "conferencia_veto" not in out


def test_recusa_do_formato_so_vale_com_identidade_verified(tmp_path, monkeypatch):
    """Identidade que não é `verified`: nada a rebaixar na identidade, e o formato das outras dimensões não a recusa."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        t._misto(svc, "ementa")
        r = t._estado_publico(svc, _gravar_dimensoes(
            svc, "sem_conteudo", identity=("unknown", "NAO_CONFIRMADO_NO_ACERVO", [_simples(svc, "x")]),
            text=("unavailable", "EVIDENCIA_INDISPONIVEL", [])))
        assert r["estado"]["identity"] == {"status": "unknown", "reason_code": "NAO_CONFIRMADO_NO_ACERVO"}
        assert r["estado"]["text"] == {"status": "unavailable", "reason_code": "EVIDENCIA_INDISPONIVEL"}
        assert "invalidado_por" not in r and "conferencia_veto" not in r


# ---- marcar1: falha de leitura da marca e preservação do resultado no adiamento -------------------------------------

def _marcar1_ler(svc, monkeypatch, via, run, autorizar=None, leituras=None):
    # Os adaptadores abrem outro serviço: injetar na conexão que efetivamente lê o registro.
    original = type(svc).obter_registro

    def ler(self, *args, **kwargs):
        if autorizar is not None:
            self.conn.set_authorizer(autorizar)
        if leituras is not None:
            self.conn.set_trace_callback(lambda sql: leituras.append(sql)
                                        if sql == "SELECT 1 FROM capture_marca LIMIT 1" else None)
        try:
            return original(self, *args, **kwargs)
        finally:
            self.conn.set_authorizer(None)
            self.conn.set_trace_callback(None)

    monkeypatch.setattr(type(svc), "obter_registro", ler)
    return t._registro_por(svc, monkeypatch, via, run)


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("forma", ["request_json", "result_json", "evidencias_compromissos", "request_ilegivel", "dimensao"])
def test_marcar1_registro_invalido_com_leitura_da_marca_negada(tmp_path, monkeypatch, via, codigo, forma):
    """Matriz sintética do D5: três BLOBs, requisição ilegível e dimensão não objeto, com MAC original."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        _nomeada(svc, "marcada", vetada=True)
        run = _gravar_resultado(svc, "sem_conteudo", _resultado([_simples(svc, "permitida")], codigo))
        svc.conn.execute("DROP TRIGGER run_no_update")
        if forma in ("request_json", "result_json", "evidencias_compromissos"):
            svc.conn.execute(f"UPDATE run SET {forma}=CAST({forma} AS BLOB) WHERE id=?", (run,))
        elif forma == "request_ilegivel":
            svc.conn.execute("UPDATE run SET request_json='{' WHERE id=?", (run,))
        else:
            res = json.loads(svc.conn.execute("SELECT result_json FROM run WHERE id=?", (run,)).fetchone()[0])
            res["text"] = []
            svc.conn.execute("UPDATE run SET result_json=? WHERE id=?", (json.dumps(res), run))
        svc.conn.commit()
        negadas = []

        def autorizar(op, tabela, *_args):
            if op == sqlite3.SQLITE_READ and tabela == "capture_marca":
                negadas.append(tabela)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        out = _marcar1_ler(svc, monkeypatch, via, run, autorizar=autorizar)
        assert negadas
        assert out["estado"] is None
        assert out["integridade"] == {"algoritmo": "hmac-sha256", "confere": False, "motivo": "ESTRUTURA_INVALIDA"}


@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
def test_marcar1_registro_valido_propaga_falha_da_marca(tmp_path, monkeypatch, codigo):
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        _nomeada(svc, "marcada", vetada=True)
        run = _gravar_resultado(svc, "sem_conteudo", _resultado([_simples(svc, "permitida")], codigo))
        assert svc.obter_registro(run)["estado"]["identity"]["status"] == "verified"
        svc.conn.set_authorizer(lambda op, tabela, *_args: sqlite3.SQLITE_DENY
                                if op == sqlite3.SQLITE_READ and tabela == "capture_marca" else sqlite3.SQLITE_OK)
        try:
            with pytest.raises(sqlite3.Error, match="not authorized|prohibited"):
                svc.obter_registro(run)
        finally:
            svc.conn.set_authorizer(None)


@pytest.mark.parametrize("via", ["python", "mcp", "rest"])
@pytest.mark.parametrize("codigo", [DECISAO, PROCESSO])
@pytest.mark.parametrize("forma", ["request_ilegivel", "dimensao"])
def test_marcar1_marca_removida_no_adiamento_nao_confirma(tmp_path, monkeypatch, via, codigo, forma):
    """Registro sintético autenticado; remoção determinística após a consulta do chamador e antes do auxiliar."""
    monkeypatch.setenv("FV_REGISTRO", "sem_conteudo")
    with t._acervo_stj(tmp_path, monkeypatch) as svc:
        _nomeada(svc, "marcada", vetada=True)
        run = _gravar_resultado(svc, "sem_conteudo", _resultado([_simples(svc, "permitida")], codigo))
        if forma == "request_ilegivel":
            _reescrever_com_mac(svc, run, "request_json", "{")
        else:
            res = json.loads(svc.conn.execute("SELECT result_json FROM run WHERE id=?", (run,)).fetchone()[0])
            res["text"] = []
            _reescrever_com_mac(svc, run, "result_json", json.dumps(res))
        original = type(svc)._registro_com_vinculo_vetado
        leituras = []

        def remover_e_conferir(self, *args, **kwargs):
            assert self.conn.execute("SELECT count(*) FROM capture_marca").fetchone()[0] > 0
            self.conn.execute("DELETE FROM capture_marca")
            self.conn.commit()
            return original(self, *args, **kwargs)

        monkeypatch.setattr(type(svc), "_registro_com_vinculo_vetado", remover_e_conferir)
        out = _marcar1_ler(svc, monkeypatch, via, run, leituras=leituras)
        t._sem_verified(out, "sem_conteudo", INDISPONIVEL)
        assert out["conferencia_veto"] == "indisponivel"
        assert len(leituras) == 1
