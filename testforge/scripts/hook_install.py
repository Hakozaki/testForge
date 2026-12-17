#!/usr/bin/env python3
"""Liga ou desliga os hooks do TestForge no Claude Code do projeto.

Uso (a partir da raiz do projeto):
    python3 hook_install.py [ROOT]              # liga em .claude/settings.local.json (só para você)
    python3 hook_install.py [ROOT] --shared     # liga em .claude/settings.json (para a equipe, via commit)
    python3 hook_install.py [ROOT] --remove     # desliga (nos dois arquivos)
    python3 hook_install.py [ROOT] --status

Preserva todas as outras configurações e hooks; é idempotente. Os hooks entram em
vigor automaticamente (o Claude Code recarrega as configurações).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MARK = "# testforge-hook"
EVENTS = {"UserPromptSubmit": "start", "Stop": "stop"}


def _command(root: Path, action: str) -> str:
    script = Path(__file__).resolve().parent / "hook.py"
    try:
        rel = script.relative_to(root).as_posix()
        path = f'"$CLAUDE_PROJECT_DIR/{rel}"'
    except ValueError:
        path = f'"{script}"'
    return f"python3 {path} {action} {MARK}"


def _ours(entry: dict) -> bool:
    return any(MARK in (h.get("command") or "") for h in entry.get("hooks", []))


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if text.strip() else {}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def remove(path: Path) -> bool:
    data = _load(path)
    hooks = data.get("hooks") or {}
    changed = False
    for ev in list(hooks):
        kept = [e for e in hooks[ev] if not _ours(e)]
        if len(kept) != len(hooks[ev]):
            changed = True
            if kept:
                hooks[ev] = kept
            else:
                del hooks[ev]
    if changed:
        if not hooks:
            data.pop("hooks", None)
        _save(path, data)
    return changed


def install(root: Path, path: Path) -> bool:
    data = _load(path)
    hooks = data.setdefault("hooks", {})
    changed = False
    for ev, action in EVENTS.items():
        entries = hooks.setdefault(ev, [])
        cmd = _command(root, action)
        mine = [e for e in entries if _ours(e)]
        if mine and all(h.get("command") == cmd for e in mine for h in e["hooks"]):
            continue
        entries[:] = [e for e in entries if not _ours(e)]
        entries.append({"hooks": [{"type": "command", "command": cmd, "timeout": 60}]})
        changed = True
    if changed:
        _save(path, data)
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--shared", action="store_true")
    ap.add_argument("--remove", action="store_true")
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    local, shared = root / ".claude" / "settings.local.json", root / ".claude" / "settings.json"
    try:
        if args.status:
            on = [str(p.relative_to(root)) for p in (local, shared) if any(_ours(e) for evs in (_load(p).get("hooks") or {}).values() for e in evs)]
            print("ligado em: " + ", ".join(on) if on else "desligado")
            return 0
        if args.remove:
            done = [str(p.relative_to(root)) for p in (local, shared) if remove(p)]
            print("hooks do TestForge removidos de: " + ", ".join(done) if done else "nenhum hook do TestForge encontrado")
            return 0
        target = shared if args.shared else local
        changed = install(root, target)
        print(f"{'hooks do TestForge ligados' if changed else 'já estavam ligados'} em {target.relative_to(root)} "
              "(o Claude Code os recarrega sozinho; se não reagir, abra uma nova sessão)")
        return 0
    except json.JSONDecodeError as exc:
        print(f"Recusado: JSON inválido no arquivo de configuração ({exc}). Nada foi alterado.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
