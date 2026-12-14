"""Rodada 9 do PR #149: conflito de identidade da captura é indisponibilidade (nunca falha de parse nem
confirmação parcial) e `capture_id` não textual no registro autenticado não estoura."""
from __future__ import annotations

import hashlib

import pytest

from freoa_verifica.citation import DecisionKey
from freoa_verifica.connectors.base import Candidate, ParsedDecision, Unavailable
from freoa_verifica.service import Verifica
from freoa_verifica.store import repo
from freoa_verifica.transport import Response

QUANDO = "2026-12-12T00:00:00+00:00"
PROCESSO = "RJ2020/1234"


def _resp(n, final=None):
    corpo = f"julgado {n} do PAS {PROCESSO}".encode()
    url = f"https://conteudo.cvm.gov.br/decisoes/2020/2020010{n}_D{n}.html"
    return Response(url, final or url, 200, {}, corpo, hashlib.sha256(corpo).hexdigest(), QUANDO, [], "text/html")


class _Cvm:
    id = "cvm_colegiado"
    authority = "CVM"
    hosts = frozenset({"conteudo.cvm.gov.br"})

    def search(self, q, limite=10, **filtros):
        return [Candidate(self.id, f"d{n}", f"julgado {n}", _resp(n).url, metadata={}) for n in (1, 2)]

    def fetch(self, cand):
        return _resp(int(cand.key[1:]))

    def parse(self, resp):
        n = resp.body.split()[1].decode()
        return ParsedDecision("cvm_colegiado", "decisao_colegiado_cvm", "CVM", resp.url, ementa=f"ementa {n}",
                              text=f"ementa {n}", judgment_date=f"2020-01-0{n}", class_name="PAS",
                              metadata={"processo": PROCESSO})


def _svc(tmp_path, monkeypatch):
    monkeypatch.delenv("FV_OFFLINE", raising=False)
    svc = Verifica(tmp_path)
    monkeypatch.setattr(svc, "_get", lambda nome: _Cvm())
    svc.conn.execute("INSERT OR IGNORE INTO source(id, authority, profile, hosts_json) VALUES (?,?,?,?)",
                     ("cvm_colegiado", "CVM", "cvm_colegiado", "[]"))
    return svc


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("posicao", [1, 2])
def test_conflito_de_captura_na_cvm_deixa_indisponivel_e_nao_deixa_decisao_parcial(tmp_path, monkeypatch, politica, posicao):
    monkeypatch.setenv("FV_REGISTRO", politica)
    with _svc(tmp_path, monkeypatch) as svc:
        repo.save_capture(svc.conn, _resp(posicao, final="https://conteudo.cvm.gov.br/outro-final"), "cvm_colegiado",
                          home=svc.home)  # a mesma chave de deduplicação, com URL final divergente
        chave = DecisionKey("cvm", "PAS", PROCESSO)
        for _ in range(2):  # repetir a consulta não promove a decisão que sobrou
            status, ev = svc._confirm_decision(chave)
            assert status == "indisponivel"
            assert (ev or {}).get("motivo") == "captura_conflito_identidade"
            assert svc.conn.execute("SELECT COUNT(*) FROM decision_document").fetchone()[0] == 0


def test_sem_conflito_a_cvm_confirma_todos_os_julgados(tmp_path, monkeypatch):
    with _svc(tmp_path, monkeypatch) as svc:
        status, _ev = svc._confirm_decision(DecisionKey("cvm", "PAS", PROCESSO))
        assert status == "processo_confirmado"
        assert svc.conn.execute("SELECT COUNT(DISTINCT decision_id) FROM decision_document").fetchone()[0] == 2


def test_indexador_converte_conflito_em_unavailable(tmp_path, monkeypatch):
    with _svc(tmp_path, monkeypatch) as svc:
        repo.save_capture(svc.conn, _resp(1, final="https://conteudo.cvm.gov.br/outro"), "cvm_colegiado", home=svc.home)
        cand = _Cvm().search("x")[0]
        with pytest.raises(Unavailable):
            svc._index_candidate_juris(_Cvm(), cand)
        with pytest.raises(Unavailable):
            svc._guardar_captura(_resp(1), "cvm_colegiado")


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("ilegivel", [1, True, [1], {"a": 1}])
def test_capture_id_nao_textual_no_registro_autenticado_fica_indisponivel(tmp_path, monkeypatch, politica, ilegivel):
    from tests.test_stj_portal_0106 import _acervo_stj, _gravar_registro, _misto, _estado_publico
    monkeypatch.setenv("FV_REGISTRO", politica)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")  # há marca no acervo
        run = _gravar_registro(svc, politica, [{"capture_id": ilegivel, "sha256": "", "url": ""}],
                               identity=("verified", ["DECISAO_CONFIRMADA_NA_CAPTURA"]))
        r = _estado_publico(svc, run)  # não levanta AttributeError nem erro do SQLite
        assert r["conferencia_veto"] == "indisponivel"
        assert r["estado"]["identity"]["status"] == "unknown"
        if politica == "completo":
            assert not any(isinstance(e, dict) and e.get("capture_id") == ilegivel for e in r["evidencias"] or [])


