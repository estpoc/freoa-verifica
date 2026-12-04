"""Diagnóstico de tempos de teste no CI: lê os junit XML do workflow `ci-tempos.yml`.

Cada arquivo `junit-<os>-<versao>.xml` vira um job (`<os>-<versao>`). Cada `<testcase>` vira um item com
o tempo total (setup, call e teardown, por `-o junit_duration_report=total`). O CSV e o resumo servem para
decidir o que paralelizar ou cortar; o script não mede nada além do que o pytest já gravou.

Uso:
    python scripts/ci_tempos.py <dir-ou-arquivos...> --saida tempos.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import xml.etree.ElementTree as ET
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TempoTeste:
    nodeid: str
    arquivo: str
    job: str
    segundos: float


def _job(caminho: Path) -> str:
    nome = caminho.name
    if nome.startswith("junit-"):
        nome = nome[len("junit-"):]
    if nome.endswith(".xml"):
        nome = nome[: -len(".xml")]
    return nome


def _partes_classe(classname: str) -> tuple[list[str], list[str]]:
    """Separa `tests.test_x.TestY.TestZ` em (módulo, classes). Classe começa em maiúscula."""
    partes = [p for p in classname.split(".") if p]
    for i in range(1, len(partes)):
        if partes[i][:1].isupper():
            return partes[:i], partes[i:]
    return partes, []


def _item(caso: ET.Element, job: str) -> TempoTeste:
    modulo, classes = _partes_classe(caso.get("classname", ""))
    arquivo = caso.get("file") or ("/".join(modulo) + ".py" if modulo else "")
    nome = caso.get("name", "")
    nodeid = "::".join([p for p in [arquivo, *classes, nome] if p])
    return TempoTeste(
        nodeid=nodeid,
        arquivo=arquivo,
        job=job,
        segundos=float(caso.get("time") or 0.0),
    )


def _job_jsonl(caminho: Path) -> str:
    nome = caminho.name
    if nome.startswith("tempos-"):
        nome = nome[len("tempos-"):]
    if nome.endswith(".jsonl"):
        nome = nome[: -len(".jsonl")]
    return nome


def ler_jsonl(caminhos: list[Path]) -> list[TempoTeste]:
    """Lê o JSONL de `ci_tempos_plugin.py` (uma linha por fase); soma as fases de cada teste.

    Serve ao job cortado pelo limite de tempo, que não chega a gravar o junit.
    """
    arquivos: list[Path] = []
    for c in caminhos:
        arquivos.extend(sorted(c.rglob("*.jsonl")) if c.is_dir() else [c])
    tempos: list[TempoTeste] = []
    for arq in arquivos:
        job = _job_jsonl(arq)
        soma: dict[str, float] = defaultdict(float)
        for linha in arq.read_text(encoding="utf-8").splitlines():
            if not linha.strip():
                continue
            try:
                item = json.loads(linha)
            except json.JSONDecodeError:  # última linha truncada pelo corte do job
                continue
            soma[item["nodeid"]] += float(item.get("segundos") or 0.0)
        for nodeid, segundos in soma.items():
            tempos.append(TempoTeste(nodeid=nodeid, arquivo=nodeid.split("::", 1)[0], job=job, segundos=segundos))
    return tempos


def ler_entradas(caminhos: list[Path]) -> list[TempoTeste]:
    """Junit quando houver; JSONL só para os jobs sem junit (job cortado)."""
    xmls = [c for c in caminhos if c.is_dir() or c.suffix == ".xml"]
    jsonls = [c for c in caminhos if c.is_dir() or c.suffix == ".jsonl"]
    do_junit = ler_junit(xmls)
    com_junit = {t.job for t in do_junit}
    return do_junit + [t for t in ler_jsonl(jsonls) if t.job not in com_junit]


def ler_junit(caminhos: list[Path]) -> list[TempoTeste]:
    """Lê junit XML de arquivos ou, recursivamente, de diretórios."""
    xmls: list[Path] = []
    for c in caminhos:
        xmls.extend(sorted(c.rglob("*.xml")) if c.is_dir() else [c])
    tempos: list[TempoTeste] = []
    for xml in xmls:
        job = _job(xml)
        # entrada é junit gerado pelo pytest no nosso CI; só stdlib, sem defusedxml (decisão do plano)
        for caso in ET.parse(xml).getroot().iter("testcase"):  # noqa: S314
            tempos.append(_item(caso, job))
    return tempos


def pareto(tempos: list[TempoTeste], fracao: float = 0.8) -> list[TempoTeste]:
    """Menor prefixo, pelo tempo decrescente, cuja soma alcança `fracao` do total."""
    ordenados = sorted(tempos, key=lambda t: t.segundos, reverse=True)
    total = sum(t.segundos for t in ordenados)
    if total <= 0:
        return []
    alvo = fracao * total
    prefixo: list[TempoTeste] = []
    soma = 0.0
    for t in ordenados:
        prefixo.append(t)
        soma += t.segundos
        if soma >= alvo:
            break
    return prefixo


def gravar_csv(tempos: list[TempoTeste], saida: Path) -> None:
    ordenados = sorted(tempos, key=lambda t: t.segundos, reverse=True)
    with saida.open("w", encoding="utf-8", newline="") as f:
        escritor = csv.writer(f)
        escritor.writerow(["job", "arquivo", "nodeid", "segundos"])
        for t in ordenados:
            escritor.writerow([t.job, t.arquivo, t.nodeid, f"{t.segundos:.3f}"])


def resumo(tempos: list[TempoTeste]) -> list[str]:
    linhas: list[str] = []
    jobs = sorted({t.job for t in tempos})
    for job in jobs:
        do_job = [t for t in tempos if t.job == job]
        total = sum(t.segundos for t in do_job)
        linhas.append(f"== {job}: {total / 60:.1f} min, {len(do_job)} testes, "
                      f"pareto80={len(pareto(do_job))}")
        for t in sorted(do_job, key=lambda t: t.segundos, reverse=True)[:15]:
            linhas.append(f"   {t.segundos:10.2f}s  {t.nodeid}")
    por_arquivo: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for t in tempos:
        por_arquivo[t.arquivo][t.job] += t.segundos
    linhas.append("== por arquivo (segundos por job)")
    for arquivo, porjob in sorted(por_arquivo.items(), key=lambda kv: -sum(kv[1].values())):
        detalhe = " ".join(f"{j}={porjob[j]:.1f}" for j in jobs if j in porjob)
        linhas.append(f"   {sum(porjob.values()):10.2f}s  {arquivo}  [{detalhe}]")
    return linhas


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Tempos por teste dos junit XML do CI.")
    ap.add_argument("entradas", nargs="+", type=Path, help="diretórios, junit XML ou JSONL do plugin")
    ap.add_argument("--saida", required=True, type=Path, help="CSV de saída")
    args = ap.parse_args(argv)
    tempos = ler_entradas(args.entradas)
    gravar_csv(tempos, args.saida)
    for linha in resumo(tempos):
        print(linha)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
