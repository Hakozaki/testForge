#!/usr/bin/env python3
"""Auditoria somente leitura: descoberta + qualidade + duplicidades + fronteiras.

Uso:
    python3 audit.py [RAIZ] [--module CAMINHO ...] [--out-dir DIR] [--formats markdown,json]

Não executa testes nem altera arquivos do projeto. Grava apenas o relatório
em --out-dir (padrão: reports.directory da configuração ou
reports/testforge, subpasta audit-AAAAMMDD-HHMMSS). Recusa gravar dentro de um
caminho versionado. Ao final compara o hash de todos os arquivos antes e
depois e registra o resultado em "integrity": se algo mudar, sai com código 3.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boundaries as bnd  # noqa: E402
import duplicates as dup  # noqa: E402
import quality as qa  # noqa: E402
import report as rep  # noqa: E402
from config_check import check as check_config  # noqa: E402
from coverage_report import summarize as cov_summary  # noqa: E402
from discover import discover  # noqa: E402
from testscan import collect  # noqa: E402
from tf_common import diff_snapshots, emit, git, snapshot  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--module", action="append", help="restringe a módulos (caminho relativo à raiz)")
    ap.add_argument("--out-dir")
    ap.add_argument("--formats")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    cfg = check_config(root)
    eff = cfg.get("effective") or {}
    reports_cfg = eff.get("reports") or {}
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = Path(args.out_dir).resolve() if args.out_dir else (root / reports_cfg.get("directory", "reports/testforge") / f"audit-{stamp}")
    formats = (args.formats or ",".join(reports_cfg.get("formats", ["markdown", "json"]))).split(",")

    if git(root, "rev-parse", "--show-toplevel") is not None and out_dir.is_relative_to(root):
        tracked = git(root, "ls-files", "--", str(out_dir.relative_to(root)))
        if tracked:
            print(f"Recusado: {out_dir} contém arquivos versionados. Use --out-dir fora do conteúdo versionado.", file=sys.stderr)
            return 2

    before = snapshot(root, exclude=[out_dir])
    inv = discover(root)
    modules = [m for m in inv["modules"] if not args.module or m["path"] in args.module]
    raw = out_dir / "raw"
    files = {"quality": [], "duplicates": [], "boundaries": [], "coverage": []}
    pending = []
    for m in modules:
        mdir = root / m["path"]
        name = m["path"]
        slug = name.replace("/", "_").replace(".", "root")
        data = collect(mdir, root)
        q = qa.audit_quality(mdir, root, name)
        d = dup.find_duplicates(data["cases"], name)
        b = bnd.analyze(mdir, root, name)
        for kind, obj in (("quality", q), ("duplicates", d), ("boundaries", b)):
            p = raw / f"{kind}-{slug}.json"
            emit(obj, str(p))
            files[kind].append(str(p))
        cov_path = (m.get("reports") or {}).get("coverage")
        cov_file = mdir / cov_path if cov_path and not cov_path.startswith(("coverage.xml (",)) else mdir / "coverage.xml"
        c = cov_summary(cov_file if cov_file.is_file() else None, name)
        p = raw / f"coverage-{slug}.json"
        emit(c, str(p))
        files["coverage"].append(str(p))
        if m["test_files"] == 0:
            pending.append(f"{name}: nenhum arquivo de teste encontrado")
        if c["status"] != "medida":
            pending.append(f"{name}: cobertura não medida (relatório ausente); gerar com o comando do projeto")
        if b["gaps"]:
            pending.append(f"{name}: confirmar {len(b['gaps'])} fronteira(s) com cobertura de branches ou probe_mutations.py")
    emit(inv, str(raw / "discover.json"))
    if inv["conflicts"]:
        pending += [f"conflito de descoberta: {c}" for c in inv["conflicts"]]
    if cfg["status"] == "invalida":
        pending += [f"configuração inválida: {e}" for e in cfg["errors"]]

    ns = SimpleNamespace(
        discover=str(raw / "discover.json"), run=None, compare=None, quality=files["quality"],
        duplicates=files["duplicates"], boundaries=files["boundaries"], coverage=files["coverage"], mutations=None,
        changed_file=None, blocked=None, pending=pending, mode="audit",
        scope="auditoria somente leitura" + (f" de {', '.join(args.module)}" if args.module else " de todos os módulos"),
    )
    report = rep.build(ns)
    after = snapshot(root, exclude=[out_dir])
    diff = diff_snapshots(before, after)
    intact = not any(diff.values())
    report["integrity"] = {"versioned_content_intact": intact, "files_checked": len(before), **diff}
    report["config"] = {"status": cfg["status"], "errors": cfg["errors"], "warnings": cfg["warnings"]}
    written = rep.write(report, out_dir, formats)
    md = out_dir / "report.md"
    if md.exists():
        md.write_text(md.read_text(encoding="utf-8") + f"\n## Integridade\n\nConteúdo do projeto intacto: **{'sim' if intact else 'NÃO'}** "
                      f"({len(before)} arquivos verificados).\n", encoding="utf-8")
    for w in written:
        print(w)
    s = report["summary"]["by_severity"]
    print(f"módulos: {len(modules)} · achados: " + ", ".join(f"{k}={v}" for k, v in s.items() if v) + f" · integridade: {'ok' if intact else 'ALTERADO'}")
    return 0 if intact else 3


if __name__ == "__main__":
    sys.exit(main())
