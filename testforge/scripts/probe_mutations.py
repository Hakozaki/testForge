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
Para análise completa, use a ferramenta do ecossistema (PIT, mutmut, StrykerJS).
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module", required=True)
    ap.add_argument("--cmd", required=True)
    ap.add_argument("--boundaries", help="saída de boundaries.py; se omitido, é calculada")
    ap.add_argument("--all", action="store_true", help="sondar também fronteiras com evidência encontrada")
    ap.add_argument("--copy-root", help="diretório a copiar (padrão: o módulo); use a raiz se o build depende dela")
    ap.add_argument("--module-name", help="nome do módulo no relatório (padrão: o de --boundaries ou o diretório)")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--out")
    args = ap.parse_args()

    module = Path(args.module).resolve()
    copy_root = Path(args.copy_root).resolve() if args.copy_root else module
    data = load_json(args.boundaries) if args.boundaries else analyze(module, copy_root, rel(module, copy_root))
    targets = list(data.get("gaps", [])) + (list(data.get("covered", [])) if args.all else [])
    targets = [t for t in targets if t.get("mutation")]

    tmp = Path(tempfile.mkdtemp(prefix="testforge-mut-"))
    work = tmp / copy_root.name
    shutil.copytree(copy_root, work, ignore=shutil.ignore_patterns(*(IGNORED_DIRS - {"build", "target", "out", "bin"}), "*.pyc"),
                    symlinks=True)
    cwd = work / rel(module, copy_root) if module != copy_root else work
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    name = args.module_name or (data.get("module") if args.boundaries else None) or module.name
    result = {"generated_at": now_iso(), "module": name, "command": args.cmd, "mutants": []}
    try:
        base = run_once(args.cmd, cwd, args.timeout, [], env)
        result["baseline"] = {k: base[k] for k in ("status", "counts", "duration_s", "blocked_reason")}
        if base["status"] != "aprovado":
            result["status"] = "bloqueado"
            result["reason"] = f"a suíte não passa sem mutações ({base['status']}): {base.get('blocked_reason') or ''}".strip()
            result["output_tail"] = base["output_tail"]
            emit(result, args.out)
            return 2
        for t in targets:
            m = t["mutation"]
            target_file = work / m["file"]
            entry = {"boundary": t.get("id"), "file": m["file"], "line": m["line"], "expression": t.get("expression"),
                     "mutation": f"{m['original']} → {m['replacement']}"}
            try:
                original = apply(target_file, m)
            except (ValueError, OSError, IndexError) as exc:
                entry.update({"status": "bloqueada", "reason": str(exc)})
                result["mutants"].append(entry)
                continue
            try:
                r = run_once(args.cmd, cwd, args.timeout, [], env)
            finally:
                target_file.write_text(original, encoding="utf-8")
            entry["status"] = {"falhou": "morta", "aprovado": "sobreviveu"}.get(r["status"], "bloqueada")
            entry["killed_by"] = sorted(n for n, s in r["tests"].items() if s in ("falhou", "erro"))
            entry["duration_s"] = r["duration_s"]
            if entry["status"] == "bloqueada":
                entry["reason"] = r.get("blocked_reason") or r["status"]
            result["mutants"].append(entry)
        result["status"] = "concluido"
        result["summary"] = {s: sum(1 for x in result["mutants"] if x["status"] == s) for s in ("morta", "sobreviveu", "bloqueada")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    emit(result, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
