"""Relatório de concordância do acervo: medição somente leitura, sem rede, sem veredito.

Aplica `concordancia.cotejar` a todo dispositivo da captura do Planalto guardada e agrega o que o
comparador devolveu. Não há limiar, "aprovado" nem inferência de vigência ou de qual fonte está certa.
O banco abre com `mode=ro`; os blobs são lidos sem criar diretório. O relatório não alimenta a verificação.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from freoa_verifica import concordancia
from freoa_verifica.bateria import BANCO
from freoa_verifica.connectors.normas_leg import identidade
from freoa_verifica.parsers.model import AmbiguousProvision, RevokedProvision, document_from_dict
from freoa_verifica.store import repo

_ESTADOS = ("concorda", "diverge_texto", "diverge_estado", "ausente", "nao_comparavel")
# Forma inesperada de dado guardado (JSON malformado, tipo errado, chave ausente) vira status da obra.
_ILEGIVEL = (ValueError, TypeError, KeyError, AttributeError, IndexError)


@contextmanager
def _abrir_sem_tocar(home: Path):
    """Abre o banco sem criar, alterar nem remover arquivo algum do diretório (`mode=ro` ainda cria -wal/-shm).

    Sem WAL com páginas pendentes, `immutable=1` lê o arquivo principal sem auxiliares. Com WAL não vazio,
    lê-se uma cópia (banco + WAL) em diretório temporário, para enxergar as páginas do WAL sem escrever no acervo."""
    banco = home / BANCO
    if not banco.is_file():
        raise FileNotFoundError(f"banco ausente: {banco}")
    wal = banco.with_name(banco.name + "-wal")
    if wal.is_file() and wal.stat().st_size > 0:
        with tempfile.TemporaryDirectory(prefix="fv-relatorio-") as tmp:
            copia = Path(tmp) / BANCO
            shutil.copyfile(banco, copia)
            shutil.copyfile(wal, copia.with_name(copia.name + "-wal"))
            conn = sqlite3.connect(copia)
            try:
                conn.row_factory = sqlite3.Row
                yield conn
            finally:
                conn.close()
        return
    conn = sqlite3.connect(f"{banco.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        yield conn
    finally:
        conn.close()


def _chave_numero(numero: str) -> tuple:
    return tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[-.]", numero)) + (numero,)


def _ler_blob(home: Path, sha256: str) -> bytes:
    """Leitura autenticada sem `mkdir` (o utilitário do store cria diretórios)."""
    d = sha256.lower()
    if not re.fullmatch(r"[0-9a-f]{64}", d):
        raise ValueError("sha256 inválido")
    dados = (home / "blobs" / d[:2] / d[2:4] / d).read_bytes()
    if hashlib.sha256(dados).hexdigest() != d:
        raise ValueError("blob corrompido")
    return dados


def _zerar() -> dict:
    return {"concorda": {"literal": 0, "normalizado": 0, "sem_nivel": 0, "total": 0},
            "diverge_texto": 0, "so_pontuacao": 0, "diverge_estado": 0, "ausente": 0,
            "nao_comparavel": {}}


def _tem_tabela(conn, nome: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone() is not None


def _principal(conn, work_id: str):
    """Captura canônica do Planalto, na mesma regra do serviço: não candidata e não rebaixada."""
    _, perdas, _ = repo.avaliar_monotonia(conn, work_id)
    rebaixadas = {p["capture_id"] for p in perdas}
    linhas = conn.execute(
        "SELECT c.id, c.sha256, c.fetched_at, pd.model_json FROM parsed_document pd "
        "JOIN capture c ON c.id=pd.capture_id WHERE pd.work_id=? AND c.source_id='planalto' "
        "AND pd.profile='planalto' AND pd.model_json IS NOT NULL AND pd.candidato_ao_vivo=0 "
        "ORDER BY c.fetched_at DESC, c.id DESC", (work_id,)).fetchall()
    return next((r for r in linhas if r["id"] not in rebaixadas), None)


def _estado_principal(prov) -> tuple[str, str | None]:
    try:
        return "vigente", prov.current_text()
    except AmbiguousProvision:
        return "ambiguo", None
    except RevokedProvision:
        return "revogado", None


def _comparar(doc, leitura) -> dict:
    cont = _zerar()
    divergentes = []
    for prov in doc.provisions:
        estado, texto = _estado_principal(prov)
        r = concordancia.cotejar(prov.path, estado, texto, leitura)
        if r.estado == "concorda":
            cont["concorda"][r.nivel if r.nivel in ("literal", "normalizado") else "sem_nivel"] += 1
            cont["concorda"]["total"] += 1
        elif r.estado == "diverge_texto":
            cont["diverge_texto"] += 1
            cont["so_pontuacao"] += bool(r.so_pontuacao)
            divergentes.append({"caminho": prov.path, "estado": r.estado, "so_pontuacao": bool(r.so_pontuacao),
                                "id_fonte": r.id_fonte})
        elif r.estado == "diverge_estado":
            cont["diverge_estado"] += 1
            divergentes.append({"caminho": prov.path, "estado": r.estado, "so_pontuacao": False,
                                "id_fonte": r.id_fonte})
        elif r.estado == "ausente":
            cont["ausente"] += 1
        else:
            motivo = r.motivo or "sem_motivo"
            cont["nao_comparavel"][motivo] = cont["nao_comparavel"].get(motivo, 0) + 1
    return {"contagens": cont, "divergentes": divergentes}


def _somar(total: dict, cont: dict) -> None:
    for k, v in cont["concorda"].items():
        total["concorda"][k] += v
    for k in ("diverge_texto", "so_pontuacao", "diverge_estado", "ausente"):
        total[k] += cont[k]
    for motivo, n in cont["nao_comparavel"].items():
        total["nao_comparavel"][motivo] = total["nao_comparavel"].get(motivo, 0) + n


def _obra(conn, home: Path, esp: str, numero: str, ano: int, work_id: str | None, linha) -> dict:
    base = {"obra": f"{esp} {numero}/{ano}", "especie": esp, "numero": numero, "ano": ano}
    if linha is None:
        return {**base, "status": "sem_cotejo"}
    base["cotejo"] = {"sha256": linha["sha256"], "data": linha["obtido_em"], "status_fonte": linha["status"]}
    if linha["status"] != "ok":
        return {**base, "status": linha["status"]}
    if work_id is None:
        return {**base, "status": "sem_principal"}
    try:
        cap = _principal(conn, work_id)
    except _ILEGIVEL:  # histórico corrompido: sem monotonia verificável não há principal confiável
        return {**base, "status": "principal_ilegivel"}
    if cap is None:
        return {**base, "status": "sem_principal"}
    base["principal"] = {"capture_id": cap["id"], "sha256": cap["sha256"], "data": cap["fetched_at"]}
    try:
        modelo = json.loads(cap["model_json"])
        doc = document_from_dict(modelo)
    except _ILEGIVEL:
        return {**base, "status": "principal_ilegivel"}
    if doc.quarantined:
        return {**base, "status": "principal_em_quarentena"}
    try:
        leitura = concordancia.ler_haspart(json.loads(_ler_blob(home, linha["sha256"])),
                                           urn_esperada=linha["urn_fonte"])
    except (*_ILEGIVEL, OSError):
        return {**base, "status": "cotejo_ilegivel"}
    try:
        r = _comparar(doc, leitura)
        principais = {p.path for p in doc.provisions}
    except _ILEGIVEL:  # tipos invalidos podem emergir apenas ao consumir a redacao
        return {**base, "status": "principal_ilegivel"}
    return {
        **base, "status": "ok",
        "dispositivos": {"principal": len(doc.provisions), "cotejo": len(leitura.dispositivos),
                         "so_no_cotejo": len(set(leitura.dispositivos) - principais)},
        "contagens": r["contagens"],
        "excluidos": dict(sorted(Counter(e.motivo for e in leitura.excluidos).items())),
        "divergentes": r["divergentes"],
    }


def _itens(conn, home: Path, obra: tuple[str, str, str] | None) -> list[dict]:
    cotejos: dict[tuple, sqlite3.Row] = {}
    if _tem_tabela(conn, "cotejo_normas"):
        for r in conn.execute("SELECT * FROM cotejo_normas ORDER BY obtido_em, id"):
            cotejos[(r["especie"], r["numero"], r["ano"])] = r  # último instante, desempate por id
    obras_planalto: dict[tuple, str] = {}
    if _tem_tabela(conn, "parsed_document"):
        for r in conn.execute(
            "SELECT DISTINCT w.kind, w.number, w.year, w.id FROM work w JOIN parsed_document pd ON pd.work_id=w.id "
            "JOIN capture c ON c.id=pd.capture_id WHERE w.authority='federal' AND c.source_id='planalto' "
            "AND pd.model_json IS NOT NULL ORDER BY w.id"):
            obras_planalto.setdefault((r["kind"], str(r["number"]), r["year"]), r["id"])
    chaves = set(cotejos) | set(obras_planalto)
    if obra is not None:
        k = identidade({"tipo": obra[0], "numero": obra[1], "ano": obra[2]})
        chaves &= {(k.kind, k.number, k.year)}
    return [_obra(conn, home, *k, obras_planalto.get(k), cotejos.get(k))
            for k in sorted(chaves, key=lambda k: (k[0], k[2], _chave_numero(k[1])))]


def relatorio(home: Path | str, *, obra: tuple[str, str, str] | None = None) -> dict:
    home = Path(home)
    try:
        with _abrir_sem_tocar(home) as conn:
            conn.execute("PRAGMA query_only=ON")
            itens = _itens(conn, home, obra)
    except FileNotFoundError:
        return {"status": "banco_ausente", "obras": []}
    totais = {"obras_comparadas": 0, "obras_fora": {}, "dispositivos": {"principal": 0, "cotejo": 0, "so_no_cotejo": 0},
              "excluidos": {}, "contagens": _zerar()}
    for o in itens:
        if o["status"] != "ok":
            totais["obras_fora"][o["status"]] = totais["obras_fora"].get(o["status"], 0) + 1
            continue
        totais["obras_comparadas"] += 1
        for k, v in o["dispositivos"].items():
            totais["dispositivos"][k] += v
        for k, v in o["excluidos"].items():
            totais["excluidos"][k] = totais["excluidos"].get(k, 0) + v
        _somar(totais["contagens"], o["contagens"])
    totais["obras_fora"] = dict(sorted(totais["obras_fora"].items()))
    totais["excluidos"] = dict(sorted(totais["excluidos"].items()))
    totais["contagens"]["nao_comparavel"] = dict(sorted(totais["contagens"]["nao_comparavel"].items()))
    for o in itens:
        if "contagens" in o:
            o["contagens"]["nao_comparavel"] = dict(sorted(o["contagens"]["nao_comparavel"].items()))
    if not any(o["status"] != "sem_cotejo" and "cotejo" in o for o in itens):
        status = "sem_cotejo"
    elif totais["obras_comparadas"] == 0:
        status = "sem_cotejo_ok"
    else:
        status = "ok"
    return {"status": status, "totais": totais, "obras": itens}
