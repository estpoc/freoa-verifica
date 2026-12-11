"""Carregamento único das fixtures dos pacotes de íntegras do STJ (`tests/fixtures/stj_integras/<aaaa-sN>/`).

Cada pasta tem `stj_integras_<aaaa_sN>_metadados.json` (`sintetica` no manifesto, inventado; nas pastas com JSON interno é idêntico a ele) e `stj_integras_<aaaa_sN>_textos.zip`.
Os textos do ZIP são INVENTADOS, na disposição do arquivo oficial (nomes de membro, ordem, `seqDocumento` e JSON interno inventado; categoria
`sintetica` no manifesto, com o hash do arquivo oficial de referência na descrição). Não troque nem apague estes arquivos por originais: recaptura oficial vai para OUTRA chave e OUTRA
pasta (docs/operacao/stj-integras-captura.md, seção 3, item 6).
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

RAIZ = Path(__file__).parent / "fixtures" / "stj_integras"
PASTAS_2022_2023 = ("2022-s2", "2023-s1", "2023-s2")
PASTA_ATUAL = "2024-s2"
PASTAS = (*PASTAS_2022_2023, PASTA_ATUAL)


def metadados(pasta: str) -> bytes:
    return (RAIZ / pasta / f"stj_integras_{pasta.replace('-', '_')}_metadados.json").read_bytes()


def zip_textos(pasta: str) -> bytes:
    return (RAIZ / pasta / f"stj_integras_{pasta.replace('-', '_')}_textos.zip").read_bytes()


def itens(pasta: str) -> list[dict]:
    return json.loads(metadados(pasta).decode("utf-8"))


def membros(pasta: str) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(zip_textos(pasta))) as z:
        return {i.filename: z.read(i) for i in z.infolist()}
