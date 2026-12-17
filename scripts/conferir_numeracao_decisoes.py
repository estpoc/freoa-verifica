"""Rito de release: nenhuma decisão `XXXX-*` e nenhuma menção `XXXX` fora da lista fechada (decisão 0133, NUMERACAO-1.4.0).

Uso: python scripts/conferir_numeracao_decisoes.py  (exit 1 se sobrar pendência).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

# Lista fechada: arquivos onde XXXX é legítimo (conteúdo congelado, histórico, regra literal ou pendência registrada).
PERMITIDOS = {
    "CHANGELOG.md",  # o supervisor troca na consolidação
    "CONTRIBUTING.md",  # regra que manda o colaborador escrever XXXX literal
    "freoa_verifica/service.py",  # comentários que ficam até a tag (NUMERACAO-1.4.0.md)
    "tests/fixtures/citacao_0102_baseline.json",
    "tests/fixtures/html_devices_legado_669e11f.py.txt",
    "docs/decisoes/0133-guia-de-contribuicao-externa.md",  # descreve a regra literal do colaborador
    "docs/decisoes/NUMERACAO-1.4.0.md",
    "scripts/conferir_numeracao_decisoes.py",
    "tests/test_numeracao_decisoes.py",
}
PREFIXOS_PERMITIDOS = ("entregaveis/", "docs/auditoria/")


def pendencias(raiz: Path = RAIZ) -> list[str]:
    arquivos = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],  # noqa: S603, S607
        cwd=raiz, capture_output=True, text=True, check=True, encoding="utf-8",
    ).stdout.splitlines()
    achados = []
    for rel in arquivos:
        if Path(rel).name.startswith("XXXX-"):
            achados.append(f"{rel}: arquivo XXXX-*")
            continue
        if rel in PERMITIDOS or rel.startswith(PREFIXOS_PERMITIDOS):
            continue
        try:
            texto = (raiz / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for n, linha in enumerate(texto.splitlines(), 1):
            if "XXXX" in linha:
                achados.append(f"{rel}:{n}: {linha.strip()[:100]}")
    return achados


def main() -> int:
    achados = pendencias()
    for a in achados:
        print(a)
    return 1 if achados else 0


if __name__ == "__main__":
    sys.exit(main())
