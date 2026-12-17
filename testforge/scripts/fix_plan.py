#!/usr/bin/env python3
"""Conduz o `/testforge fix`: próximo item, verificação automática e status.

Uso (a partir da raiz do projeto):
    python3 fix_plan.py list   [--module M] [--plan fix-plan.json]
    python3 fix_plan.py next   [--module M]          # próximo item pendente, com contexto
    python3 fix_plan.py verify FIX-003 [--timeout 1800]
    python3 fix_plan.py mark   FIX-003 pulado|bloqueado|descartado --note "motivo"

Sem --plan, usa o fix-plan.json do check-up mais recente em reports/testforge.

`verify` decide sozinho se a correção vale:
  1. a suíte do módulo roda sem falhas novas em relação à linha de base do check-up;
  2. fronteira: a mutação do operador, aplicada numa cópia, agora é MORTA;
  3. qualidade: quality.py não aponta mais os sinais do item naquele teste.
Aprovado → status "corrigido"; caso contrário "falhou_verificacao" com o motivo.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quality as qa  # noqa: E402
from config_check import check as check_config  # noqa: E402
from probe_mutations import probe  # noqa: E402
from run import run_once  # noqa: E402
from tf_common import emit, now_iso  # noqa: E402

FINAL = {"corrigido", "pulado", "bloqueado", "descartado"}


def find_plan(root: Path, explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).resolve()
    eff = check_config(root).get("effective") or {}
    reports = root / ((eff.get("reports") or {}).get("directory") or "reports/testforge")
    plans = sorted([*reports.glob("checkup-*/fix-plan.json"), *reports.glob("changes-*/fix-plan.json")],
                   key=lambda p: p.stat().st_mtime)
    if not plans:
        sys.exit("Nenhum fix-plan.json encontrado: rode o check-up (/testforge) ou /testforge novo primeiro.")
    return plans[-1]


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, plan: dict) -> None:
    plan["updated_at"] = now_iso()
    path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _item(plan: dict, item_id: str) -> dict:
    for i in plan["items"]:
        if i["id"] == item_id:
            return i
    sys.exit(f"Item {item_id} não existe no plano.")


def _baseline(plan: dict, module: str) -> dict:
    path = (plan.get("baselines") or {}).get(module)
    if path and Path(path).exists():
        return load(Path(path))
    return {}


def verify(plan: dict, item: dict, timeout: int) -> dict:
    root = Path(plan["root"])
    module = item["module"]
    mdir = root / module
    cmd = (plan.get("commands") or {}).get(module)
    junit = (plan.get("junit") or {}).get(module) or []
    checks = []
    if not cmd:
        return {"ok": False, "checks": [{"check": "suíte", "ok": False, "detail": "sem comando de teste para o módulo"}]}

    # 1. suíte sem falhas novas
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    after = run_once(cmd, mdir, timeout, junit, env)
    base = _baseline(plan, module)
    before_failed = set(base.get("failed_tests") or [])
    new_failures = sorted(set(after.get("failed_tests") or []) - before_failed)
    suite_ok = after["status"] == "aprovado" or (after["status"] == "falhou" and not new_failures)
    detail = f"{after['status']} {after.get('counts')}" + (f" · falhas novas: {new_failures}" if new_failures else "") \
        + (f" · {after['blocked_reason']}" if after.get("blocked_reason") else "")
    before_n = (base.get("counts") or {}).get("coletados")
    after_n = (after.get("counts") or {}).get("coletados")
    if before_n is not None and after_n is not None:
        detail += f" · testes: {before_n} → {after_n}"
    checks.append({"check": "suíte sem falhas novas", "ok": suite_ok, "detail": detail})

    # 2/3. o achado deixou de existir
    if item["kind"] == "fronteira":
        if not item.get("mutation"):
            checks.append({"check": "mutação de fronteira morta", "ok": False, "detail": "item sem dados de mutação"})
        else:
            m = dict(item["mutation"])
            m["file"] = os.path.relpath(root / m["file"], mdir)
            target = {"id": item["id"], "file": m["file"], "line": m["line"], "expression": item.get("expression"), "mutation": m}
            res = probe(mdir, cmd, [target], mdir, timeout, None, junit, module)
            mut = (res.get("mutants") or [{}])[0]
            ok = res.get("status") == "concluido" and mut.get("status") == "morta"
            checks.append({"check": "mutação de fronteira morta", "ok": ok,
                           "detail": f"{m['original']} → {m['replacement']}: {mut.get('status') or res.get('status')}"
                           + (f" por {', '.join(mut.get('killed_by', [])[:3])}" if mut.get("killed_by") else "")
                           + (f" · {res.get('reason')}" if res.get("reason") else "")})
    elif item["kind"] == "funcao":
        checks.append(_verify_function(root, mdir, module, item))
    else:
        signals = {item["signal"]} | {a["signal"] for a in item.get("also", [])}
        q = qa.audit_quality(mdir, root, module)
        still = sorted({f["signal"] for f in q["findings"] if f["test"] == item["test"] and f["signal"] in signals})
        exists = any(f["test"] == item["test"] for f in q["findings"]) or _test_exists(root, item)
        checks.append({"check": "sinal de qualidade resolvido", "ok": not still,
                       "detail": ("ainda aponta: " + ", ".join(still)) if still else
                       ("nenhum sinal restante" + ("" if exists else " (o teste foi renomeado ou removido: confirme que o cenário continua representado)"))})
    return {"ok": all(c["ok"] for c in checks), "checks": checks, "verified_at": now_iso()}


def _verify_function(root: Path, mdir: Path, module: str, item: dict) -> dict:
    """Há testes que chamam a função, e eles não têm sinais de qualidade corrigíveis."""
    from changes import FIXABLE
    from testscan import collect
    name = item["name"]
    pat = re.compile(rf"(?<![\w$]){re.escape(name)}(?![\w$])")
    cases = [c for c in collect(mdir, root)["cases"] if pat.search(c.source or "")]
    if not cases:
        return {"check": f"testes exercitam `{name}`", "ok": False, "detail": f"nenhum teste chama `{name}`"}
    ids = {c.id for c in cases}
    q = qa.audit_quality(mdir, root, module)
    bad = sorted({f"{f['test'].split('::')[-1]}: {f['signal']}" for f in q["findings"] if f["test"] in ids and f["signal"] in FIXABLE})
    names = ", ".join(c.id.split("::")[-1] for c in cases[:4]) + (f" e mais {len(cases) - 4}" if len(cases) > 4 else "")
    return {"check": f"testes exercitam `{name}`", "ok": not bad,
            "detail": f"{len(cases)} teste(s): {names}" + (f" · sinais de qualidade: {'; '.join(bad)}" if bad else "")}


def _test_exists(root: Path, item: dict) -> bool:
    f = root / item["file"]
    name = item["test"].split("::")[-1].split(" > ")[-1]  # JS: "describe > teste"
    return f.exists() and name in f.read_text(encoding="utf-8", errors="replace")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["list", "next", "verify", "mark"])
    ap.add_argument("item", nargs="?")
    ap.add_argument("status", nargs="?")
    ap.add_argument("--module")
    ap.add_argument("--plan")
    ap.add_argument("--root", default=".")
    ap.add_argument("--note")
    ap.add_argument("--timeout", type=int, default=1800)
    args = ap.parse_args()

    path = find_plan(Path(args.root).resolve(), args.plan)
    plan = load(path)
    items = [i for i in plan["items"] if not args.module or i["module"] == args.module]

    if args.action == "list":
        for i in items:
            print(f"{i['id']}  [{i.get('status', 'pendente'):<18}] p{i['priority']}  {i['module']}  {i['title']}  ({i['file']}:{i['line']})")
        pend = sum(1 for i in items if i.get("status", "pendente") not in FINAL)
        print(f"\n{pend} pendente(s) de {len(items)} · plano: {path}")
        return 0
    if args.action == "next":
        nxt = next((i for i in items if i.get("status", "pendente") not in FINAL), None)
        if not nxt:
            print(json.dumps({"done": True, "plan": str(path)}, ensure_ascii=False))
            return 0
        out = dict(nxt)
        out["plan"] = str(path)
        out["command"] = (plan.get("commands") or {}).get(nxt["module"])
        out["remaining"] = sum(1 for i in items if i.get("status", "pendente") not in FINAL)
        emit(out)
        return 0
    if not args.item:
        sys.exit("Informe o ID do item (ex.: FIX-001).")
    item = _item(plan, args.item)
    if args.action == "mark":
        if args.status not in ("pulado", "bloqueado", "descartado"):
            sys.exit("Status deve ser pulado, bloqueado ou descartado (corrigido só via verify).")
        if not args.note:
            sys.exit("Informe o motivo com --note.")
        item["status"] = args.status
        item.setdefault("history", []).append({"at": now_iso(), "status": args.status, "note": args.note})
        save(path, plan)
        print(f"{item['id']}: {args.status}")
        return 0
    result = verify(plan, item, args.timeout)
    item["status"] = "corrigido" if result["ok"] else "falhou_verificacao"
    item["verification"] = result
    item.setdefault("history", []).append({"at": result["verified_at"], "status": item["status"]})
    save(path, plan)
    print(f"{item['id']}: {item['status']}")
    for c in result["checks"]:
        print(f"  {'✓' if c['ok'] else '✗'} {c['check']}: {c['detail']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
