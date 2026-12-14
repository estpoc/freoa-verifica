"""Histórico D2: eventos duráveis e avaliação pura, conservadora (decisão XXXX)."""
from __future__ import annotations

import json
import os
import re
from hashlib import sha256
from datetime import date, datetime, tzinfo
from pathlib import Path

ARQUIVO = "manutencao-historico.jsonl"
_INICIO = {"v", "id", "inicio", "status", "falhas", "h"}
_DESFECHO = _INICIO | {"fim", "revalidacao", "renovacao", "erro"}
_ESTADOS = {"iniciada", "ok", "parcial", "adiado", "indisponivel"}


def acrescentar(home: Path, evento: dict) -> None:
    """Uma linha completa após qualquer fragmento; só retorna depois do fsync."""
    if not evento or "h" in evento:
        raise ValueError("evento_vazio_ou_com_resumo")
    base = json.dumps(evento, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    dados = base[:-1] + b',"h":"' + sha256(base).hexdigest().encode("ascii") + b'"}\n'
    with (Path(home) / ARQUIVO).open("a+b") as arquivo:
        arquivo.seek(0, os.SEEK_END)
        if arquivo.tell():
            arquivo.seek(-1, os.SEEK_END)
            if arquivo.read(1) != b"\n":
                arquivo.write(b"\n")
        arquivo.write(dados)
        arquivo.flush()
        os.fsync(arquivo.fileno())


def _objeto(pares: list) -> dict:
    objeto = {}
    for chave, valor in pares:
        if chave in objeto:
            raise ValueError("chave_duplicada")
        objeto[chave] = valor
    return objeto


def _instante(valor) -> datetime:
    if not isinstance(valor, str):
        raise ValueError("instante_invalido")
    instante = datetime.fromisoformat(valor)
    if instante.utcoffset() is None:
        raise ValueError("offset_ausente")
    return instante


def _constante(valor):
    raise ValueError("constante_nao_json")


def _validar(linha: bytes, inicios: dict, maior: datetime | None, hoje: date, tz: tzinfo):
    # N11: integridade dos bytes em posição fixa, antes de interpretar qualquer campo.
    if len(linha) <= 72 or linha[-72:-66] != b',"h":"' or linha[-2:] != b'"}':
        raise ValueError("resumo_fora_da_cauda")
    resumo = linha[-66:-2]
    if (re.fullmatch(rb"[0-9a-f]{64}", resumo) is None
            or sha256(linha[:-72] + b"}").hexdigest().encode("ascii") != resumo):
        raise ValueError("resumo_invalido")
    # str(bytes, encoding) exige UTF-8 estrito, inclusive para dados locais; JSON str recusa BOM.
    r = json.loads(str(linha, "utf-8"), object_pairs_hook=_objeto, parse_constant=_constante)
    if not isinstance(r, dict) or not _INICIO <= r.keys():
        raise ValueError("campos_ausentes")
    if r["h"] != str(resumo, "ascii"):
        raise ValueError("resumo_divergente")
    if type(r["v"]) is not int or r["v"] != 1 or type(r["falhas"]) is not bool:
        raise ValueError("tipo_invalido")
    if not isinstance(r["id"], str) or re.fullmatch(r"[0-9a-f]{32}", r["id"]) is None:
        raise ValueError("id_invalido")
    if not isinstance(r["status"], str) or r["status"] not in _ESTADOS:
        raise ValueError("status_invalido")
    inicio = _instante(r["inicio"])
    if r["status"] == "iniciada":
        if r.keys() != _INICIO or r["falhas"] or r["id"] in inicios:
            raise ValueError("inicio_invalido")
        posicao = inicio
    else:
        if not r.keys() <= _DESFECHO or "fim" not in r:
            raise ValueError("desfecho_invalido")
        posicao = _instante(r["fim"])
        if posicao < inicio or inicios.get(r["id"], {}).get("inicio") != r["inicio"]:
            raise ValueError("desfecho_sem_inicio")
        if "erro" in r:
            if (not isinstance(r["erro"], str) or not r["erro"].strip()
                    or r["status"] != "indisponivel" or not r["falhas"]):
                raise ValueError("erro_invalido")
        elif not isinstance(r.get("revalidacao"), dict) or not isinstance(r.get("renovacao"), dict):
            raise ValueError("etapas_ausentes")
        for grupo in ("revalidacao", "renovacao"):
            if grupo not in r:
                continue
            etapa = r[grupo]
            if not isinstance(etapa, dict) or not isinstance(etapa.get("status"), str):
                raise ValueError("sinal_invalido")
            if etapa["status"] not in _ESTADOS - {"iniciada"}:
                raise ValueError("sinal_invalido")
            if grupo == "revalidacao":
                contagens = etapa.get("contagens")
                if not isinstance(contagens, dict):
                    raise ValueError("contagens_invalidas")
                if any(v is not None and (type(v) is not int or v < 0) for v in contagens.values()):
                    raise ValueError("contagem_invalida")
            elif not isinstance(etapa.get("falhas"), list):
                raise ValueError("falhas_invalidas")
    dia = posicao.astimezone(tz).date()
    if (maior is not None and posicao < maior) or dia > hoje:
        raise ValueError("ordem_ou_futuro")
    return r, posicao, dia


def _falha(r: dict) -> bool:
    return (r["falhas"] or r["status"] == "indisponivel" or "erro" in r
            or r["revalidacao"]["status"] == "indisponivel"
            or r["renovacao"]["status"] == "indisponivel"
            or r["revalidacao"]["contagens"].get("indisponivel") != 0
            or bool(r["renovacao"]["falhas"]))


def avaliar(conteudo: bytes, hoje: date, tz: tzinfo) -> dict:
    """N3–N9. Nenhuma data de linha rejeitada participa da avaliação."""
    inicios, desfechos = {}, {}
    invalidas = []
    maior = corte = None
    pendente = False
    segmentos = conteudo.split(b"\n")
    for numero, linha in enumerate(segmentos, 1):
        if numero == len(segmentos) and not linha:
            break
        try:
            if numero == len(segmentos):
                raise ValueError("linha_sem_lf")
            r, instante, dia = _validar(linha, inicios, maior, hoje, tz)
        except (ValueError, TypeError, OverflowError, RecursionError):
            invalidas.append(numero)
            pendente = True
            continue
        maior = instante
        if pendente:
            corte = max(corte, dia) if corte is not None else dia
            pendente = False
        if r["status"] == "iniciada":
            inicios[r["id"]] = r
        else:
            desfechos.setdefault(r["id"], []).append(r)
    concluidos, falhos, interrompidas = set(), set(), []
    for identificador, inicio in inicios.items():
        dia = _instante(inicio["inicio"]).astimezone(tz).date()
        finais = desfechos.get(identificador, [])
        if not finais:
            interrompidas.append(identificador)
        if not finais or any(_falha(r) for r in finais):
            falhos.add(dia)
        elif any(r["status"] in {"ok", "parcial"} for r in finais):
            concluidos.add(dia)
    dias = sorted(concluidos)
    motivo = "menos_de_7_dias_concluidos_em_14_dias_corridos"
    janela = None
    for i in range(len(dias) - 6):
        inicio, fim = dias[i], dias[i + 6]
        if (fim - inicio).days + 1 > 14:
            continue
        if pendente or (corte is not None and inicio <= corte):
            motivo = "historico_invalido_na_janela"
        elif any(inicio <= d <= fim for d in falhos):
            motivo = "execucao_falha_em_dia_com_sessao"
        else:
            janela = {"inicio": inicio.isoformat(), "fim": fim.isoformat()}
    if not conteudo:
        motivo = "sem_historico"
    elif janela is None and invalidas:
        motivo = "historico_invalido_na_janela"
    elif janela is None and falhos:
        motivo = "execucao_falha_em_dia_com_sessao"
    return {"status": "aprovada" if janela else "reprovada", "motivo": None if janela else motivo,
            "janela": janela, "dias_concluidos": [d.isoformat() for d in dias],
            "dias_com_falha": [d.isoformat() for d in sorted(falhos)],
            "execucoes_interrompidas": interrompidas,
            "linhas_invalidas": {"contagem": len(invalidas), "linhas": invalidas},
            "corte": None if pendente or corte is None else corte.isoformat(), "hoje": hoje.isoformat()}


def semana(home: Path, hoje: date | None = None) -> dict:
    agora = datetime.now().astimezone()
    hoje = hoje if hoje is not None else agora.date()
    try:
        conteudo = (Path(home) / ARQUIVO).read_bytes()
    except FileNotFoundError:
        return avaliar(b"", hoje, agora.tzinfo)
    except OSError:
        resultado = avaliar(b"", hoje, agora.tzinfo)
        resultado["motivo"] = "historico_indisponivel"
        return resultado
    return avaliar(conteudo, hoje, agora.tzinfo)
