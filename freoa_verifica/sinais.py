"""Indícios baratos de mudança: só enfileiram recoleta, nunca confirmam texto."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from freoa_verifica.connectors.base import Unavailable, sob_guarda
from freoa_verifica.revalidacao import FONTE_PENDENTE
from freoa_verifica.texto_resposta import texto_do_response


@dataclass(frozen=True)
class Sinal:
    urn_ou_id: str
    fonte: str
    tipo: Literal["vides", "relacao_npl", "hash_ficha"]
    valor: str


def _gravar(conn, fonte, chave, status, payload, motivo=None):
    """Estado operacional separado do acervo; transação pertence ao chamador."""
    conn.execute(
        "INSERT INTO sync_state(id,fonte,chave,status,payload_json,motivo,updated_at) VALUES (?,?,?,?,?,?,?) "
        "ON CONFLICT(fonte,chave) DO UPDATE SET status=excluded.status, "
        "payload_json=excluded.payload_json,motivo=excluded.motivo,updated_at=excluded.updated_at",
        (f"{fonte}:{chave}", fonte, chave, status, json.dumps(payload, ensure_ascii=False), motivo,
         datetime.now(timezone.utc).isoformat()),
    )


def _conector(conn, fonte):
    from freoa_verifica.connectors.cvm_normas import CvmNormasConnector
    from freoa_verifica.connectors.normas_leg import NormasLegConnector
    from freoa_verifica.connectors.senado import SenadoConnector

    if fonte == "senado":
        return SenadoConnector()
    if fonte == "cvm_normas":
        return CvmNormasConnector()
    caminho = next(r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main")
    if not caminho:
        raise Unavailable("sinais_home_ausente")
    return NormasLegConnector(home=Path(caminho).parent)


_TIPOS_SENADO = {"lei": "LEI", "lei_complementar": "LCP", "decreto_lei": "DEL",
                 "medida_provisoria": "MPV", "decreto": "DEC", "emenda_constitucional": "EMC"}
_RELACOES = ("legislationAmends", "legislationRepeals", "legislationApplies", "legislationCommences",
             "isBasedOn", "hasPart")


@sob_guarda
def _ler(conector, fonte, obra):
    from freoa_verifica.connectors.senado import _docs_from_payload

    _, autoridade, especie, numero, ano = obra
    if fonte == "senado":
        tipo = _TIPOS_SENADO.get(especie)
        if tipo is None:
            raise Unavailable("sinais_especie_senado_nao_suportada")
        chave = {"tipo": tipo, "numero": numero, "ano": ano}
    else:
        chave = {"authority": autoridade, "kind": especie, "number": numero, "year": ano,
                 "tipo": especie, "numero": numero, "ano": ano}
    candidato = conector.resolve(chave)
    if candidato is None:
        raise Unavailable("sinais_candidato_ausente")
    if fonte == "cvm_normas":
        resp = conector.fetch_situacao(candidato)
        if not resp.body:
            raise Unavailable("sinais_ficha_vazia")
        return "hash_ficha", hashlib.sha256(resp.body).hexdigest()
    if fonte == "senado":
        docs = _docs_from_payload(json.loads(texto_do_response(conector.fetch(candidato))))
        if len(docs) != 1 or not isinstance(docs[0].get("vides"), (list, dict)):
            raise Unavailable("sinais_vides_ausentes_ou_ambiguos")
        valor = docs[0]["vides"]
        tipo = "vides"
    else:
        # resolve conserva a resposta de metadados; não buscar o texto da norma.
        meta = json.loads(texto_do_response(conector.paginas[candidato.url]))
        if not isinstance(meta, dict):
            raise Unavailable("sinais_relacao_ilegivel")
        reversas = meta.get("@reverse", {})
        if not isinstance(reversas, dict):
            raise Unavailable("sinais_relacao_ilegivel")
        if not any(k in meta or k in reversas for k in _RELACOES):
            raise Unavailable("sinais_relacao_ausente")
        valor = {k: meta[k] for k in _RELACOES if k in meta}
        inversas = {k: reversas[k] for k in _RELACOES if k in reversas}
        if any(not isinstance(v, (list, dict)) for v in [*valor.values(), *inversas.values()]):
            raise Unavailable("sinais_relacao_ilegivel")
        valor["@reverse"] = inversas
        tipo = "relacao_npl"
    return tipo, json.dumps(valor, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@sob_guarda
def coletar_sinais(conn, fontes: list[str]) -> list[Sinal]:
    """Lê conectores existentes e marca primeira observação, mudança ou falha.

    Falhas propagam Unavailable, preservando a observação anterior e a pendência.
    Ausência de sinal não atesta ausência de alteração. Não promove nem limpa pendências.
    """
    if set(fontes) - {"senado", "normas_leg", "cvm_normas"}:
        raise ValueError("fonte_de_sinal_desconhecida")
    obras = conn.execute("SELECT id,authority,kind,number,year FROM work ORDER BY id").fetchall()
    sinais = []
    for fonte in dict.fromkeys(fontes):
        conector = _conector(conn, fonte)
        for obra in obras:
            if obra[1] != ("cvm" if fonte == "cvm_normas" else "federal"):
                continue
            identificador = obra[0]
            try:
                tipo, valor = _ler(conector, fonte, obra)
            except (Unavailable, ValueError, TypeError, KeyError) as exc:
                with conn:
                    _gravar(conn, FONTE_PENDENTE, identificador, "pendente",
                            {"fonte": fonte}, "sinal_indisponivel")
                if isinstance(exc, Unavailable):
                    raise
                raise Unavailable("sinal_ilegivel") from exc
            namespace = f"sinais:{fonte}"
            anterior = conn.execute("SELECT payload_json FROM sync_state WHERE fonte=? AND chave=?",
                                    (namespace, identificador)).fetchone()
            payload = {"tipo": tipo, "valor": valor}
            with conn:
                if anterior is None or json.loads(anterior[0]) != payload:
                    _gravar(conn, FONTE_PENDENTE, identificador, "pendente",
                            {"fonte": fonte}, "sinal_alterado")
                _gravar(conn, namespace, identificador, "observado", payload)
            sinais.append(Sinal(identificador, fonte, tipo, valor))
    return sinais
