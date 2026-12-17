"""Rito de release: nenhuma decisão de nome provisório e nenhuma menção provisória fora da lista fechada.

O marcador provisório é a sequência de quatro letras X (aqui escrita como `X{4}` para o próprio
arquivo não conter a sequência). A lista fechada (regra 5 da task num, `docs/decisoes/NUMERACAO-1.4.0.md`)
é por arquivo E por contexto: cada ocorrência tem de estar numa linha que case com um padrão
autorizado; o mesmo arquivo com outra ocorrência é pendência. Arquivo ilegível é pendência (não
há fiscalização possível), nunca conferência limpa.

Uso: python scripts/conferir_numeracao_decisoes.py  (exit 1 se sobrar pendência).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
MARCA = re.compile("X{4}")

# Contextos autorizados por arquivo: o trecho que casa é removido da linha; o que sobrar não pode ter a marca.
AUTORIZADOS: dict[str, tuple[str, ...]] = {
    # o supervisor troca na consolidação da release
    "CHANGELOG.md": (
        r"\(#103; decisão X{4}\)",
        r"parte 2; decisão X{4}, item 3 da 0106",
        r"na decisão X{4}, Parte 2\.",
        r"parte da listagem; decisão X{4}, itens 1 a 4 da decisão nova",
        r"Task J2\.3; decisão X{4}\)",
        r"Task J3\.1; decisão X{4}\)",
    ),
    # regra que manda o colaborador escrever a marca literal
    "CONTRIBUTING.md": (r"`docs/decisoes/X{4}-<tema>\.md`, com `X{4}` literal",),
    "docs/decisoes/0133-guia-de-contribuicao-externa.md": (
        r"`docs/decisoes/X{4}-<tema>\.md`, com `X{4}` literal no nome e no texto",
    ),
    # comentários que ficam até a tag (regra 5); as duas remissões da task unic (0151) NÃO constam e aparecem como pendência
    "freoa_verifica/service.py": (
        r"# X{4} / 3\.5az: o título legado pode ser uma remissão",
        r"# X{4}: última atribuição antes do recibo",
    ),
    # conteúdo congelado
    "tests/fixtures/citacao_0102_baseline.json": (
        r'"text": "ADCT, anexo e suplemento têm ID interno estendido \(decisão X{4}\)',
        r'"text": "Task 3\.7 \(N4 do issue #67, decisão X{4}\)',
    ),
    "tests/fixtures/html_devices_legado_669e11f.py.txt": (r'PARSER_VERSION = "1\.2\.8"  # 1\.2\.8: restrições N5 \(X{4}\)',),
    # a própria nota de numeração descreve a marca e as pendências
    "docs/decisoes/NUMERACAO-1.4.0.md": (
        r"\(antes `X{4}-<nome>\.md`\)",
        r"`# X{4} / 3\.5az: o título legado pode ser uma remissão, não a epígrafe\.`",
        r"`# X{4}: última atribuição antes do recibo, após situação, identidade e D4\.`",
        r"também com `X{4}` \(vieram da task unic\): `L menos S \(X{4}\)` e `# X{4}: a data só individualiza\.\.\.`",
        r"falha enquanto sobrar `X{4}` fora da lista fechada",
    ),
}
PREFIXOS_PERMITIDOS = ("entregaveis/", "docs/auditoria/")  # registro histórico


def _linha_autorizada(linha: str, padroes: tuple[str, ...]) -> bool:
    for p in padroes:
        linha = re.sub(p, "", linha)
    return not MARCA.search(linha)


def pendencias(raiz: Path = RAIZ) -> list[str]:
    arquivos = subprocess.run(
        ["git", "ls-files", "-z", "-co", "--exclude-standard"],  # noqa: S603, S607
        cwd=raiz, capture_output=True, text=True, check=True, encoding="utf-8",
    ).stdout.split("\0")
    achados = []
    for rel in arquivos:
        if not rel:
            continue  # terminador NUL da enumeração
        if re.match("X{4}-", Path(rel).name):
            achados.append(f"{rel}: arquivo de nome provisório")
            continue
        if rel.startswith(PREFIXOS_PERMITIDOS):
            continue
        try:
            texto = (raiz / rel).read_text(encoding="utf-8")
        except FileNotFoundError:
            continue  # rastreado e apagado no worktree
        except UnicodeDecodeError:
            continue  # binário: não é texto de remissão
        except OSError as e:
            achados.append(f"{rel}: ilegível, sem fiscalização possível ({type(e).__name__})")
            continue
        padroes = AUTORIZADOS.get(rel, ())
        for n, linha in enumerate(texto.splitlines(), 1):
            if MARCA.search(linha) and not _linha_autorizada(linha, padroes):
                achados.append(f"{rel}:{n}: {linha.strip()[:100]}")
    return achados


def main() -> int:
    achados = pendencias()
    for a in achados:
        print(a)
    return 1 if achados else 0


if __name__ == "__main__":
    sys.exit(main())
