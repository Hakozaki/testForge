#!/usr/bin/env python3
"""Sonda de mutações de fronteira em uma CÓPIA temporária do projeto.

Uso:
    python3 probe_mutations.py --module MODULO --cmd "python -m pytest -q"
        [--boundaries boundaries.json] [--all] [--copy-root RAIZ] [--timeout 600] [--out ARQUIVO]

Lê as mutações registradas por boundaries.py (>= ↔ >, <= ↔ <), aplica uma
por vez na cópia, executa o comando e classifica:
  morta       a suíte falhou: a fronteira está protegida
  sobreviveu  a suíte continuou verde: lacuna confirmada (ou mutação equivalente)
  bloqueada   a execução não pôde ser concluída
Antes das mutações, a suíte precisa passar na cópia sem alterações; caso
contrário todo o resultado é bloqueado. O diretório original nunca é alterado.
Dependências já instaladas (.venv, venv, node_modules) são reaproveitadas por
atalho na cópia. Use --only ARQUIVO:LINHA para validar a correção de uma
fronteira específica e --budget para limitar o tempo total.
Para análise completa, use a ferramenta do ecossistema (PIT, mutmut, StrykerJS).
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boundaries import analyze  # noqa: E402
from run import run_once  # noqa: E402
from tf_common import IGNORED_DIRS, emit, load_json, now_iso, rel  # noqa: E402


def apply(path: Path, mutation: dict) -> str:
    original = path.read_text(encoding="utf-8")
    lines = original.splitlines(keepends=True)
    idx, col = mutation["line"] - 1, mutation["col"]
    line = lines[idx]
    orig, repl = mutation["original"], mutation["replacement"]
    if line[col:col + len(orig)] != orig:
        raise ValueError(f"operador '{orig}' não encontrado em {mutation['file']}:{mutation['line']}:{col}")
    lines[idx] = line[:col] + repl + line[col + len(orig):]
    path.write_text("".join(lines), encoding="utf-8")
    return original


DEPENDENCY_DIRS = (".venv", "venv", "node_modules")
NODE_CACHE_DIRS = {".vite", ".vitest", ".cache", ".tmp"}


def prepare_copy(copy_root: Path) -> tuple[Path, Path]:
    """Copia o projeto para um diretório temporário. Dependências já instaladas
    (.venv, venv, node_modules) entram como atalho para não reinstalar nada."""
    tmp = Path(tempfile.mkdtemp(prefix="testforge-mut-"))
    work = tmp / copy_root.name
    shutil.copytree(copy_root, work, ignore=shutil.ignore_patterns(*(IGNORED_DIRS - {"build", "target", "out", "bin"}), "*.pyc"),
                    symlinks=True)
    for dirpath, dirnames, _ in os.walk(copy_root):
        here = Path(dirpath)
        for dep in DEPENDENCY_DIRS:
            if dep in dirnames:
                dst = work / here.relative_to(copy_root) / dep
                if not dst.parent.is_dir() or dst.exists():
                    continue
                if dep == "node_modules":
                    # diretório real com atalhos por pacote: caches que o executor grava
                    # (node_modules/.vite, .vitest, .cache) ficam na cópia, não no original
                    dst.mkdir()
                    for entry in (here / dep).iterdir():
                        if entry.name not in NODE_CACHE_DIRS:
                            (dst / entry.name).symlink_to(entry, target_is_directory=entry.is_dir())
                else:
                    dst.symlink_to(here / dep, target_is_directory=True)
        dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.endswith(".egg-info")]
    return tmp, work


def probe(module: Path, cmd: str, targets: list[dict], copy_root: Path | None = None, timeout: int = 600,
          budget_s: float | None = None, junit: list[str] | None = None, module_name: str | None = None) -> dict:
    """Aplica cada mutação numa cópia e executa a suíte. Nunca altera o original."""
    copy_root = copy_root or module
    targets = [t for t in targets if t.get("mutation")]
    tmp, work = prepare_copy(copy_root)
    cwd = work / rel(module, copy_root) if module != copy_root else work
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    result = {"generated_at": now_iso(), "module": module_name or module.name, "command": cmd, "mutants": []}
    started = time.time()
    try:
        base = run_once(cmd, cwd, timeout, junit or [], env)
        result["baseline"] = {k: base[k] for k in ("status", "counts", "duration_s", "blocked_reason")}
        if base["status"] != "aprovado":
            result["status"] = "bloqueado"
            result["reason"] = f"a suíte não passa sem mutações ({base['status']}): {base.get('blocked_reason') or ''}".strip()
            result["output_tail"] = base["output_tail"]
            return result
        for t in targets:
            m = t["mutation"]
            entry = {"boundary": t.get("id"), "file": m["file"], "line": m["line"], "function": t.get("function"),
                     "expression": t.get("expression"), "mutation": f"{m['original']} → {m['replacement']}"}
            if budget_s is not None and time.time() - started > budget_s:
                entry.update({"status": "nao_executada", "reason": f"orçamento de {int(budget_s)}s esgotado"})
                result["mutants"].append(entry)
                continue
            target_file = work / m["file"]
            try:
                original = apply(target_file, m)
            except (ValueError, OSError, IndexError) as exc:
                entry.update({"status": "bloqueada", "reason": str(exc)})
                result["mutants"].append(entry)
                continue
            try:
                r = run_once(cmd, cwd, timeout, junit or [], env)
            finally:
                target_file.write_text(original, encoding="utf-8")
            entry["status"] = {"falhou": "morta", "aprovado": "sobreviveu"}.get(r["status"], "bloqueada")
            entry["killed_by"] = r.get("failed_tests") or sorted(n for n, s in r["tests"].items() if s in ("falhou", "erro"))
            entry["duration_s"] = r["duration_s"]
            if entry["status"] == "bloqueada":
                entry["reason"] = r.get("blocked_reason") or r["status"]
            result["mutants"].append(entry)
        result["status"] = "concluido"
        result["summary"] = {s: sum(1 for x in result["mutants"] if x["status"] == s)
                             for s in ("morta", "sobreviveu", "bloqueada", "nao_executada")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", required=True)
    ap.add_argument("--cmd", required=True)
    ap.add_argument("--boundaries", help="saída de boundaries.py; se omitido, é calculada")
    ap.add_argument("--all", action="store_true", help="sondar também fronteiras com evidência encontrada")
    ap.add_argument("--only", action="append", help="sondar só ARQUIVO:LINHA (repetível); útil para validar uma correção")
    ap.add_argument("--copy-root", help="diretório a copiar (padrão: o módulo); use a raiz se o build depende dela")
    ap.add_argument("--module-name", help="nome do módulo no relatório (padrão: o de --boundaries ou o diretório)")
    ap.add_argument("--junit", action="append", default=[], help="glob de relatórios JUnit XML (Maven/Gradle)")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--budget", type=int, help="tempo total máximo em segundos; o restante fica como não executado")
    ap.add_argument("--out")
    args = ap.parse_args()

    module = Path(args.module).resolve()
    copy_root = Path(args.copy_root).resolve() if args.copy_root else module
    data = load_json(args.boundaries) if args.boundaries else analyze(module, copy_root, rel(module, copy_root))
    targets = list(data.get("gaps", [])) + (list(data.get("covered", [])) if args.all or args.only else [])
    if args.only:
        wanted = {tuple(o.rsplit(":", 1)) for o in args.only}
        targets = [t for t in targets if (t["file"], str(t["line"])) in wanted]
    name = args.module_name or (data.get("module") if args.boundaries else None) or module.name
    result = probe(module, args.cmd, targets, copy_root, args.timeout, args.budget, args.junit, name)
    emit(result, args.out)
    return 2 if result["status"] == "bloqueado" else 0


if __name__ == "__main__":
    sys.exit(main())
