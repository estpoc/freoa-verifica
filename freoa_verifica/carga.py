"""Carga retomável de diplomas; captura não é verificação nem prova de vigência."""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from freoa_verifica import indice_federal
from freoa_verifica.aliases import WorkKey
from freoa_verifica.connectors.base import Unavailable, sob_guarda
from freoa_verifica.identity import IdentityMismatch, validate_identity
from freoa_verifica.parsers.model import document_from_dict
from freoa_verifica.politica_captura import exigir_planalto_0098
from freoa_verifica.store import blobs, repo
from freoa_verifica.verify import SourceAmbiguous, SourceUnavailable


@dataclass(frozen=True)
class RelatorioCarga:
    capturados: int
    retidos: int
    pendentes: int
    interrompido: str | None
    retencoes: tuple[dict, ...]
    motivo: str | None = None


def _chave(item):
    if _constitucional(item):
        return WorkKey("federal", "constituicao", "1988", 1988)
    return WorkKey("federal", item.especie, item.numero, item.ano)


def _constitucional(item):
    return item.especie == "constituicao" and item.ano == 1988 and item.numero in {"None", "ADCT"}


def _offline(svc):
    """Fronteira privada: o serviço ainda não expõe consulta pública deste modo."""
    return svc._offline()


@sob_guarda
def _capturar(svc, item):
    """Fronteira privada de captura: não há API pública de obra inteira.

    A política real é consultada antes do serviço: fonte desabilitada não pode
    virar None/sem_rota e retenção. Não se habilita a rota por efeito da carga.
    """
    try:
        exigir_planalto_0098(svc.home)
    except Unavailable as exc:
        raise SourceUnavailable(exc.reason, [{"fonte": "planalto", "motivo": exc.reason,
                                               **exc.classificacao()}]) from exc
    return svc._capture_work(_chave(item), requested_work_date=item.data or None, fonte="planalto", rota_0098=True)


