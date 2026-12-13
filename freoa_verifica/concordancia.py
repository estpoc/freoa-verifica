"""Cotejo puro de hasPart: dados de concordância, nunca confirmação de fonte.

Campos textuais preservados inclusive HTML e notas editoriais. A identidade é
conferida em todos os nós e versões antes da seleção; só hasPart é navegado.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from types import MappingProxyType
from collections.abc import Mapping

from freoa_verifica.lexml_ids import lexml_para_caminho
from freoa_verifica.textcmp import normalize


@dataclass(frozen=True)
class DispositivoCotejo:
    estado: str
    motivo: str | None = None
    texto: str | None = None
    id_fonte: str | None = None
    data_versao: str | None = None


@dataclass(frozen=True)
class Excluido:
    id_fonte: str
    motivo: str


@dataclass(frozen=True)
class LeituraCotejo:
    urn: str
    dispositivos: Mapping[str, DispositivoCotejo]
    excluidos: tuple[Excluido, ...] = ()


@dataclass(frozen=True)
class Concordancia:
    estado: str
    motivo: str | None = None
    nivel: str | None = None
    transformacoes: tuple[str, ...] = ()
    so_pontuacao: bool = False
    texto_cotejo: str | None = None
    id_fonte: str | None = None
    data_versao: str | None = None


def _objetos(valor: object, campo: str) -> list[dict]:
    itens = list(valor) if isinstance(valor, list) else [valor]
    if any(not isinstance(item, dict) for item in itens):
        raise ValueError(f"{campo}: esperado objeto ou lista de objetos")
    return itens


def _strings(obj: dict, campos: tuple[str, ...]) -> None:
    for campo in campos:
        if campo in obj and not isinstance(obj[campo], str):
            raise ValueError(f"{campo}: esperado texto")


def _fragmento(identificador: str, urn: str, *, versao: bool = False) -> str:
    obra, separador, fragmento = identificador.partition("!")
    if versao:
        obra, arroba, data = obra.partition("@")
        if arroba and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", data):
            raise ValueError("identificador de versão inválido")
    if obra != urn or not separador or "!" in fragmento:
        raise ValueError("identidade divergente no hasPart")
    return fragmento


def _dispositivo(versoes: list[dict], ident: str) -> DispositivoCotejo:
    if not versoes:
        return DispositivoCotejo("nao_comparavel", "sem_versoes", id_fonte=ident)
    vigentes = [v for v in versoes if v.get("legislationLegalForce") != "NotInForce"]
    if len(vigentes) > 1:
        return DispositivoCotejo("nao_comparavel", "multiplas_versoes_em_vigor", id_fonte=ident)
    if not vigentes:
        return DispositivoCotejo("revogado", id_fonte=ident)
    v = vigentes[0]
    campos = dict(texto=v.get("text"), id_fonte=v.get("legislationIdentifier", ident),
                  data_versao=v.get("legislationDate"))
    tipo = v.get("legislationType", "")
    if "Vetoed" in tipo:
        return DispositivoCotejo("vetado", "vetado", **campos)
    if tipo in {"Repeal_Version", "Suppression_Version"}:
        return DispositivoCotejo("revogado", **campos)
    if not v.get("text", "").strip():
        return DispositivoCotejo("nao_comparavel", "vazio", **campos)
    return DispositivoCotejo("vigente", **campos)


def ler_haspart(payload: dict, *, urn_esperada: str) -> LeituraCotejo:
    """Valida identidade e tipos antes de selecionar redações; não modifica payload.

    Nós sem versões e identificadores não conversíveis não autorizam comparação.
    Não se infere que artigo e caput são o mesmo dispositivo.
    """
    if not isinstance(payload, dict) or not isinstance(urn_esperada, str) or not urn_esperada:
        raise ValueError("payload ou URN inválido")
    if not isinstance(payload.get("legislationIdentifier"), str):
        raise ValueError("legislationIdentifier: esperado texto")
    if payload["legislationIdentifier"] != urn_esperada:
        raise ValueError("identidade divergente")
    dispositivos: dict[str, DispositivoCotejo] = {}
    excluidos: list[Excluido] = []
    pendentes = _objetos(payload["hasPart"], "hasPart") if "hasPart" in payload else []
    vistos: set[int] = set()
    while pendentes:
        node = pendentes.pop(0)
        if id(node) in vistos:
            # JSON não tem referências cíclicas. Rejeitar também objetos Python compartilhados.
            raise ValueError("hasPart cíclico ou compartilhado")
        vistos.add(id(node))
        _strings(node, ("legislationIdentifier",))
        ident = node.get("legislationIdentifier")
        if ident is None:
            raise ValueError("nó sem legislationIdentifier")
        fragmento = _fragmento(ident, urn_esperada)
        versoes = _objetos(node["workExample"], "workExample") if "workExample" in node else []
        for v in versoes:
            _strings(v, ("text", "legislationIdentifier", "legislationDate",
                         "legislationType", "legislationLegalForce"))
            if "legislationIdentifier" in v:
                vf = _fragmento(v["legislationIdentifier"], urn_esperada, versao=True)
                if vf != fragmento:
                    raise ValueError("versão de outro dispositivo")
        if "hasPart" in node:
            pendentes.extend(_objetos(node["hasPart"], "hasPart"))
        try:
            caminho = lexml_para_caminho(fragmento)
        except ValueError:
            excluidos.append(Excluido(ident, "identificador_nao_conversivel"))
            continue
        if "/" in caminho or any(p.startswith("item") for p in caminho.split(".")):
            excluidos.append(Excluido(ident, "tipo_fora_do_escopo"))
            continue
        if caminho in dispositivos:
            dispositivos[caminho] = DispositivoCotejo("nao_comparavel", "caminho_duplicado")
        else:
            dispositivos[caminho] = _dispositivo(versoes, ident)
    return LeituraCotejo(urn_esperada, MappingProxyType(dispositivos), tuple(excluidos))


def _romano(numero: int) -> str | None:
    if not 0 < numero < 4000:
        return None
    partes = []
    for valor, simbolo in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
                           (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                           (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        qtd, numero = divmod(numero, valor)
        partes.append(simbolo * qtd)
    return "".join(partes)


def _rotulo(caminho: str) -> str | None:
    # Tabela fechada. Número, letra, caixa e delimitador têm de ser exatos.
    ultimo = caminho.split(".")[-1]
    if ultimo == "caput":
        ultimo = caminho.split(".")[0]
    if ultimo == "parunico":
        return "Parágrafo único. "
    if re.fullmatch(r"ali-[a-z]", ultimo):
        return ultimo[-1] + ") "
    m = re.fullmatch(r"(art|par|inc)([1-9][0-9]*)(-[A-Z])?", ultimo)
    if not m:
        return None
    tipo, numero, sufixo = m.groups()
    if tipo == "inc":
        romano = _romano(int(numero))
        return romano + (sufixo or "") + " - " if romano else None
    numero_rotulado = numero + "º" + (sufixo or "") if int(numero) < 10 else numero + (sufixo or "") + "."
    return ("Art. " if tipo == "art" else "§ ") + numero_rotulado + " "


def cotejar(caminho: str, estado_principal: str, texto_principal: str | None,
            leitura: LeituraCotejo | None) -> Concordancia:
    """Compara a redação inteira usando apenas literal/normalizado de textcmp."""
    if leitura is None or caminho not in leitura.dispositivos:
        return Concordancia("ausente")
    d = leitura.dispositivos[caminho]
    base = Concordancia("nao_comparavel", texto_cotejo=d.texto,
                        id_fonte=d.id_fonte, data_versao=d.data_versao)
    if estado_principal not in {"vigente", "revogado"}:
        return replace(base, motivo="principal_nao_comparavel")
    if d.estado not in {"vigente", "revogado"}:
        return replace(base, motivo=d.motivo or d.estado)
    if estado_principal != d.estado:
        return replace(base, estado="diverge_estado")
    if d.estado == "revogado":
        return replace(base, estado="concorda")
    if texto_principal is not None and not isinstance(texto_principal, str):
        raise ValueError("texto_principal: esperado texto ou None")
    a, b = texto_principal or "", d.texto or ""
    rotulo = _rotulo(caminho)
    if rotulo:
        # Só um lado perde o rótulo. Não retira prefixos de ambos nem em cascata.
        if a.startswith(rotulo) != b.startswith(rotulo):
            if a.startswith(rotulo):
                a = a[len(rotulo):]
            else:
                b = b[len(rotulo):]
    if not a.strip() or not b.strip():
        return replace(base, motivo="vazio")
    for modo in ("literal", "normalizado"):
        na, ta = normalize(a, modo)
        nb, tb = normalize(b, modo)
        if na == nb:
            return replace(base, estado="concorda", nivel=modo,
                           transformacoes=tuple(dict.fromkeys(ta + tb)))
    # Diagnóstico apenas: não autoriza concordância nem apaga espaços/símbolos.
    sem_pontuacao_a = "".join(c for c in na if not unicodedata.category(c).startswith("P"))
    sem_pontuacao_b = "".join(c for c in nb if not unicodedata.category(c).startswith("P"))
    return replace(base, estado="diverge_texto", so_pontuacao=sem_pontuacao_a == sem_pontuacao_b)
