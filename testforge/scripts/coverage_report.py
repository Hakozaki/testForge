#!/usr/bin/env python3
"""Resumo de cobertura de linhas e branches a partir de relatórios existentes.

Uso:
    python3 coverage_report.py RELATORIO.xml [--module-name NOME] [--only arquivo1,arquivo2] [--out ARQUIVO]

Formatos: Cobertura (coverage.py `coverage xml`, pytest-cov `--cov-report=xml`)
e JaCoCo XML. Sem relatório, as métricas são "não medidas". Não executa testes:
gere o relatório com o comando do projeto (veja references/python.md e java.md).
"""
from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tf_common import emit, is_js_test_file, is_python_test_file, now_iso  # noqa: E402


def _pct(covered: int, total: int):
    return round(100.0 * covered / total, 1) if total else None


def _ranges(nums: list[int]) -> str:
    nums = sorted(set(nums))
    out, start, prev = [], None, None
    for n in nums:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append(f"{start}-{prev}" if start != prev else str(start))
            start = prev = n
    if start is not None:
        out.append(f"{start}-{prev}" if start != prev else str(start))
    return ",".join(out)


def parse_cobertura(root) -> list[dict]:
    files = []
    for cls in root.iter("class"):
        fname = cls.get("filename")
        lines_total = lines_cov = br_total = br_cov = 0
        missing, partial = [], []
        for line in cls.iter("line"):
            n = int(line.get("number"))
            lines_total += 1
            if int(line.get("hits", "0")) > 0:
                lines_cov += 1
            else:
                missing.append(n)
            if line.get("branch") == "true":
                m = re.search(r"\((\d+)/(\d+)\)", line.get("condition-coverage", ""))
                if m:
                    c, t = int(m.group(1)), int(m.group(2))
                    br_cov += c
                    br_total += t
                    if c < t:
                        partial.append(n)
        files.append({"file": fname, "lines": [lines_cov, lines_total], "branches": [br_cov, br_total],
                      "missing_lines": missing, "partial_branches": partial})
    return files


def parse_jacoco(root) -> list[dict]:
    files = []
    for pkg in root.iter("package"):
        for sf in pkg.iter("sourcefile"):
            fname = f"{pkg.get('name')}/{sf.get('name')}"
            missing, partial = [], []
            for line in sf.iter("line"):
                n = int(line.get("nr"))
                if int(line.get("ci", 0)) == 0 and int(line.get("mi", 0)) > 0:
                    missing.append(n)
                if int(line.get("mb", 0)) > 0:
                    partial.append(n)
            counters = {c.get("type"): (int(c.get("covered")), int(c.get("missed"))) for c in sf.findall("counter")}
            lc, lm = counters.get("LINE", (0, 0))
            bc, bm = counters.get("BRANCH", (0, 0))
            files.append({"file": fname, "lines": [lc, lc + lm], "branches": [bc, bc + bm],
                          "missing_lines": missing, "partial_branches": partial})
    return files


def _is_test(name: str) -> bool:
    p = Path(name)
    return is_python_test_file(p) or is_js_test_file(p) or p.name == "conftest.py"


def summarize(path: Path | None, module: str | None, only: list[str] | None = None, exclude_tests: bool = True) -> dict:
    if path is None or not path.is_file():
        return {"module": module, "status": "não medida", "reason": f"relatório não encontrado: {path}",
                "line_rate": None, "branch_rate": None}
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        return {"module": module, "status": "não medida", "reason": f"XML inválido: {exc}", "line_rate": None, "branch_rate": None}
    fmt = "jacoco" if root.tag == "report" else "cobertura"
    files = parse_jacoco(root) if fmt == "jacoco" else parse_cobertura(root)
    if exclude_tests:
        files = [f for f in files if not _is_test(f["file"])]
    if only:
        files = [f for f in files if any(f["file"].endswith(o) or o.endswith(f["file"]) for o in only)]
    lc = sum(f["lines"][0] for f in files)
    lt = sum(f["lines"][1] for f in files)
    bc = sum(f["branches"][0] for f in files)
    bt = sum(f["branches"][1] for f in files)
    gaps = [{"file": f["file"], "line_rate": _pct(*f["lines"]), "branch_rate": _pct(*f["branches"]),
             "missing_lines": _ranges(f["missing_lines"]), "partial_branches": _ranges(f["partial_branches"])}
            for f in files if f["missing_lines"] or f["partial_branches"]]
    gaps.sort(key=lambda g: (g["branch_rate"] if g["branch_rate"] is not None else 101, g["line_rate"] or 0))
    return {
        "generated_at": now_iso(), "module": module, "status": "medida", "format": fmt, "report": str(path),
        "line_rate": _pct(lc, lt), "branch_rate": _pct(bc, bt) if bt else "não medida",
        "lines": [lc, lt], "branches": [bc, bt], "files": len(files), "gaps": gaps,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("report", nargs="?")
    ap.add_argument("--module-name")
    ap.add_argument("--only", help="restringe a arquivos (ex.: os alterados no diff)")
    ap.add_argument("--out")
    args = ap.parse_args()
    only = [x.strip() for x in args.only.split(",")] if args.only else None
    emit(summarize(Path(args.report) if args.report else None, args.module_name, only), args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