# --- busca textual (sem pré-admissão: respeita o corte), filtros após indexação parcial e `capture_id` vazio não textual ---


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
def test_busca_textual_com_conflito_declara_indisponibilidade_e_mantem_o_valido(tmp_path, monkeypatch, politica):
    # r11: a busca respeita o corte e indexa o que é válido; o conflito do 2º julgado vira indisponibilidade declarada.
    monkeypatch.setenv("FV_REGISTRO", politica)
    with _svc(tmp_path, monkeypatch) as svc:
        repo.save_capture(svc.conn, _resp(2, final="https://conteudo.cvm.gov.br/outro-final"), "cvm_colegiado",
                          home=svc.home)  # colisão no segundo julgado
        r = svc.pesquisar_jurisprudencia("ementa", tribunais=["CVM"], limite=10)
        assert r["fontes"]["cvm_colegiado"]["status"] == "unavailable"
        assert len(r["itens"]) == 1


class _CvmFalha(_Cvm):
    def fetch(self, cand):
        if cand.key == "d2":
            raise Unavailable("http_404")
        return super().fetch(cand)


@pytest.mark.parametrize("limite,fonte,fetches", [(1, "ok", 1), (2, "unavailable", 2)])
def test_busca_cvm_segundo_candidato_indisponivel_igual_a_ffd306f(tmp_path, monkeypatch, limite, fonte, fetches):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with Verifica(tmp_path) as svc:
        con = _CvmFalha()
        chamadas = []
        orig = con.fetch
        con.fetch = lambda cand: (chamadas.append(cand.key), orig(cand))[1]
        monkeypatch.setattr(svc, "_get", lambda nome: con)
        r = svc.pesquisar_jurisprudencia("ementa", tribunais=["CVM"], limite=limite)
        assert len(r["itens"]) == 1
        assert r["fontes"]["cvm_colegiado"]["status"] == fonte
        assert len(chamadas) == fetches


class _Stj(_Cvm):
    id = "stj"
    authority = "STJ"

    def fetch(self, cand):
        if cand.key == "d2":
            raise Unavailable("falha_no_segundo")
        return super().fetch(cand)

    def parse(self, resp):
        p = super().parse(resp)
        p.court = "STJ"
        return p


def test_indexacao_parcial_seguida_de_indisponibilidade_respeita_filtros(tmp_path, monkeypatch):
    monkeypatch.setenv("FV_REGISTRO", "completo")
    with Verifica(tmp_path) as svc:
        monkeypatch.setattr(svc, "_get", lambda nome: _Stj())
        r = svc.pesquisar_jurisprudencia("ementa", tribunais=["STJ"])
        assert r["fontes"]["stj"]["status"] == "unavailable"
        assert len(r["itens"]) == 1  # o 1º julgado foi indexado antes da falha
        r = svc.pesquisar_jurisprudencia("ementa", tribunais=["STJ"], ate="2019-12-31")
        assert r["itens"] == []  # o filtro vale mesmo com a fonte indisponível


@pytest.mark.parametrize("politica", ["sem_conteudo", "completo"])
@pytest.mark.parametrize("vazio", [0, False, [], {}])
def test_capture_id_vazio_nao_textual_fica_indisponivel(tmp_path, monkeypatch, politica, vazio):
    from tests.test_stj_portal_0106 import _acervo_stj, _gravar_registro, _misto, _estado_publico
    monkeypatch.setenv("FV_REGISTRO", politica)
    with _acervo_stj(tmp_path, monkeypatch) as svc:
        _misto(svc, "ementa")
        run = _gravar_registro(svc, politica, [{"capture_id": vazio, "sha256": "", "url": ""}],
                               identity=("verified", ["DECISAO_CONFIRMADA_NA_CAPTURA"]))
        r = _estado_publico(svc, run)
        assert r["conferencia_veto"] == "indisponivel"
        assert r["estado"]["identity"]["status"] == "unknown"
