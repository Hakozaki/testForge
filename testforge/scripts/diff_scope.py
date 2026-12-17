#!/usr/bin/env python3
"""Escopo de uma alteração em relação ao ancestral comum de uma branch.

Uso:
    python3 diff_scope.py BRANCH [--root RAIZ] [--out ARQUIVO]

Calcula `git merge-base HEAD BRANCH`, lista arquivos alterados desde então
(commits + área de trabalho + não rastreados), associa cada arquivo ao módulo
descoberto e sugere testes relacionados (por nome e por importação/referência).
Somente leitura: não faz fetch, checkout ou qualquer escrita no repositório.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from discover import discover  # noqa: E402
from tf_common import emit, git, is_java_test_file, is_js_test_file, is_python_test_file, now_iso, read_text, walk_files  # noqa: E402


def changed_files(root: Path, branch: str) -> tuple[str | None, list[dict]]:
    base = git(root, "merge-base", "HEAD", branch)
    if base is None:
        return None, []
    files: dict[str, str] = {}
    for line in (git(root, "diff", "--name-status", base, "--") or "").splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            files[parts[-1]] = parts[0][0]
    for p in (git(root, "ls-files", "--others", "--exclude-standard") or "").splitlines():
        files.setdefault(p, "?")
    return base, [{"path": p, "change": {"A": "adicionado", "M": "modificado", "D": "removido", "R": "renomeado", "?": "não rastreado"}.get(s, s)}
                  for p, s in sorted(files.items())]


def classify(path: Path) -> str:
    if is_python_test_file(path) or is_java_test_file(path) or is_js_test_file(path) or path.name == "conftest.py":
        return "teste"
    if path.suffix in {".py", ".java", ".kt", ".ts", ".tsx", ".js", ".jsx", ".sql"}:
        return "produção"
    if path.name in {"pom.xml", "build.gradle", "build.gradle.kts", "pyproject.toml", "package.json"} or "requirements" in path.name:
        return "build"
    return "outro"


def related_tests(root: Path, module_path: str, changed: Path) -> list[str]:
    stem = changed.stem
    module_root = root / module_path
    hits = []
    if changed.suffix == ".py":
        mod = ".".join(Path(changed.as_posix()).relative_to(module_path).with_suffix("").parts) if module_path != "." else \
            ".".join(changed.with_suffix("").parts)
        patterns = [re.compile(rf"(from|import)\s+[\w.]*\b{re.escape(stem)}\b"), re.compile(re.escape(mod))]
    else:
        patterns = [re.compile(rf"\b{re.escape(stem)}\b")]
    for f in walk_files(module_root):
        r = f.relative_to(module_root)
        if not (is_python_test_file(r) or is_java_test_file(r) or is_js_test_file(r)):
            continue
        text = read_text(f, 300_000)
        if f.stem in (f"test_{stem}", f"{stem}_test", f"{stem}Test", f"{stem}Tests", f"{stem}IT") or any(p.search(text) for p in patterns):
            hits.append(f.relative_to(root).as_posix())
    return sorted(hits)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("branch")
    ap.add_argument("--root", default=".")
    ap.add_argument("--out")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    top = git(root, "rev-parse", "--show-toplevel")
    if top is None:
        emit({"status": "bloqueado", "reason": "não é um repositório git"}, args.out)
        return 2
    base, files = changed_files(Path(top), args.branch)
    if base is None:
        emit({"status": "bloqueado", "reason": f"ancestral comum com '{args.branch}' não encontrado (branch inexistente localmente?)"}, args.out)
        return 2
    inv = discover(root)
    modules = sorted((m["path"] for m in inv["modules"]), key=len, reverse=True)
    top_path = Path(top)
    out_files = []
    for item in files:
        abs_path = top_path / item["path"]
        try:
            rel_root = abs_path.relative_to(root).as_posix()
        except ValueError:
            continue
        mod = next((m for m in modules if m == "." or rel_root == m or rel_root.startswith(m + "/")), None)
        kind = classify(Path(rel_root))
        entry = {**item, "path": rel_root, "module": mod, "kind": kind}
        if kind == "produção" and mod is not None and item["change"] != "removido":
            entry["related_tests"] = related_tests(root, mod, Path(rel_root))
        out_files.append(entry)
    prod_without_tests = [f["path"] for f in out_files if f["kind"] == "produção" and not f.get("related_tests") and f["change"] != "removido"]
    emit({
        "generated_at": now_iso(), "branch": args.branch, "merge_base": base, "head": git(root, "rev-parse", "HEAD"),
        "files": out_files,
        "modules_affected": sorted({f["module"] for f in out_files if f["module"]}),
        "production_without_related_tests": prod_without_tests,
    }, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
