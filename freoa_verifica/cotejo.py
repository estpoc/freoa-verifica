"""Coleta de cotejo independente do acervo; não atribui estado de verificação."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone

from freoa_verifica import indice_federal
from freoa_verifica.connectors.base import Unavailable, sob_guarda
from freoa_verifica.connectors.normas_leg import identidade
from freoa_verifica.store import blobs

STATUS = ("ok", "sem_haspart", "ausente_na_fonte", "identidade_divergente", "resposta_inesperada")


def entradas_nucleo():
    """Mesma validação integral da semeadura, antes de qualquer efeito."""
    arquivo = indice_federal.NUCLEO_TITULAR
    if not arquivo.is_file():
        raise ValueError("nucleo_titular ausente")
    texto = arquivo.read_text(encoding="utf-8")
    indice_federal._nucleo()
    if texto != arquivo.read_text(encoding="utf-8"):
        raise ValueError("nucleo_titular alterado durante a leitura")
    entradas = json.loads(texto)
    preparar(entradas)
    return entradas


def preparar(entradas):
    """Normaliza todas as identidades antes da primeira obtenção ou inserção."""
    preparadas = []
    vistas = set()
    for entrada in entradas:
        if (isinstance(entrada, str) or entrada.get("conferir") is True
                or entrada.get("especie") == "constituicao"):
            preparadas.append((None, None))
            continue
        key = identidade({"tipo": entrada["especie"], "numero": entrada["numero"], "ano": entrada["ano"]})
        tripla = (key.kind, key.number, key.year)
        preparadas.append((entrada["rotulo"], key) if tripla not in vistas else (None, None))
        vistas.add(tripla)
    return preparadas


def ultimo_ok(conn, especie, numero, ano, *, home):
    """Último ok por instante/id, com releitura autenticada; sem fallback."""
    row = conn.execute(
        "SELECT * FROM cotejo_normas WHERE especie=? AND numero=? AND ano=? AND status='ok' "
        "ORDER BY obtido_em DESC, id DESC LIMIT 1", (especie, str(numero), ano),
    ).fetchone()
    if row is None:
        return None
    return {**dict(row), "body": blobs.get_blob(row["sha256"], home=home)}


def _guardar(conn, key, resultado, home):
    resp = resultado["resposta"]
    instante = datetime.fromisoformat(resp.fetched_at)
    if instante.tzinfo is None:
        raise ValueError("instante da obtenção sem fuso")
    obtido_em = instante.astimezone(timezone.utc).isoformat(timespec="microseconds")
    digest = blobs.put_blob(resp.body, home=home)
    if digest != resp.sha256:
        raise blobs.BlobCorruption("sha256 do recibo diverge dos bytes obtidos")
    recibo = asdict(resp)
    recibo.pop("body")
    conn.execute("SAVEPOINT cotejo_item")
    try:
        conn.execute(
            "INSERT INTO cotejo_normas (especie,numero,ano,urn_pedida,urn_fonte,status,sha256,"
            "url,final_url,obtido_em,recibo_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (key.kind, key.number, key.year, resultado["urn_pedida"], resultado["urn_fonte"],
             resultado["status"], digest, resp.url, resp.final_url, obtido_em,
             json.dumps(recibo, ensure_ascii=False)),
        )
        conn.execute("RELEASE cotejo_item")
    except BaseException:
        conn.execute("ROLLBACK TO cotejo_item")
        conn.execute("RELEASE cotejo_item")
        raise


@sob_guarda
def coletar(conn, conector, entradas, *, home, renovar=False):
    """Uma guarda para o lote; qualquer indisponibilidade encerra as tentativas."""
    preparadas = preparar(entradas)
    resumo = {"status": "ok", "contagens": dict.fromkeys(STATUS, 0), "pulado": 0,
              "fora_do_cotejo": 0, "nao_tentado": 0, "indisponibilidade": None}
    for rotulo, key in preparadas:
        if resumo["indisponibilidade"] is not None:
            resumo["nao_tentado"] += 1
            continue
        if key is None:
            resumo["fora_do_cotejo"] += 1
            continue
        if not renovar and conn.execute(
            "SELECT 1 FROM cotejo_normas WHERE especie=? AND numero=? AND ano=? LIMIT 1",
            (key.kind, key.number, key.year),
        ).fetchone() is not None:
            resumo["pulado"] += 1
            continue
        try:
            resultado = conector.cotejo(key)
        except Unavailable as exc:
            resumo["indisponibilidade"] = {"rotulo": rotulo, "motivo": exc.reason, **exc.classificacao()}
            resumo["status"] = "unavailable"
            continue
        _guardar(conn, key, resultado, home)
        resumo["contagens"][resultado["status"]] += 1
    if resumo["indisponibilidade"] is None and (
        resumo["fora_do_cotejo"] or any(resumo["contagens"][s] for s in STATUS if s != "ok")
    ):
        resumo["status"] = "parcial"
    return resumo
