"""Épocas do pacote de íntegras do STJ: leitura por assinatura fechada, camada pura (decisão XXXX).

Entrada: os bytes dos metadados do dia e os bytes do ZIP de textos. Saída: um `Pacote` no formato canônico da
época atual, ou a recusa do par inteiro. Sem rede, banco, relógio nem vínculo com espelho.

A época de cada metadado é identificada pelo CONJUNTO EXATO de chaves e pelo tipo de cada valor; a disposição do
ZIP, pelos nomes dos membros. O que está fora de toda assinatura é `epoca_nao_prevista`; metadados de uma época
com ZIP de outra são `epoca_mista`. Nos dois casos o par é recusado e nenhum item sai (nunca vínculo parcial).
Cada época vista é uma regra explícita abaixo, com a fixture que a prova; nenhuma regra afrouxa a leitura geral
(`stj_integras`: UTF-8 estrito, ZIP estrito, limites).

Épocas (as formas abaixo são as das quatro capturas reais de 08/12/2026 e da fixture herdada do ramo; nada além delas):

- `atual` (capturas de 2024 e fixture `metadados.json` do ramo): `SeqDocumento`, `NM_MINISTRO`, `dataPublicacao`
  `AAAA-MM-DD`, `dataDistribuição` (com cedilha) em texto, `assuntos` em texto, `recurso` em sigla ou nulo,
  `descricaoMonocratica` texto ou nulo; ZIP com `<seq>.txt` na raiz. O item passa sem alteração, desde que
  `dataPublicacao`, `dataRecebimento` e `dataDistribuição` sejam exatamente `AAAA-MM-DD` e data real do calendário
  (senão o item é recusado, `data_publicacao_invalida`, `data_recebimento_invalida` ou `data_distribuicao_invalida`, e o
  pacote segue). Forma sem a cedilha,
  `dataDistribuição` ou `assuntos` nulos: nenhuma fixture os prova, logo `epoca_nao_prevista` (restrição desta camada;
  `ler_metadados`, portado, não a faz).
- `2022_2023` (capturas de 23/12/2022, 04/01/2023 e 11/07/2023): `seqDocumento` e `ministro`, datas em inteiro de
  milissegundos, `processo` com espaços à direita, `recurso` por extenso ou nulo, `teor` texto ou nulo; ZIP com
  `AAAAMMDD/<seq>.txt` e `metadadosAAAAMMDD.json` na raiz, idêntico byte a byte aos metadados externos.

Regras da época `2022_2023`:

- `dataPublicacao` em milissegundos vira `AAAA-MM-DD` só se for exatamente 00:00:00.000 em -03:00 ou em -02:00 e,
  com ZIP em subpasta, se a data for o dia do ZIP (pasta ou nome do JSON interno; `data_publicacao_diverge_do_dia_do_zip`). Sem pasta para
  conferir o dia (ZIP vazio), vale só a meia-noite em -03:00. Outro instante recusa o item
  (`data_publicacao_nao_e_meia_noite_brt`). O -02:00 foi visto em dois dias (02:00Z em 23/12/2022 e 04/01/2023), sem
  explicação confirmada. `dataRecebimento` e `dataDistribuicao` não são convertidas (nem sempre caem à
  meia-noite): ficam em `ItemPacote.literais`, em milissegundos.
- `recurso` por extenso NÃO é traduzido: fica literal em `ItemPacote.recurso_por_extenso`, e `metadados` não leva a
  chave `recurso`. ATENÇÃO ao vínculo: o `_classe_da_integra` do ramo `feat/stj-integras-1.4` lê um item sem a chave
  `recurso` como "sem recurso"; quem vincular itens desta época TEM de consultar `recurso_por_extenso` (ponto aberto,
  sem sentinela inventada).
- `processo` perde os espaços à direita.
- `seqDocumento` repetido: cópias idênticas colapsam (contadas); com dados diferentes todas as cópias são
  recusadas (`seq_repetido_divergente`), sem escolher uma (caso não observado nas fixtures; regra conservadora). A
  regra vale nas duas épocas.

Par incoerente: texto no ZIP cujo `seq` não existe nos metadados (pacote de outro dia, por exemplo) recusa o par
(`texto_sem_metadado`); o inverso, item sem texto no ZIP, segue valendo.

Pacote DIÁRIO com itens de mais de uma `dataPublicacao` legível (entregues ou recusados por outro motivo; na `2022_2023`
sem dia de pasta, depois da conversão) recusa o par (`datas_de_publicacao_mistas`); medido: cada captura real e o par
herdado têm uma só data. Texto do ZIP cujo `seq` não tem item ENTREGUE não é entregue: sai em `textos_recusados` com
o motivo `item_nao_entregue`.

`duplicatas_identicas` conta só as cópias colapsadas em item ENTREGUE; cópias de item recusado não entram.

Recusas além das do par: chave repetida num objeto dos metadados (`metadados_chave_repetida`) e as quatro
exceções que as funções portadas deixam escapar sem ser `IntegrasInvalidas` (inteiro de mais de 4.300 dígitos,
JSON profundo demais, versão de ZIP não suportada, nome com flag UTF-8 inválido) viram `IntegrasInvalidas` com motivo
aqui; as funções portadas, chamadas direto, mantêm o comportamento do ramo, salvo as TRÊS diferenças da porta, no leitor
de ZIP: membro com tipo declarado que não é arquivo regular (e atributo DOS fora de {0x0, 0x20}); flags fora do conjunto
fechado; texto vazio, ou só de espaço, BOM ou NUL, como entrada recusada (`zip_texto_vazio`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from freoa_verifica.connectors.stj_integras import (
    IntegrasInvalidas, ler_metadados, nomes_do_zip, papel_raiz, percorrer_zip)
from freoa_verifica.texto_resposta import interpretar

EPOCA_ATUAL = "atual"
EPOCA_2022_2023 = "2022_2023"
EPOCA_VAZIA = "vazia"  # dia sem item algum e ZIP sem membro: nada a distinguir

DISPOSICAO_RAIZ = "raiz"
DISPOSICAO_SUBPASTA = "subpasta_data"
DISPOSICAO_VAZIA = "vazia"

EPOCA_NAO_PREVISTA = "epoca_nao_prevista"
EPOCA_MISTA = "epoca_mista"
METADADOS_INTERNOS_DIVERGENTES = "metadados_internos_divergentes"
TEXTO_SEM_METADADO = "texto_sem_metadado"
DATAS_MISTAS = "datas_de_publicacao_mistas"
SEM_ITEM_ENTREGUE = "item_nao_entregue"  # motivo de texto do ZIP cujo item não foi entregue (em `textos_recusados`)


class PacoteRecusado(IntegrasInvalidas):
    """Par metadados + ZIP recusado por inteiro; `motivo` é um dos cinco acima e `detalhe` não leva dado do pacote
    além de nomes de chave e de membro."""

    def __init__(self, motivo: str, detalhe: str = "") -> None:
        super().__init__(f"{motivo}: {detalhe}" if detalhe else motivo)
        self.motivo = motivo
        self.detalhe = detalhe


@dataclass(frozen=True)
class Recusa:
    """Item recusado por regra da época; o pacote segue."""
    seq: str
    motivo: str


@dataclass(frozen=True)
class ItemPacote:
    seq: str
    epoca: str
    metadados: dict[str, Any]  # formato canônico da época atual (ver o docstring do módulo)
    recurso_por_extenso: str | None = None  # só na época 2022_2023; literal, nunca traduzido
    literais: dict[str, Any] = field(default_factory=dict)  # campos da época sem equivalente canônico


@dataclass(frozen=True)
class Pacote:
    epoca: str
    disposicao: str
    itens: tuple[ItemPacote, ...]
    textos: dict[str, tuple[str | None, str]]  # SeqDocumento -> (texto ou None se não UTF-8, sha256 dos bytes)
    textos_recusados: dict[str, str]  # SeqDocumento -> motivo (entrada do ZIP recusada, texto vazio ou sem item entregue; o pacote segue)
    recusas: tuple[Recusa, ...]
    duplicatas_identicas: int  # cópias idênticas de um mesmo seqDocumento, colapsadas


# --- assinaturas fechadas ---------------------------------------------------------------------------------------

_Assinatura = dict[str, frozenset[str]]


def _t(*tipos: str) -> frozenset[str]:
    return frozenset(tipos)


_ASSINATURAS: dict[str, tuple[_Assinatura, ...]] = {
    EPOCA_ATUAL: ({
        "SeqDocumento": _t("int"), "dataPublicacao": _t("str"), "tipoDocumento": _t("str"),
        "numeroRegistro": _t("str"), "processo": _t("str"), "dataRecebimento": _t("str"),
        "dataDistribuição": _t("str"), "NM_MINISTRO": _t("str"), "recurso": _t("str", "null"), "teor": _t("str"),
        "descricaoMonocratica": _t("str", "null"), "assuntos": _t("str"),
    },),
    EPOCA_2022_2023: ({
        "seqDocumento": _t("int"), "dataPublicacao": _t("int"), "tipoDocumento": _t("str"),
        "numeroRegistro": _t("str"), "processo": _t("str"), "dataRecebimento": _t("int"),
        "dataDistribuicao": _t("int"), "ministro": _t("str"), "recurso": _t("str", "null"),
        "teor": _t("str", "null"), "descricaoMonocratica": _t("str", "null"), "assuntos": _t("str"),
    },),
}


def _tipo(v: Any) -> str:
    """Nome do tipo JSON; `bool` não é inteiro."""
    if v is None:
        return "null"
    if type(v) is int:
        return "int"
    if type(v) is str:
        return "str"
    return "outro"


def _casa(item: dict[str, Any], assinatura: _Assinatura) -> bool:
    return set(item) == set(assinatura) and all(_tipo(item[k]) in assinatura[k] for k in assinatura)


def _epoca_do_item(item: dict[str, Any]) -> str | None:
    for epoca, assinaturas in _ASSINATURAS.items():
        if any(_casa(item, a) for a in assinaturas):
            return epoca
    return None


# --- disposição do ZIP ------------------------------------------------------------------------------------------

_SUBPASTA = re.compile(r"([0-9]{8})/[0-9]{1,15}\.txt")
_JSON_INTERNO = re.compile(r"metadados([0-9]{8})\.json")


def _dia_valido(aaaammdd: str) -> bool:
    try:
        date(int(aaaammdd[:4]), int(aaaammdd[4:6]), int(aaaammdd[6:]))
    except ValueError:
        return False
    return True


def _disposicao(nomes: list[str]) -> tuple[str, str | None]:
    """(disposição, AAAAMMDD da subpasta). Fora das duas disposições vistas: `epoca_nao_prevista`."""
    if not nomes:
        return DISPOSICAO_VAZIA, None
    if all(papel_raiz(n) is not None for n in nomes):
        return DISPOSICAO_RAIZ, None
    em_pasta = [m for n in nomes if (m := _SUBPASTA.fullmatch(n))]
    jsons = [m.group(1) for n in nomes if (m := _JSON_INTERNO.fullmatch(n))]
    if len(jsons) == 1 and len(em_pasta) + 1 == len(nomes):  # um JSON na raiz e todo o resto em AAAAMMDD/
        dia = jsons[0]
        if _dia_valido(dia) and all(m.group(1) == dia for m in em_pasta):
            return DISPOSICAO_SUBPASTA, dia
    raise PacoteRecusado(EPOCA_NAO_PREVISTA, "disposicao_do_zip_nao_prevista")


_COMPATIVEIS = frozenset({(EPOCA_ATUAL, DISPOSICAO_RAIZ), (EPOCA_2022_2023, DISPOSICAO_SUBPASTA)})


# --- normalização -----------------------------------------------------------------------------------------------

_UTC = timezone.utc
# O portal grava `dataPublicacao` como a meia-noite do dia em -03:00 ou em -02:00 (visto em 23/12/2022 e 04/01/2023, em que
# o instante é 02:00Z; sem explicação confirmada). Nenhum outro deslocamento vale; sem dia de pasta, só -03:00.
_FUSOS = (timezone(timedelta(hours=-3)), timezone(timedelta(hours=-2)))
_ORIGEM = datetime(1970, 1, 1, tzinfo=_UTC)


class _ItemRecusado(Exception):
    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


def _data_de_milissegundos(ms: int, fusos: tuple[timezone, ...] = _FUSOS) -> str:
    """Instante em ms desde 1970 -> `AAAA-MM-DD`, só se for exatamente 00:00:00.000 em um dos `fusos`."""
    if ms < 0:
        raise _ItemRecusado("data_publicacao_fora_do_intervalo")
    try:
        instante = _ORIGEM + timedelta(milliseconds=ms)
        locais = [instante.astimezone(f) for f in fusos]
    except OverflowError as exc:
        raise _ItemRecusado("data_publicacao_fora_do_intervalo") from exc
    for local in locais:
        if local.time() == time(0):
            return local.date().isoformat()
    raise _ItemRecusado("data_publicacao_nao_e_meia_noite_brt")


_SEQ_MAXIMO = 10**15


def _seq(valor: int) -> str:
    if not 0 <= valor < _SEQ_MAXIMO:
        raise _ItemRecusado("seq_invalido")
    return str(valor)


_DATA_ATUAL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")  # fullmatch: sem \n final nem dígitos Unicode


def _data_atual_valida(texto: str) -> bool:
    """`AAAA-MM-DD` exato e data do calendário (nada de `2024-02-30`, `20241126` nem `2024-W48-2`)."""
    if not _DATA_ATUAL.fullmatch(texto):
        return False
    try:
        date(int(texto[:4]), int(texto[5:7]), int(texto[8:]))
    except ValueError:
        return False
    return True


def _normalizar_atual(item: dict[str, Any], dia: str | None) -> ItemPacote:
    seq = _seq(item["SeqDocumento"])
    # a assinatura só prova o tipo (texto); o valor é conferido aqui, nas três datas textuais (medido: 903 valores reais, todos válidos)
    for campo, motivo in (("dataPublicacao", "data_publicacao_invalida"), ("dataRecebimento", "data_recebimento_invalida"),
                          ("dataDistribuição", "data_distribuicao_invalida")):
        if not _data_atual_valida(item[campo]):
            raise _ItemRecusado(motivo)
    return ItemPacote(seq=seq, epoca=EPOCA_ATUAL, metadados=dict(item))


def _normalizar_2022_2023(item: dict[str, Any], dia: str | None) -> ItemPacote:
    seq = _seq(item["seqDocumento"])
    # sem dia de pasta para conferir, o -02:00 não vale: só a meia-noite em -03:00
    data = _data_de_milissegundos(item["dataPublicacao"], _FUSOS if dia is not None else _FUSOS[:1])
    if dia is not None and data.replace("-", "") != dia:  # o dia do ZIP (pasta ou nome do JSON interno) é o da publicação
        raise _ItemRecusado("data_publicacao_diverge_do_dia_do_zip")
    canonico = {
        "SeqDocumento": item["seqDocumento"], "dataPublicacao": data,
        "tipoDocumento": item["tipoDocumento"], "numeroRegistro": item["numeroRegistro"],
        "processo": item["processo"].rstrip(), "NM_MINISTRO": item["ministro"], "teor": item["teor"],
        "descricaoMonocratica": item["descricaoMonocratica"], "assuntos": item["assuntos"],
    }
    return ItemPacote(
        seq=seq, epoca=EPOCA_2022_2023, metadados=canonico, recurso_por_extenso=item["recurso"],
        literais={"dataRecebimento": item["dataRecebimento"], "dataDistribuicao": item["dataDistribuicao"]},
    )


_NORMALIZAR = {EPOCA_ATUAL: _normalizar_atual, EPOCA_2022_2023: _normalizar_2022_2023}
_CHAVE_SEQ = {EPOCA_ATUAL: "SeqDocumento", EPOCA_2022_2023: "seqDocumento"}


def _epoca_dos_metadados(itens: list[dict[str, Any]]) -> str:
    if not itens:
        return EPOCA_VAZIA
    epocas: set[str] = set()
    for i, item in enumerate(itens):
        epoca = _epoca_do_item(item)
        if epoca is None:
            chaves = [k[:40] for k in sorted(item)[:20]]  # nomes de chave limitados: o detalhe não cresce com o pacote
            raise PacoteRecusado(EPOCA_NAO_PREVISTA, f"item {i}: chaves {chaves} fora de toda assinatura")
        epocas.add(epoca)
    if len(epocas) > 1:
        raise PacoteRecusado(EPOCA_NAO_PREVISTA, "itens_de_epocas_diferentes")
    return next(iter(epocas))


def _par_sem_chave_repetida(pares: list[tuple[str, Any]]) -> dict[str, Any]:
    objeto: dict[str, Any] = {}
    for chave, valor in pares:
        if chave in objeto:
            raise IntegrasInvalidas("metadados_chave_repetida")
        objeto[chave] = valor
    return objeto


def _conferir_chaves_repetidas(metadados: bytes, content_type: str | None) -> None:
    """`json.loads` aceita chave repetida em silêncio (vale a última): aqui ela recusa o par. Roda depois de
    `ler_metadados`, que já validou a interpretação e o UTF-8."""
    json.loads(interpretar(metadados, content_type).texto, object_pairs_hook=_par_sem_chave_repetida)


# Exceções que as funções portadas (decisão 0044 do ramo) deixam escapar sem serem `IntegrasInvalidas`.
_MOTIVOS_ESCAPADOS = (
    (UnicodeDecodeError, "zip_nome_nao_utf8"), (RecursionError, "metadados_json_profundo_demais"),
    (NotImplementedError, "zip_versao_nao_suportada"), (ValueError, "metadados_inteiro_fora_do_limite"),
)


def ler_pacote(metadados: bytes, textos_zip: bytes, *, content_type: str | None = None) -> Pacote:
    """Recusa o que as funções portadas deixam escapar (ver `_MOTIVOS_ESCAPADOS`) com motivo, como `IntegrasInvalidas`."""
    try:
        return _ler_pacote(metadados, textos_zip, content_type)
    except IntegrasInvalidas:
        raise
    except tuple(t for t, _ in _MOTIVOS_ESCAPADOS) as exc:
        motivo = next(m for t, m in _MOTIVOS_ESCAPADOS if isinstance(exc, t))
        raise IntegrasInvalidas(motivo) from exc


def _ler_pacote(metadados: bytes, textos_zip: bytes, content_type: str | None) -> Pacote:
    """Lê o par do dia: identifica a época dos metadados e a disposição do ZIP, confere que combinam e normaliza.

    Recusa o par inteiro (`PacoteRecusado`, subclasse de `IntegrasInvalidas`) por `epoca_nao_prevista`,
    `epoca_mista`, `metadados_internos_divergentes`, `texto_sem_metadado` ou `datas_de_publicacao_mistas`; recusa pelas regras gerais (`IntegrasInvalidas`: UTF-8,
    ZIP estrito, limites) como a leitura da época atual. Item recusado por regra da época vai a `Pacote.recusas`.
    """
    brutos = ler_metadados(metadados, content_type)
    _conferir_chaves_repetidas(metadados, content_type)
    epoca = _epoca_dos_metadados(brutos)
    disposicao, dia = _disposicao(nomes_do_zip(textos_zip))
    if epoca == EPOCA_VAZIA:
        if disposicao != DISPOSICAO_VAZIA:
            raise PacoteRecusado(EPOCA_NAO_PREVISTA, "metadados_vazios_com_membros_no_zip")
    elif disposicao != DISPOSICAO_VAZIA and (epoca, disposicao) not in _COMPATIVEIS:
        raise PacoteRecusado(EPOCA_MISTA, f"metadados={epoca}; zip={disposicao}")
    if disposicao == DISPOSICAO_SUBPASTA:
        interno = f"metadados{dia}.json"

        def papel(nome: str) -> tuple[str, str] | None:
            if nome == interno:
                return "metadados", nome
            m = _SUBPASTA.fullmatch(nome)
            return ("texto", nome.rsplit("/", 1)[1][:-4]) if m and m.group(1) == dia else None

        textos, recusados, membros = percorrer_zip(textos_zip, papel)
        if membros.get(interno) != metadados:
            raise PacoteRecusado(METADADOS_INTERNOS_DIVERGENTES, interno)
    else:
        textos, recusados, _ = percorrer_zip(textos_zip, papel_raiz)
    _conferir_textos_com_metadados(brutos, epoca, textos, recusados)
    itens, recusas, duplicatas = _normalizar(brutos, epoca, dia)
    # pacote DIÁRIO: uma só data de publicação, contada sobre TODO item de data legível (entregue ou recusado por outro motivo,
    # inclusive `seq_repetido_divergente`); medido nas quatro capturas reais e no par herdado
    # (com dia de pasta na `2022_2023` o dia é a âncora: item de outro dia sai sozinho, `data_publicacao_diverge_do_dia_do_zip`)
    datas = {d for d in (_data_legivel(i, epoca, dia) for i in brutos) if d is not None} if dia is None else set()
    if len(datas) > 1:
        raise PacoteRecusado(DATAS_MISTAS, f"{len(datas)} datas de publicação diferentes entre os itens")
    entregues = {i.seq for i in itens}  # texto cujo seq não tem item ENTREGUE não é entregue
    for seq in [q for q in textos if q not in entregues]:
        del textos[seq]
        recusados[seq] = SEM_ITEM_ENTREGUE
    return Pacote(
        epoca=epoca, disposicao=disposicao, itens=tuple(itens), textos=textos, textos_recusados=recusados,
        recusas=tuple(recusas), duplicatas_identicas=duplicatas)


def _data_legivel(item: dict[str, Any], epoca: str, dia: str | None) -> str | None:
    """`AAAA-MM-DD` da publicação do item bruto, ou None se não é legível (a regra da época a recusaria)."""
    if epoca == EPOCA_ATUAL:
        data = item["dataPublicacao"]
        return data if _data_atual_valida(data) else None
    try:
        return _data_de_milissegundos(item["dataPublicacao"], _FUSOS if dia is not None else _FUSOS[:1])
    except _ItemRecusado:
        return None


def _conferir_textos_com_metadados(
        brutos: list[dict[str, Any]], epoca: str, textos: dict[str, Any], recusados: dict[str, str]) -> None:
    """Texto do ZIP cujo `seq` não existe nos metadados é par incoerente (pacote de outro dia, por exemplo): recusa o par.

    Vale para toda entrada do ZIP (aceita ou recusada por divergência local x central) e compara com o `seq` BRUTO de
    cada item, mesmo o do item que a regra da época recusa depois. A recíproca não vale: item sem texto no ZIP segue.
    """
    if epoca == EPOCA_VAZIA:
        return
    conhecidos = {str(item[_CHAVE_SEQ[epoca]]) for item in brutos}
    sem_item = (set(textos) | set(recusados)) - conhecidos
    if sem_item:
        raise PacoteRecusado(TEXTO_SEM_METADADO, f"{len(sem_item)} texto(s) do ZIP sem item nos metadados")


def _normalizar(brutos: list[dict[str, Any]], epoca: str, dia: str | None) -> tuple[list[ItemPacote], list[Recusa], int]:
    if epoca == EPOCA_VAZIA:
        return [], [], 0
    grupos: dict[Any, list[dict[str, Any]]] = {}
    itens: list[ItemPacote] = []
    recusas: list[Recusa] = []
    duplicatas = 0
    for item in brutos:
        valor = item[_CHAVE_SEQ[epoca]]
        if not 0 <= valor < _SEQ_MAXIMO:  # antes de agrupar: inteiros k*(2^61-1) colidem no hash e custariam O(n²)
            recusas.append(Recusa(str(valor)[:20], "seq_invalido"))
            continue
        grupos.setdefault(valor, []).append(item)
    for chave, grupo in grupos.items():
        rotulo = str(chave)
        if any(g != grupo[0] for g in grupo):  # mesmo seq com dados diferentes: nenhum vale, nunca se escolhe
            recusas.extend(Recusa(rotulo, "seq_repetido_divergente") for _ in grupo)
            continue
        try:
            itens.append(_NORMALIZAR[epoca](grupo[0], dia))
        except _ItemRecusado as exc:
            recusas.extend(Recusa(rotulo, exc.motivo) for _ in grupo)
            continue
        duplicatas += len(grupo) - 1  # só o que foi colapsado em item entregue
    return itens, recusas, duplicatas