def _home(conn):
    arquivo = next(r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main")
    return Path(arquivo).parent


def _conferir(conn, home, item, capture_id):
    """Confere recibo, bytes, modelo e vínculo persistidos; nada vem do resultado vivo."""
    cap = repo.get_capture(conn, capture_id) if capture_id else None
    if cap is None:
        return "identidade_do_item_divergente"
    if cap["source_id"] != "planalto":
        return "fonte_nao_planalto"
    for campo in ("url", "final_url"):
        url = urlsplit(cap[campo])
        if (url.scheme not in {"http", "https"} or url.hostname not in {"planalto.gov.br", "www.planalto.gov.br"}
                or url.username or url.password):
            return "fonte_nao_planalto"
    pd = repo.get_parsed_document(conn, capture_id)
    if not pd or pd["candidato_ao_vivo"] or pd["quarantined"]:
        return "captura_nao_canonica"
    work = conn.execute("SELECT * FROM work WHERE id=?", (pd["work_id"],)).fetchone()
    chave = _chave(item)
    if (not work or (work["authority"], work["kind"], work["number"], work["year"]) !=
            (chave.authority, chave.kind, chave.number, chave.year)):
        return "identidade_do_item_divergente"
    if not 200 <= cap["status"] < 300 or not cap["fetched_at"]:
        return "captura_nao_autentica"
    try:
        if cap["modalidade_acesso"] == "navegador_automatizado":
            repo.conferir_recibo_navegador(cap)
        blobs.authenticate_blob(cap["sha256"], home=home)
        doc = document_from_dict(json.loads(pd["model_json"]))
        if validate_identity(chave, doc, item.data or None) != chave:
            return "identidade_do_item_divergente"
        if _constitucional(item) and item.numero == "ADCT":
            cabecalho = "ATO DAS DISPOSIÇÕES CONSTITUCIONAIS TRANSITÓRIAS"
            if not any(p.path.startswith("adct/") and p.scope == "adct" and cabecalho in p.headings
                       and any(r.text.strip() for r in p.redactions) for p in doc.provisions):
                return "adct_ausente_na_captura"
    except (ValueError, TypeError, KeyError, OSError, blobs.BlobCorruption):
        return "captura_nao_autentica"
    _, perdas, _ = repo.avaliar_monotonia(conn, work["id"])
    if any(p["capture_id"] == capture_id for p in perdas):
        return "captura_nao_canonica"
    return None


def _itens(conn):
    return [indice_federal.ItemIndice(*r) for r in conn.execute(
        "SELECT urn, especie, numero, ano, data, situacao_fonte, url_planalto, prioridade, "
        "capturado_em, capture_id FROM indice_federal")]


def _pertence(item, entrada):
    if isinstance(entrada, str):
        return item.urn == entrada
    return (item.especie, item.numero, item.ano) == (
        entrada["especie"], str(entrada["numero"]), entrada["ano"])


def cobertura(conn):
    entradas = json.loads(indice_federal.NUCLEO_TITULAR.read_text(encoding="utf-8"))
    indice_federal._nucleo()  # valida o contrato do arquivo, incluindo identidades pendentes
    itens = _itens(conn)
    home = _home(conn)
    validos = {i.urn for i in itens if i.capture_id and i.capturado_em
               and _conferir(conn, home, i, i.capture_id) is None}
    nucleo = sum(any(i.urn in validos and _pertence(i, e) for i in itens)
                 for e in entradas if isinstance(e, str) or not e["conferir"])
    leis = [i for i in itens if 1 <= i.prioridade <= 4]
    total_leis = len(leis)
    capturados_leis = sum(i.urn in validos for i in leis)
    return {
        "nucleo": {"capturados": nucleo, "total": len(entradas),
                   "fracao": nucleo / len(entradas) if entradas else None},
        "carga2": ({"capturados": capturados_leis, "total": total_leis,
                    "fracao": capturados_leis / total_leis} if total_leis else
                   {"status": "indisponivel", "motivo": "universo_nao_enumerado"}),
        "total_indexado": len(itens),
    }


def _marcar(conn, item, capture_id):
    cap = repo.get_capture(conn, capture_id)
    with conn:
        mudou = conn.execute(
            "UPDATE indice_federal SET capturado_em=?, capture_id=? WHERE urn=? AND capture_id IS NULL",
            (cap["fetched_at"], capture_id, item.urn),
        ).rowcount
        if mudou:
            conn.execute("DELETE FROM carga_retencao WHERE urn=?", (item.urn,))
    return mudou


def _reter(conn, item, motivo, agora):
    with conn:
        conn.execute(
            "INSERT INTO carga_retencao(urn, motivo, data, tentativas) VALUES (?, ?, ?, 1) "
            "ON CONFLICT(urn) DO UPDATE SET motivo=excluded.motivo, data=excluded.data, "
            "tentativas=carga_retencao.tentativas+1", (item.urn, motivo, agora.isoformat()),
        )


# Tabela fechada; o serviço prefixa o motivo com o identificador da fonte.
_FALHAS = {
    "http_403": (403, False, "disjuntor"),
    "http_429": (429, False, "disjuntor"),
    "http_404": (404, False, None),
    "http_410": (410, False, None),
    "IDENTIDADE_NAO_DECLARADA": (200, False, None),
    "DESAFIO_NAVEGADOR": (None, True, "disjuntor"),
    "NAVEGADOR_INDISPONIVEL": (None, False, "navegador_indisponivel"),
    "NAVEGADOR_INSTALADO_AUSENTE": (None, False, "navegador_indisponivel"),
    "DNS_NAVEGADOR_INDISPONIVEL": (None, False, "navegador_indisponivel"),
    **{f"desafio_{m}": (None, True, "disjuntor") for m in
       ("tspd", "bigip", "bobcmn", "cloudflare", "captcha", "aws_waf", "desconhecido")},
}


def _falha(exc):
    motivo = exc.reason.removeprefix("planalto:")
    return _FALHAS.get(motivo, (None, False, "fonte_indisponivel"))


def _fase(item, fase):
    return item.prioridade == 0 if fase == "nucleo" else 1 <= item.prioridade <= 4


def carregar(svc, conn, orcamento, fase, ate=None, *, limite=None, dormir=time.sleep) -> RelatorioCarga:
    if fase not in {"nucleo", "leis"}:
        raise ValueError("fase deve ser nucleo ou leis; decretos são sob demanda")
    if ate is not None and (fase != "leis" or isinstance(ate, bool) or not isinstance(ate, (int, float))
                            or not math.isfinite(ate) or not 0 < ate <= 1):
        raise ValueError("ate exige fase leis e fração maior que zero e até um")
    if limite is not None and (type(limite) is not int or limite < 0):
        raise ValueError("limite deve ser inteiro não negativo")
    if conn is not svc.conn or conn.in_transaction:
        raise ValueError("carga exige a conexão do serviço sem transação pendente")
    capturados = tentados = 0
    interrompido = motivo = None
    agora = datetime.now(timezone.utc)
    fila = [i for i in indice_federal.proximos(conn, len(_itens(conn))) if _fase(i, fase)]
    if svc._read_only:
        interrompido = motivo = "offline"
        fila = []  # Somente leitura impede inclusive a marca da retomada local.
    # Recupera todos os commits anteriores antes de consultar orçamento, retenções ou limite.
    recuperados = set()
    for item in fila:
        chave = _chave(item)
        caps = conn.execute(
            "SELECT c.id FROM capture c JOIN parsed_document pd ON pd.capture_id=c.id "
            "JOIN work w ON w.id=pd.work_id WHERE c.source_id='planalto' AND w.authority='federal' "
            "AND w.kind=? AND w.number=? AND w.year=? ORDER BY c.fetched_at DESC, c.id DESC",
            (chave.kind, chave.number, chave.year),
        ).fetchall()
        for cap in caps:
            if _conferir(conn, svc.home, item, cap[0]) is None:
                capturados += _marcar(conn, item, cap[0])
                recuperados.add(item.urn)
                break
            if _conferir(conn, svc.home, item, cap[0]) == "adct_ausente_na_captura":
                _reter(conn, item, "adct_ausente_na_captura", agora)
                recuperados.add(item.urn)
                break
    c = cobertura(conn)
    leis_capturadas = c["carga2"].get("capturados", 0)
    pre_voo_aprovado = False
    for item in fila:
        if fase == "leis" and ate is not None:
            if "fracao" not in c["carga2"]:
                interrompido = "universo_nao_enumerado"
                break
            if leis_capturadas / c["carga2"]["total"] >= ate:
                interrompido = "ate"
                break
        if item.urn in recuperados:
            continue
        retida = conn.execute("SELECT data FROM carga_retencao WHERE urn=?", (item.urn,)).fetchone()
        if retida and agora - datetime.fromisoformat(retida[0]) < timedelta(days=7):
            continue
        if limite is not None and tentados >= limite:
            interrompido = "limite"
            break
        if not pre_voo_aprovado:
            if _offline(svc):
                interrompido = motivo = "offline"
                break
            try:
                exigir_planalto_0098(svc.home)
            except Unavailable as exc:
                interrompido, motivo = "fonte_indisponivel", exc.reason
                break
            pre_voo_aprovado = True
        permissao = orcamento.permitir("carga")
        if not permissao.ok:
            interrompido, motivo = "orcamento", permissao.motivo
            break
        tentados += 1
        status, desafio, retencao, rw = None, False, None, None
        try:
            dormir(permissao.espera_s)
            rw = _capturar(svc, item)
            status = 200
        except IdentityMismatch:
            status, retencao = 200, "identidade_do_item_divergente"
        except SourceAmbiguous:
            status, retencao = 200, "resultado_ambiguo"
        except SourceUnavailable as exc:
            status, desafio, interrompido = _falha(exc)
            motivo = exc.reason
            if interrompido is None:
                retencao = ("identidade_nao_declarada" if status == 200 else "ausente_na_fonte")
        finally:
            orcamento.registrar(status, desafio)
        if conn.in_transaction:
            raise ValueError("captura ainda não confirmada; índice não marcado")
        if interrompido:
            break
        if retencao is None:
            if isinstance(rw, list):
                retencao = "resultado_ambiguo"
            elif rw is None:
                retencao = "sem_rota"
            else:
                retencao = _conferir(conn, svc.home, item, getattr(rw, "capture_id", None))
        if retencao:
            _reter(conn, item, retencao, agora)
        else:
            marcados = _marcar(conn, item, rw.capture_id)
            capturados += marcados
            leis_capturadas += marcados if fase == "leis" else 0
        if _constitucional(item) and rw is not None and not isinstance(rw, list):
            # Uma captura da obra atende os dois escopos, mesmo se o ADCT faltar.
            for outro in fila:
                if outro.urn == item.urn or outro.urn in recuperados or not _constitucional(outro):
                    continue
                falha = _conferir(conn, svc.home, outro, getattr(rw, "capture_id", None))
                if falha:
                    _reter(conn, outro, falha, agora)
                else:
                    capturados += _marcar(conn, outro, rw.capture_id)
                recuperados.add(outro.urn)
    c = cobertura(conn)
    parte = c["nucleo" if fase == "nucleo" else "carga2"]
    if fase == "leis" and "fracao" not in parte:
        interrompido = interrompido or "universo_nao_enumerado"
    elif interrompido != "offline" and ate is not None and parte["fracao"] >= ate:
        interrompido = "ate"
    itens = [i for i in _itens(conn) if _fase(i, fase)]
    faltam = {i.urn for i in itens if not i.capture_id or not i.capturado_em
              or _conferir(conn, svc.home, i, i.capture_id) is not None}
    retencoes = tuple(dict(r) for r in conn.execute("SELECT urn, motivo, data, tentativas FROM carga_retencao ORDER BY urn")
                     if r["urn"] in faltam)
    ausentes_nucleo = max(0, parte.get("total", 0) - parte.get("capturados", 0) - len(faltam)) if fase == "nucleo" else 0
    return RelatorioCarga(capturados, len(retencoes), len(faltam) - len(retencoes) + ausentes_nucleo,
                          interrompido, retencoes, motivo)
