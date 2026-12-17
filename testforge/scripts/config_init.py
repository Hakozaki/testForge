#!/usr/bin/env python3
"""Gera testforge.yml a partir da descoberta e protege o diretório de relatórios.

Uso:
    python3 config_init.py [RAIZ]            # mostra a proposta (não grava nada)
    python3 config_init.py [RAIZ] --write    # grava testforge.yml e adiciona reports/ ao .gitignore

Nunca sobrescreve um testforge.yml existente. A configuração gerada é validada
com config_check antes de ser gravada; se for inválida, nada é gravado.
Credenciais nunca entram no arquivo: a URL de E2E é referenciada pelo nome da
variável de ambiente encontrada na configuração do Playwright/Cypress.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config_check import FRAMEWORKS, check  # noqa: E402
from discover import discover  # noqa: E402
from tf_common import find_config, git  # noqa: E402

REPORTS_DIR = "reports/testforge"


def _q(value: str) -> str:
    return json.dumps(value, ensure_ascii=False) if any(c in value for c in ":#{}[],&*!|>'\"%@`") else value


def render(inv: dict, mode: str = "assist") -> str:
    lines = [
        "# testforge.yml — gerado por config_init.py a partir da descoberta. Revise antes de usar.",
        "# Nunca inclua credenciais: use apenas NOMES de variáveis de ambiente.",
        "version: 1",
        "",
        "# audit: somente leitura · assist: cria/melhora testes, exclusões só propostas · autonomous: ver policy",
        f"mode: {mode}",
        "",
        "modules:",
    ]
    for m in inv["modules"]:
        lang = m["language"]
        fw = m["framework"]["value"]
        if fw not in FRAMEWORKS.get(lang, {"auto"}):
            fw = "auto"
        lines += [f"  - path: {_q(m['path'])}", f"    language: {lang}", f"    framework: {fw}"]
        if m["commands"]:
            lines.append(f"    test_command: {_q(m['commands'][0]['cmd'])}")
        if m["framework"]["confidence"] != "alta":
            lines.append(f"    # confiança {m['framework']['confidence']} na detecção do framework: confirme")
    e2e = (inv.get("e2e") or [None])[0]
    lines.append("")
    if e2e:
        lines += [
            "e2e:",
            f"  runner: {e2e['runner']}  # {e2e['config']}",
            f"  base_url_env: {e2e.get('base_url_env') or 'TEST_BASE_URL'}" + ("" if e2e.get("base_url_env") else "  # ajuste: variável não encontrada"),
            "  browsers: [chromium]",
            "",
        ]
    lines += [
        "policy:",
        "  allow_duplicate_removal: false",
        "  allow_production_edits: false",
        "  require_isolated_environment: true",
        "",
        "reports:",
        f"  directory: {REPORTS_DIR}",
        "  formats: [markdown, json]",
        "",
    ]
    return "\n".join(lines)


def _ignored(root: Path, path: str) -> bool | None:
    if git(root, "rev-parse", "--show-toplevel") is None:
        return None
    return git(root, "check-ignore", "-q", path) is not None


def ensure_gitignore(root: Path, directory: str = "reports/") -> str:
    """Adiciona o diretório de relatórios ao .gitignore, se ainda não estiver ignorado."""
    probe = directory.rstrip("/") + "/.probe"
    ignored = _ignored(root, probe)
    gi = root / ".gitignore"
    text = gi.read_text(encoding="utf-8") if gi.exists() else ""
    entries = {line.strip().rstrip("/") for line in text.splitlines()}
    if ignored or directory.rstrip("/") in entries or "/" + directory.rstrip("/") in entries:
        return "já ignorado"
    gi.write_text(text + ("" if not text or text.endswith("\n") else "\n") + f"\n# TestForge\n{directory}\n", encoding="utf-8")
    return "adicionado"


def init(root: Path, write: bool = False, mode: str = "assist") -> dict:
    root = root.resolve()
    existing = find_config(root)
    inv = discover(root)
    text = render(inv, mode)
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / "testforge.yml"
        candidate.write_text(text, encoding="utf-8")
        validation = check(root, candidate)
    result = {"proposal": text, "validation": {k: validation[k] for k in ("status", "errors", "warnings")},
              "existing": str(existing) if existing else None, "written": [], "gitignore": None}
    if not write:
        return result
    if existing:
        result["skipped"] = f"{existing.name} já existe: não foi sobrescrito"
    elif validation["status"] != "valida":
        result["skipped"] = "proposta inválida: nada foi gravado"
        return result
    else:
        (root / "testforge.yml").write_text(text, encoding="utf-8")
        result["written"].append("testforge.yml")
    status = ensure_gitignore(root, "reports/")
    result["gitignore"] = status
    if status == "adicionado":
        result["written"].append(".gitignore")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--mode", default="assist", choices=["audit", "assist", "autonomous"])
    args = ap.parse_args()
    r = init(Path(args.root), args.write, args.mode)
    if not args.write:
        sys.stdout.write(r["proposal"])
        sys.stderr.write(f"validação: {r['validation']['status']} {r['validation']['errors'] or ''}\n")
        if r["existing"]:
            sys.stderr.write(f"já existe {r['existing']}: --write não o sobrescreve\n")
    else:
        print(json.dumps({k: v for k, v in r.items() if k != "proposal"}, ensure_ascii=False, indent=2))
    return 0 if r["validation"]["status"] == "valida" else 1


if __name__ == "__main__":
    sys.exit(main())
