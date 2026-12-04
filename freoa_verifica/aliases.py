"""Apelidos estáveis de obras normativas brasileiras → WorkKey."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WorkKey:
    """Chave de obra normativa (autoridade + espécie + número + ano)."""

    authority: str  # federal|cvm|cmn|bcb|stf|stj
    kind: str
    number: str
    year: int


# Apelidos canônicos (chave = fold_alias; valor = WorkKey).
_LSA = WorkKey("federal", "lei", "6404", 1976)
_CVM_LEI = WorkKey("federal", "lei", "6385", 1976)
_CC = WorkKey("federal", "lei", "10406", 2002)
_CPC = WorkKey("federal", "lei", "13105", 2015)
_CDC = WorkKey("federal", "lei", "8078", 1990)
_LRF_FALENCIAS = WorkKey("federal", "lei", "11101", 2005)
_LRF_RESPONSABILIDADE = WorkKey("federal", "lei_complementar", "101", 2000)
_CF = WorkKey("federal", "constituicao", "1988", 1988)

# LRF é ambíguo: Lei 11.101/2005 (falências) vs LC 101/2000 (responsabilidade fiscal).
LRF_CANDIDATES: tuple[WorkKey, WorkKey] = (_LRF_FALENCIAS, _LRF_RESPONSABILIDADE)

# Códigos e leis de uso corrente com alvo inequívoco: (obra, nomes). "Lei de Licitações" fica de fora (8.666 x 14.133).
# O Código Penal Militar e o Código de Processo Penal Militar entram só para não serem lidos como o Código Penal e o CPP.
_CODIGOS_E_LEIS: tuple[tuple[WorkKey, tuple[str, ...]], ...] = (
    (WorkKey("federal", "decreto_lei", "2848", 1940), ("Código Penal", "CP")),
    (WorkKey("federal", "decreto_lei", "3689", 1941), ("Código de Processo Penal", "CPP")),
    (WorkKey("federal", "decreto_lei", "1001", 1969), ("Código Penal Militar", "CPM")),
    (WorkKey("federal", "decreto_lei", "1002", 1969), ("Código de Processo Penal Militar", "CPPM")),
    (WorkKey("federal", "decreto_lei", "5452", 1943), ("Consolidação das Leis do Trabalho", "CLT")),
    (WorkKey("federal", "lei", "5172", 1966), ("Código Tributário Nacional", "CTN")),
    (WorkKey("federal", "lei", "8069", 1990), ("Estatuto da Criança e do Adolescente", "ECA")),
    (WorkKey("federal", "lei", "10257", 2001), ("Estatuto da Cidade",)),
    (WorkKey("federal", "decreto_lei", "4657", 1942), ("Lei de Introdução às Normas do Direito Brasileiro", "LINDB")),
    (WorkKey("federal", "lei", "9503", 1997), ("Código de Trânsito Brasileiro", "CTB")),
    (WorkKey("federal", "lei", "4737", 1965), ("Código Eleitoral",)),
    (WorkKey("federal", "lei", "8429", 1992), ("Lei de Improbidade Administrativa", "Lei de Improbidade")),
    (WorkKey("federal", "lei", "10741", 2003), ("Estatuto da Pessoa Idosa", "Estatuto do Idoso")),
    (WorkKey("federal", "lei", "12965", 2014), ("Marco Civil da Internet",)),
)

# Nomes (dobrados) que também designaram um código anterior de mesmo nome (Código Penal de 1890, códigos de processo penal
# estaduais, Códigos Eleitorais de 1932 e 1950...). Sem a data de origem o nome não diz qual é: a citação fica sempre `provavel`.
APELIDOS_COM_ANTECESSOR: frozenset[str] = frozenset(
    {"codigo penal", "cp", "codigo de processo penal", "cpp", "codigo penal militar", "cpm",
     "codigo de processo penal militar", "cppm", "codigo eleitoral"}
)

# Apelidos curtos que exigem contexto normativo (art., §, inciso, do/da).
CONTEXT_REQUIRED_ALIASES: frozenset[str] = frozenset({"cc", "cf", "cp", "cpp", "eca", "ctb", "cpm", "cppm"})

ALIASES: dict[str, WorkKey] = {
    "lei das s.a.": _LSA,
    "lei das s.a": _LSA,
    "lei das sa": _LSA,
    "lsa": _LSA,
    "lei das sociedades por acoes": _LSA,
    "lei do mercado de capitais": _CVM_LEI,
    "lei da cvm": _CVM_LEI,
    "codigo civil": _CC,
    "cc": _CC,
    "cpc": _CPC,
    "codigo de processo civil": _CPC,
    "cdc": _CDC,
    "codigo de defesa do consumidor": _CDC,
    "lei de falencias": _LRF_FALENCIAS,
    # "lrf" tratado à parte (ambíguo) — não entra em ALIASES unívoco
    "lei anticorrupcao": WorkKey("federal", "lei", "12846", 2013),
    "lgpd": WorkKey("federal", "lei", "13709", 2018),
    "marco da securitizacao": WorkKey("federal", "lei", "14430", 2022),
    "lei de arbitragem": WorkKey("federal", "lei", "9307", 1996),
    "constituicao": _CF,
    "cf": _CF,
    "cf/88": _CF,
    "adct": _CF,
    "ato das disposicoes constitucionais transitorias": _CF,
    "constituicao federal": _CF,
}

# Formas de superfície (com e sem acento) para regex de extração.
ALIAS_SURFACES: list[tuple[str, WorkKey]] = [
    ("Lei das Sociedades por Ações", _LSA),
    ("Lei das Sociedades por Acoes", _LSA),
    ("Lei das S.A.", _LSA),
    ("Lei das S.A", _LSA),
    ("LSA", _LSA),
    ("Lei do Mercado de Capitais", _CVM_LEI),
    ("Lei da CVM", _CVM_LEI),
    ("Código Civil", _CC),
    ("Codigo Civil", _CC),
    ("CC", _CC),
    ("Código de Processo Civil", _CPC),
    ("Codigo de Processo Civil", _CPC),
    ("CPC", _CPC),
    ("Código de Defesa do Consumidor", _CDC),
    ("Codigo de Defesa do Consumidor", _CDC),
    ("CDC", _CDC),
    ("Lei de Falências", _LRF_FALENCIAS),
    ("Lei de Falencias", _LRF_FALENCIAS),
    ("Lei de Recuperação e Falências", _LRF_FALENCIAS),
    ("Lei de Recuperacao e Falencias", _LRF_FALENCIAS),
    ("Lei de Recuperação Judicial e Falências", _LRF_FALENCIAS),
    ("Lei de Recuperacao Judicial e Falencias", _LRF_FALENCIAS),
    ("Lei de Recuperação de Empresas e Falências", _LRF_FALENCIAS),
    ("LRF", _LRF_FALENCIAS),  # ambiguidade resolvida em citation.extract
    ("Lei Anticorrupção", WorkKey("federal", "lei", "12846", 2013)),
    ("Lei Anticorrupcao", WorkKey("federal", "lei", "12846", 2013)),
    ("LGPD", WorkKey("federal", "lei", "13709", 2018)),
    ("Marco da Securitização", WorkKey("federal", "lei", "14430", 2022)),
    ("Marco da Securitizacao", WorkKey("federal", "lei", "14430", 2022)),
    ("Lei de Arbitragem", WorkKey("federal", "lei", "9307", 1996)),
    ("Constituição Federal", _CF),
    ("Constituicao Federal", _CF),
    ("Constituição", _CF),
    ("Constituicao", _CF),
    ("Ato das Disposições Constitucionais Transitórias", _CF),
    ("Ato das Disposicoes Constitucionais Transitorias", _CF),
    ("ADCT", _CF),
    ("CF/88", _CF),
    ("CF", _CF),
]


def _sem_acento(text: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


# Os apelidos acima NÃO entram em `ALIASES` nem em `ALIAS_SURFACES`: o extrator os reconhece numa segunda passada que não altera
# nada do que a primeira emite (ver `citation.extract`). Só a citação isolada confirma o artigo; os que o projeto já tinha não mudam.
ALIASES_NOVOS: dict[str, WorkKey] = {}
ALIAS_SURFACES_NOVOS: list[tuple[str, WorkKey]] = []
for _obra, _nomes in _CODIGOS_E_LEIS:
    for _nome in _nomes:
        ALIASES_NOVOS[" ".join(_sem_acento(_nome).lower().split())] = _obra
        ALIAS_SURFACES_NOVOS.append((_nome, _obra))
        if _sem_acento(_nome) != _nome:
            ALIAS_SURFACES_NOVOS.append((_sem_acento(_nome), _obra))
APELIDOS_NOVOS: frozenset[str] = frozenset(ALIASES_NOVOS)


def fold_alias(text: str) -> str:
    """Normaliza texto para busca em ALIASES (minúsculas, sem diacríticos)."""
    import unicodedata

    nfkd = unicodedata.normalize("NFKD", text)
    bare = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(bare.lower().split())


def lookup_alias(text: str) -> WorkKey | None:
    key = fold_alias(text)
    if key == "lrf":
        return None  # ambíguo — ver lookup_lrf / citation
    return ALIASES.get(key)


def lookup_lrf(text: str, surrounding: str | None = None) -> list[WorkKey]:
    """Resolve LRF: se o entorno explicita a lei, devolve só ela; senão ambas."""
    ctx = surrounding or text
    folded = fold_alias(ctx)
    # LC 101 / Lei Complementar 101 / responsabilidade fiscal
    if re_search_lc101(folded) or "responsabilidade fiscal" in folded:
        return [_LRF_RESPONSABILIDADE]
    # Lei 11.101 / falências
    if (
        "11.101" in ctx
        or "11101" in folded.replace(".", "")
        or "falenc" in folded
        or "recuperacao judicial" in folded
        or "recuperação judicial" in fold_alias(ctx)
    ):
        return [_LRF_FALENCIAS]
    return list(LRF_CANDIDATES)


def re_search_lc101(folded: str) -> bool:
    import re

    return bool(
        re.search(
            r"\b(?:lc|lei\s+complementar)\s*(?:n[º°o.]?\s*)?101\b",
            folded,
            re.I,
        )
    )
