#!/usr/bin/env python3
"""Hooks do Claude Code: testes escritos junto com o código.

    hook.py start   (UserPromptSubmit) — registra o estado dos arquivos de código alterados
    hook.py stop    (Stop)             — se a tarefa alterou regras sem teste, pede ao Claude
                                         para escrevê-los antes de encerrar (/testforge novo)

Lê o JSON do evento em stdin. Regras de segurança:
  - só considera arquivos que mudaram DURANTE a tarefa (não o trabalho anterior do desenvolvedor);
  - bloqueia no máximo uma vez por tarefa (stop_hook_active);
  - modo Audit, TESTFORGE_HOOK=off, ausência de git ou qualquer erro interno → não interfere;
  - estado guardado em .git/testforge-hook/ (nunca versionado). Só lê o projeto.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

MAX_LISTED = 8


def _root(event: dict) -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".").resolve()


def _state_dir(root: Path) -> Path | None:
    from tf_common import git
    gd = git(root, "rev-parse", "--absolute-git-dir")
    return Path(gd) / "testforge-hook" if gd else None


def dirty_code_files(root: Path) -> dict[str, str]:
    """{caminho relativo à raiz: hash} dos arquivos de código com alteração local."""
    from changes import CODE_SUFFIXES
    from tf_common import git
    top = git(root, "rev-parse", "--show-toplevel")
    if top is None:
        return {}
    out = {}
    for line in (git(root, "status", "--porcelain=v1", "-uall") or "").splitlines():
        p = line[3:]
        if " -> " in p:
            p = p.split(" -> ", 1)[1]
        p = p.strip('"')
        f = Path(top) / p
        if f.suffix not in CODE_SUFFIXES:
            continue
        try:
            rel = f.relative_to(root).as_posix()
        except ValueError:
            continue
        try:
            out[rel] = hashlib.sha1(f.read_bytes()).hexdigest()
        except OSError:
            out[rel] = "removido"
    return out


def start(event: dict) -> int:
    root = _root(event)
    sd = _state_dir(root)
    if sd is None:
        return 0
    sd.mkdir(parents=True, exist_ok=True)
    session = event.get("session_id") or "default"
    (sd / f"{session}.json").write_text(json.dumps({"at": time.time(), "files": dirty_code_files(root)}), encoding="utf-8")
    for old in sd.glob("*.json"):  # limpa sessões antigas
        if time.time() - old.stat().st_mtime > 7 * 86400:
            old.unlink(missing_ok=True)
    return 0


def _disabled(root: Path) -> bool:
    if os.environ.get("TESTFORGE_HOOK", "").lower() in ("off", "0", "false", "no"):
        return True
    from config_check import check as check_config
    eff = check_config(root).get("effective") or {}
    return eff.get("mode") == "audit"


def stop(event: dict) -> int:
    if event.get("stop_hook_active"):
        return 0  # já pedimos nesta tarefa: não repetir
    root = _root(event)
    sd = _state_dir(root)
    if sd is None or _disabled(root):
        return 0
    state_file = sd / f"{event.get('session_id') or 'default'}.json"
    if not state_file.exists():
        return 0  # sem registro do início da tarefa: não dá para separar o que esta tarefa mudou
    before = json.loads(state_file.read_text(encoding="utf-8")).get("files", {})
    now = dirty_code_files(root)
    changed = sorted(p for p, h in now.items() if before.get(p) != h and h != "removido")
    if not changed:
        return 0
    from changes import analyze, is_production
    if not any(is_production(Path(p)) for p in changed):
        return 0
    r = analyze(root, None, changed)
    items = r["items"]
    if not items:
        return 0
    scripts = Path(__file__).resolve().parent
    try:
        scripts_ref = scripts.relative_to(root).as_posix()
    except ValueError:
        scripts_ref = str(scripts)
    lines = [f"- {i['title']} — {i['file']}:{i['line']}" for i in items[:MAX_LISTED]]
    if len(items) > MAX_LISTED:
        lines.append(f"- … e mais {len(items) - MAX_LISTED}")
    reason = (
        "TestForge: esta tarefa alterou regras de negócio que ainda não têm teste:\n" + "\n".join(lines) + "\n\n"
        "Antes de encerrar, escreva e verifique os testes seguindo a skill testforge, ação `novo` (§1.3). Na raiz do projeto: "
        f"`python3 {scripts_ref}/changes.py --run --files {' '.join(changed)}`, depois `python3 {scripts_ref}/fix_plan.py next` "
        f"e `python3 {scripts_ref}/fix_plan.py verify <ID>` para cada item. Não altere código de produção. Se um item não fizer sentido (ex.: refatoração sem mudança de "
        "comportamento), marque-o com `fix_plan.py mark <ID> descartado --note \"motivo\"` e diga o motivo ao usuário em uma linha."
    )
    print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
    return 0


def main() -> int:
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        event = json.loads(raw) if raw.strip() else {}
        if action == "start":
            return start(event)
        if action == "stop":
            return stop(event)
        print("uso: hook.py start|stop  (JSON do evento em stdin)", file=sys.stderr)
        return 0
    except Exception:  # um defeito do hook nunca pode travar o trabalho do usuário
        try:
            sd = _state_dir(_root({}))
            if sd:
                sd.mkdir(parents=True, exist_ok=True)
                with open(sd / "erro.log", "a", encoding="utf-8") as fh:
                    fh.write(f"{time.ctime()} {action}\n{traceback.format_exc()}\n")
        except Exception:
            pass
        return 0


if __name__ == "__main__":
    sys.exit(main())
