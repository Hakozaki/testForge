#!/usr/bin/env python3
"""Check-up completo em um comando: o que `/testforge` (sem argumentos) executa.

Uso:
    python3 checkup.py [RAIZ] [--write-config] [--module CAMINHO ...] [--no-run] [--no-mutation]
                       [--mutation-budget 900] [--max-mutants 25] [--timeout 1800] [--out-dir DIR]

Etapas:
  1. configuração (com --write-config gera testforge.yml e protege reports/ no .gitignore);
  2. descoberta dos módulos;
  3. linha de base de cada módulo com relatório JUnit e cobertura quando a
     ferramenta já está instalada (arquivos temporários, nunca no projeto);
  4. auditoria estática (qualidade, duplicidades, fronteiras);
  5. sonda de mutação nas fronteiras sem teste, em cópia temporária, para
     separar lacunas confirmadas de falsos positivos;
  6. painel (checkup.md/.json) com as ações prioritárias e plano de correção
     (fix-plan.json) consumido por `/testforge fix`;
  7. comparação com o check-up anterior (resolvidos × novos).

Não instala dependências, não altera código nem testes. Os testes do projeto
rodam com o comando do próprio projeto; a execução é bloqueada se o ambiente
tiver sinal explícito de produção. E2E não roda no check-up.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shlex
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boundaries as bnd  # noqa: E402
import duplicates as dup  # noqa: E402
import quality as qa  # noqa: E402
from config_check import check as check_config  # noqa: E402
from config_init import init as config_init  # noqa: E402
from coverage_report import summarize as cov_summary  # noqa: E402
from discover import discover  # noqa: E402
from probe_mutations import probe  # noqa: E402
from run import check_environment, run_once  # noqa: E402
from testscan import collect  # noqa: E402
from tf_common import SEVERITY_ORDER, diff_snapshots, emit, git, git_info, now_iso, read_text, snapshot  # noqa: E402

VERSION = "0.2"
STATIC_LANGS = {"python", "java", "typescript", "javascript"}
FIXABLE_HIGH = {"teste_focado", "assercao_constante", "excecao_engolida", "verificacao_inalcancavel", "mock_testa_mock"}
FIXABLE_MEDIUM = {"sem_verificacao", "excecao_sem_garantia", "espera_fixa"}
FIXABLE_LOW = {"relogio_nao_controlado", "excecao_generica", "verificacao_apenas_status"}
HUMAN_ONLY = {"ignorado_sem_justificativa", "ignorado"}


# --------------------------------------------------------------------------
# Comandos de execução
# --------------------------------------------------------------------------

def _package_deps(module_dir: Path) -> dict:
    try:
        pkg = json.loads(read_text(module_dir / "package.json") or "{}")
    except ValueError:
        return {}
    return {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}


def build_command(m: dict, module_dir: Path, base_cmd: str, tmp: Path) -> dict:
    """Comando da linha de base com JUnit e cobertura, quando possível sem instalar nada."""
    runner = m["test_runner"]["value"]
    lang = m["language"]
    plan = {"cmd": base_cmd, "plain_cmd": base_cmd, "junit": [], "coverage_xml": None, "coverage_note": None, "env": {}}
    if lang == "python" and runner in ("pytest", "pytest-django"):
        if "pytest-cov" in m["libraries"]:
            xml = tmp / "coverage.xml"
            plan["cmd"] = f"{base_cmd} --cov=. --cov-branch --cov-report=xml:{shlex.quote(str(xml))}"
            plan["coverage_xml"] = xml
            plan["env"]["COVERAGE_FILE"] = str(tmp / ".coverage")
        else:
            plan["coverage_note"] = "pytest-cov não instalado: adicione-o às dependências de desenvolvimento para medir cobertura"
    elif lang == "python":
        plan["coverage_note"] = "cobertura para manage.py test/unittest: `coverage run --branch` (não executado automaticamente)"
    elif lang == "java":
        if m["reports"].get("junit"):
            plan["junit"] = [m["reports"]["junit"]]
        if m["reports"].get("coverage"):
            plan["coverage_xml"] = module_dir / m["reports"]["coverage"]
        else:
            plan["coverage_note"] = "JaCoCo não configurado no build"
    elif lang in ("javascript", "typescript"):
        pm = m["build"]["tool"] or "npm"
        deps = _package_deps(module_dir)
        default_cmds = {f"{pm} test", f"{pm} run test", "npm test", "yarn test", "pnpm test"}
        if runner == "vitest" and base_cmd in default_cmds:
            # run.py acrescenta o relatório JUnit sozinho ao ver `vitest` no comando
            exe = {"pnpm": "pnpm exec", "yarn": "yarn", "npm": "npx --no-install"}.get(pm, "npx --no-install")
            plain = f"{exe} vitest run"
            plan["plain_cmd"] = plain
            plan["cmd"] = plain
            if any(k in deps for k in ("@vitest/coverage-v8", "@vitest/coverage-istanbul")):
                plan["cmd"] = f"{plain} --coverage --coverage.reporter=cobertura --coverage.reportsDirectory={shlex.quote(str(tmp / 'cov'))}"
                plan["coverage_xml"] = tmp / "cov" / "cobertura-coverage.xml"
            else:
                plan["coverage_note"] = "@vitest/coverage-v8 não instalado: adicione-o para medir cobertura"
        else:
            plan["coverage_note"] = "cobertura não configurada para este executor"
    return plan


def _node_bin(module_dir: Path, root: Path, tool: str) -> Path | None:
    """Procura node_modules/.bin/<tool> no módulo e nos diretórios acima, até a raiz (workspaces)."""
    d = module_dir
    while True:
        b = d / "node_modules" / ".bin" / tool
        if b.exists():
            return b
        if d == root or d.parent == d:
            return None
        d = d.parent


def run_baseline(m: dict, module_dir: Path, base_cmd: str, timeout: int, tmp: Path, root: Path | None = None) -> dict:
    plan = build_command(m, module_dir, base_cmd, tmp)
    runner = m["test_runner"]["value"]
    if m["language"] in ("javascript", "typescript") and runner in ("vitest", "jest") \
            and not _node_bin(module_dir, root or module_dir, runner):
        pm = m["build"]["tool"] or "npm"
        return {"status": "bloqueado", "command": plan["cmd"], "plan": plan, "counts": None, "tests": {}, "failed_tests": [],
                "duration_s": 0, "coverage": None,
                "blocked_reason": f"dependências não instaladas ({runner} ausente em node_modules): rode `{pm} install` em {m['path']}"}
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", **plan["env"])
    ok, reasons = check_environment(env, strict=False)
    if not ok:
        return {"status": "bloqueado", "blocked_reason": "; ".join(reasons), "command": plan["cmd"], "plan": plan,
                "counts": None, "tests": {}, "failed_tests": [], "duration_s": 0, "coverage": None}
    start = time.time()
    r = run_once(plan["cmd"], module_dir, timeout, plan["junit"], env)  # globs absolutos ou relativos ao módulo
    used = plan["cmd"]
    if r["status"] == "bloqueado" and plan["cmd"] != plan["plain_cmd"]:
        # a instrumentação de cobertura pode ser a causa: tenta sem ela
        r = run_once(plan["plain_cmd"], module_dir, timeout, plan["junit"], env)
        used = plan["plain_cmd"]
        plan["coverage_note"] = "a execução com cobertura falhou; linha de base registrada sem cobertura"
        plan["coverage_xml"] = None
    cov = None
    xml = plan["coverage_xml"]
    if xml and Path(xml).is_file() and Path(xml).stat().st_mtime >= start - 1:
        cov = cov_summary(Path(xml), m["path"])
    r.update({"command": used, "plan": {k: (str(v) if isinstance(v, Path) else v) for k, v in plan.items()}, "coverage": cov})
    return r


# --------------------------------------------------------------------------
# Plano de correção e painel
# --------------------------------------------------------------------------

def _bkey(module: str, g: dict) -> str:
    return f"bnd|{module}|{g['file']}|{g.get('function')}|{g['expression']}"


def _qkey(f: dict) -> str:
    return f"qa|{f['module']}|{f['test']}|{f['signal']}"


def build_fix_items(module: str, quality: dict, boundaries: dict, mutation: dict | None) -> tuple[list[dict], list[dict]]:
    """Retorna (itens corrigíveis por teste, achados descartados como falso positivo)."""
    items, discarded = [], []
    mut_by_loc = {(x["file"], x["line"]): x for x in (mutation or {}).get("mutants", [])}
    by_test: dict[str, dict] = {}
    for f in sorted(quality["findings"], key=lambda f: SEVERITY_ORDER.get(f["severity"], 9)):
        sig = f["signal"]
        if sig in HUMAN_ONLY:
            continue
        prio = 2 if sig in FIXABLE_HIGH else 4 if sig in FIXABLE_MEDIUM else 6 if sig in FIXABLE_LOW else None
        if prio is None:
            continue
        if f["test"] in by_test:  # um item por teste: os demais sinais entram como complemento
            item = by_test[f["test"]]
            item["also"].append({"signal": sig, "evidence": f["evidence"], "action": f["action"]})
            item["verify"] = f"quality.py deixa de apontar {', '.join([item['signal']] + [a['signal'] for a in item['also']])} neste teste; a suíte continua passando"
            continue
        item = {
            "key": _qkey(f), "module": module, "kind": "qualidade", "signal": sig, "priority": prio,
            "severity": f["severity"], "title": f"Corrigir {sig} em {f['test'].split('::')[-1]}",
            "test": f["test"], "file": f["file"], "line": f["line"], "evidence": f["evidence"], "action": f["action"],
            "also": [], "verify": f"quality.py deixa de apontar {sig} neste teste; a suíte continua passando",
        }
        by_test[f["test"]] = item
        items.append(item)
    for g in boundaries["gaps"]:
        mut = mut_by_loc.get((g["file"], g["line"]))
        mstatus = mut["status"] if mut else "nao_sondada"
        if mstatus == "morta":
            discarded.append({"key": _bkey(module, g), "file": g["file"], "line": g["line"], "expression": g["expression"],
                              "reason": f"mutação {mut['mutation']} morta por {', '.join(mut['killed_by'][:3]) or 'um teste'}"})
            continue
        confirmed = mstatus == "sobreviveu"
        values = " e ".join(map(str, g["required_values"]))
        items.append({
            "key": _bkey(module, g), "module": module, "kind": "fronteira", "priority": 3 if confirmed else 5,
            "severity": "alta" if confirmed else "média",
            "title": f"Testar a fronteira `{g['expression']}`" + (f" em {g['function']}" if g.get("function") else ""),
            "file": g["file"], "line": g["line"], "function": g.get("function"), "expression": g["expression"],
            "values": g["required_values"], "confirmation": mstatus, "mutation": g.get("mutation"),
            "evidence": g["evidence"] + (f" Mutação {mut['mutation']} sobreviveu." if confirmed else ""),
            "action": f"Adicionar casos com {values}, verificando o resultado esperado de cada lado.",
            "verify": f"probe_mutations.py --only {g['file']}:{g['line']} resulta em 'morta'",
        })
    return items, discarded


def health(mod: dict) -> str:
    b = mod.get("baseline") or {}
    if b.get("status") == "bloqueado":
        return "bloqueado"
    if b.get("status") in ("falhou", "instavel") or any(i["priority"] <= 3 for i in mod["fix_items"]):
        return "crítico"
    if mod["fix_items"] or mod["duplicates_exact"]:
        return "atenção"
    if b.get("status") in (None, "não executado"):
        return "não executado"
    return "saudável"


def next_actions(modules: list[dict], config: dict) -> list[dict]:
    acts = []
    if config["status"] == "ausente":
        acts.append({"priority": 0, "text": "Gerar a configuração do projeto", "command": "/testforge (aceitando gerar testforge.yml)"})
    for mod in modules:
        p, b = mod["path"], mod.get("baseline") or {}
        if b.get("status") == "bloqueado":
            acts.append({"priority": 1, "text": f"{p}: desbloquear a execução — {b.get('blocked_reason')}", "command": "resolver o bloqueio e repetir /testforge"})
        if b.get("status") == "falhou":
            n = len(b.get("failed_tests") or [])
            acts.append({"priority": 1, "text": f"{p}: {n or 'há'} teste(s) falhando na linha de base (falhas preexistentes)",
                         "command": f"/testforge regression {p}"})
        fixable = [i for i in mod["fix_items"]]
        if fixable:
            high = sum(1 for i in fixable if i["priority"] <= 3)
            acts.append({"priority": 2 if high else 4,
                         "text": f"{p}: {len(fixable)} correção(ões) planejada(s), {high} prioritária(s)",
                         "command": f"/testforge fix {p}"})
        if mod["duplicates_exact"]:
            acts.append({"priority": 5, "text": f"{p}: {mod['duplicates_exact']} duplicidade(s) candidata(s)", "command": f"/testforge cleanup {p}"})
        if mod.get("skipped_without_reason"):
            acts.append({"priority": 5, "text": f"{p}: {mod['skipped_without_reason']} teste(s) ignorado(s) sem justificativa (decisão humana)",
                         "command": "registrar motivo ou reativar"})
        if mod.get("coverage_note"):
            acts.append({"priority": 6, "text": f"{p}: cobertura não medida — {mod['coverage_note']}", "command": "—"})
        if mod.get("static_note"):
            acts.append({"priority": 6, "text": f"{p}: {mod['static_note']}", "command": f"/testforge plan {p}"})
    acts.sort(key=lambda a: a["priority"])
    return acts


def previous_checkup(reports_dir: Path, current: Path) -> dict | None:
    if not reports_dir.is_dir():
        return None
    dirs = sorted((d for d in reports_dir.glob("checkup-*") if d.is_dir() and d.resolve() != current.resolve()
                   and (d / "fix-plan.json").exists()), key=lambda d: d.name)
    if not dirs:
        return None
    try:
        return {"dir": str(dirs[-1]), "plan": json.loads((dirs[-1] / "fix-plan.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return None


def to_markdown(r: dict) -> str:
    L = ["# Check-up TestForge", "",
         f"- **Revisão:** `{r['revision'] or 'sem git'}`" + (f" · alterações locais: {r['local_changes']}" if r['local_changes'] is not None else ""),
         f"- **Configuração:** {r['config']['status']}" + (f" ({', '.join(r['config']['written'])} gravados)" if r['config'].get('written') else ""),
         f"- **Gerado em:** {r['generated_at']} · duração {r['duration_s']}s", ""]
    L += ["## Painel", "", "| Módulo | Situação | Linha de base | Cobertura (linhas / branches) | Correções | Fronteiras confirmadas | Falsos positivos descartados |",
          "|---|---|---|---|---|---|---|"]
    for m in r["modules"]:
        b = m.get("baseline") or {}
        c = b.get("counts") or {}
        base = b.get("status", "não executado") + (f" · {c.get('aprovados', 0)}/{c.get('coletados', 0)}" if c else "")
        cov = m.get("coverage") or {}
        covtxt = f"{cov.get('line_rate')}% / {cov.get('branch_rate')}{'%' if isinstance(cov.get('branch_rate'), (int, float)) else ''}" if cov.get("status") == "medida" else "não medida"
        conf = sum(1 for i in m["fix_items"] if i.get("confirmation") == "sobreviveu")
        L.append(f"| `{m['path']}` | **{m['health']}** | {base} | {covtxt} | {len(m['fix_items'])} | {conf} | {len(m['discarded'])} |")
    L += ["", "## Próximas ações", ""]
    for n, a in enumerate(r["actions"][:7], 1):
        L.append(f"{n}. {a['text']} → `{a['command']}`")
    if not r["actions"]:
        L.append("Nenhuma ação pendente.")
    d = r.get("delta")
    if d:
        L += ["", f"## Desde o check-up anterior ({Path(d['previous']).name})", "",
              f"- Resolvidos: {len(d['resolved'])}", f"- Novos: {len(d['new'])}", f"- Pendentes: {d['still_open']}"]
        L += [f"  - resolvido: {k}" for k in d["resolved"][:15]]
    L += ["", "## Plano de correção (`/testforge fix`)", ""]
    items = r["fix_plan"]["items"]
    if not items:
        L.append("Nada a corrigir automaticamente.")
    else:
        L += ["| ID | Prioridade | Módulo | O quê | Local | Confirmação |", "|---|---|---|---|---|---|"]
        for i in items:
            L.append(f"| {i['id']} | {i['priority']} | `{i['module']}` | {i['title']} | `{i['file']}:{i['line']}` | {i.get('confirmation', i.get('signal', ''))} |")
    for m in r["modules"]:
        if m["discarded"]:
            L += ["", f"### Descartados por mutação em `{m['path']}`", ""] + [f"- `{x['file']}:{x['line']}` `{x['expression']}` — {x['reason']}" for x in m["discarded"]]
    L += ["", "## Execuções", ""]
    for m in r["modules"]:
        b = m.get("baseline")
        if b:
            L.append(f"- `{m['path']}`: `{b.get('command')}` → {b.get('status')} ({b.get('duration_s')}s)"
                     + (f" — {b['blocked_reason']}" if b.get("blocked_reason") else ""))
            if b.get("failed_tests"):
                L += [f"  - falhando: `{t}`" for t in b["failed_tests"][:10]]
        mut = m.get("mutation")
        if mut:
            L.append(f"  - mutação: {mut.get('status')} {mut.get('summary') or mut.get('reason') or ''}")
    if r["notes"]:
        L += ["", "## Observações", ""] + [f"- {n}" for n in r["notes"]]
    L += ["", "## Integridade", "", r["integrity"]["text"], ""]
    return "\n".join(L)


# --------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--write-config", action="store_true", help="gera testforge.yml (se ausente) e protege reports/ no .gitignore")
    ap.add_argument("--module", action="append")
    ap.add_argument("--no-run", action="store_true", help="só análise estática (não executa testes)")
    ap.add_argument("--no-mutation", action="store_true")
    ap.add_argument("--mutation-budget", type=int, default=900, help="segundos totais para a sonda de mutação")
    ap.add_argument("--max-mutants", type=int, default=25)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--out-dir")
    args = ap.parse_args()

    t0 = time.time()
    root = Path(args.root).resolve()
    notes: list[str] = []
    written: list[str] = []
    cfg = check_config(root)
    if cfg["status"] == "ausente" and args.write_config:
        init = config_init(root, write=True)
        written = init["written"]
        cfg = check_config(root)
    eff = cfg.get("effective") or {}
    reports_dir = root / ((eff.get("reports") or {}).get("directory") or "reports/testforge")
    out_dir = Path(args.out_dir).resolve() if args.out_dir else reports_dir / f"checkup-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    if git(root, "rev-parse", "--show-toplevel") is not None and out_dir.is_relative_to(root) and git(root, "ls-files", "--", str(out_dir.relative_to(root))):
        print(f"Recusado: {out_dir} contém arquivos versionados.", file=sys.stderr)
        return 2
    raw = out_dir / "raw"

    if cfg["status"] == "invalida":
        result = {"status": "bloqueado", "reason": "configuração inválida", "errors": cfg["errors"]}
        emit(result, str(out_dir / "checkup.json"))
        print("Configuração inválida — corrija antes do check-up:\n" + "\n".join(f"- {e}" for e in cfg["errors"]))
        return 2

    before = snapshot(root, exclude=[reports_dir, out_dir])
    inv = discover(root)
    emit(inv, str(raw / "discover.json"))
    configured = {m["path"]: m for m in (eff.get("modules") or []) if isinstance(m, dict)}
    modules = [m for m in inv["modules"] if (not configured or m["path"] in configured) and (not args.module or m["path"] in args.module)]
    if configured:
        missing = set(configured) - {m["path"] for m in inv["modules"]}
        notes += [f"módulo configurado não encontrado: {p}" for p in sorted(missing)]
    notes += [f"conflito de descoberta: {c}" for c in inv["conflicts"]]
    if inv["e2e"]:
        notes.append("E2E não é executado no check-up (exige ambiente e servidor de teste): use /testforge e2e")

    budget_left = float(args.mutation_budget)
    out_modules = []
    all_items = []
    with tempfile.TemporaryDirectory(prefix="testforge-checkup-") as tmpdir:
        for m in modules:
            path = m["path"]
            mdir = root / path
            slug = path.replace("/", "_").replace(".", "root")
            mtmp = Path(tmpdir) / slug
            mtmp.mkdir()
            cmd = (configured.get(path) or {}).get("test_command") or (m["commands"][0]["cmd"] if m["commands"] else None)
            mod = {"path": path, "language": m["language"], "framework": m["framework"]["value"],
                   "runner": m["test_runner"]["value"], "command": cmd, "fix_items": [], "discarded": [], "duplicates_exact": 0}

            # 3. linha de base
            if args.no_run:
                mod["baseline"] = {"status": "não executado", "command": cmd}
            elif not cmd:
                mod["baseline"] = {"status": "bloqueado", "blocked_reason": "nenhum comando de teste identificado", "command": None}
            else:
                b = run_baseline(m, mdir, cmd, args.timeout, mtmp, root)
                mod["baseline"] = {k: b.get(k) for k in ("status", "command", "counts", "failed_tests", "duration_s", "blocked_reason", "exit_code", "output_tail", "plan")}
                emit({**b, "plan": b.get("plan")}, str(raw / f"run-{slug}.json"))
                mod["coverage"] = b.get("coverage")
                mod["plain_command"] = (b.get("plan") or {}).get("plain_cmd") or cmd
                if b.get("coverage"):
                    emit(b["coverage"], str(raw / f"coverage-{slug}.json"))
                mod["coverage_note"] = None if b.get("coverage") else (b.get("plan") or {}).get("coverage_note") or "relatório de cobertura não gerado"

            # 4. estático
            if m["language"] in STATIC_LANGS:
                cases = collect(mdir, root)["cases"]
                q = qa.audit_quality(mdir, root, path)
                d = dup.find_duplicates(cases, path)
                bd = bnd.analyze(mdir, root, path)
                for kind, obj in (("quality", q), ("duplicates", d), ("boundaries", bd)):
                    emit(obj, str(raw / f"{kind}-{slug}.json"))
                mod["duplicates_exact"] = d["summary"]["candidata_exata"]
                mod["skipped_without_reason"] = q["summary"].get("ignorado_sem_justificativa", 0)
                mod["static"] = {"quality": q["summary"], "duplicates": d["summary"], "boundaries": len(bd["gaps"])}

                # 5. mutação nas lacunas de fronteira (caminhos relativos ao módulo na cópia)
                mutation = None
                gaps = [g for g in bd["gaps"] if g.get("mutation")][: args.max_mutants]
                if gaps and not args.no_run and not args.no_mutation and (mod["baseline"] or {}).get("status") == "aprovado" and budget_left > 0:
                    targets = []
                    for g in gaps:
                        t = json.loads(json.dumps(g))
                        t["mutation"]["file"] = os.path.relpath(root / g["mutation"]["file"], mdir)
                        targets.append(t)
                    plan = (b.get("plan") or {})
                    started = time.time()
                    mutation = probe(mdir, plan.get("plain_cmd") or cmd, targets, mdir, args.timeout, budget_left,
                                     [j for j in plan.get("junit", []) if not os.path.isabs(j)], path)
                    budget_left -= time.time() - started
                    for x in mutation.get("mutants", []):  # volta aos caminhos relativos à raiz
                        x["file"] = os.path.relpath(mdir / x["file"], root)
                    emit(mutation, str(raw / f"mutation-{slug}.json"))
                    mod["mutation"] = {k: mutation.get(k) for k in ("status", "summary", "reason")}
                elif gaps and not args.no_mutation and not args.no_run:
                    reason = "linha de base não aprovada" if (mod["baseline"] or {}).get("status") != "aprovado" else "orçamento esgotado"
                    mod["mutation"] = {"status": "não executada", "reason": reason}
                items, discarded = build_fix_items(path, q, bd, mutation)
                mod["fix_items"], mod["discarded"] = items, discarded
                all_items += items
            else:
                mod["static_note"] = f"análise estática ainda não disponível para {m['language']}: diagnóstico por /testforge plan"
            out_modules.append(mod)

    after = snapshot(root, exclude=[reports_dir, out_dir])
    diff = diff_snapshots(before, after)
    changed = [f for f in diff["added"] + diff["modified"] + diff["removed"] if f not in written]
    integrity = {
        "changed_by_run": changed,
        "text": ("Nenhum arquivo do projeto foi alterado" + (f" além de {', '.join(written)}" if written else "") + ".")
        if not changed else f"ATENÇÃO: arquivos alterados durante a execução dos testes do projeto: {', '.join(changed[:10])}",
    }
    if changed:
        notes.append("a suíte do projeto alterou arquivos não ignorados pelo git: verifique se os testes limpam o que criam")

    all_items.sort(key=lambda i: (i["priority"], SEVERITY_ORDER.get(i["severity"], 9), i["module"], i["file"], i["line"]))
    for n, i in enumerate(all_items, 1):
        i["id"] = f"FIX-{n:03d}"
        i["status"] = "pendente"
    for mod in out_modules:
        mod["health"] = health(mod)

    prev = previous_checkup(reports_dir, out_dir)
    delta = None
    if prev:
        old = {i["key"] for i in prev["plan"].get("items", [])}
        new = {i["key"] for i in all_items}
        scope = {i["module"] for i in all_items} | {m["path"] for m in out_modules}
        old_in_scope = {k for k in old if k.split("|")[1] in scope}
        delta = {"previous": prev["dir"], "resolved": sorted(old_in_scope - new), "new": sorted(new - old), "still_open": len(new & old)}

    g = git_info(root)
    fix_plan = {"version": VERSION, "generated_at": now_iso(), "root": str(root), "checkup_dir": str(out_dir),
                "revision": g.get("revision"), "items": all_items,
                "baselines": {m["path"]: str(raw / f"run-{m['path'].replace('/', '_').replace('.', 'root')}.json") for m in out_modules if m.get("baseline", {}).get("status") not in (None, "não executado")},
                "commands": {m["path"]: m.get("plain_command") or m["command"] for m in out_modules},
                "junit": {m["path"]: [j for j in (((m.get("baseline") or {}).get("plan") or {}).get("junit") or []) if not os.path.isabs(j)]
                          for m in out_modules}}
    result = {
        "testforge_version": VERSION, "generated_at": now_iso(), "root": str(root), "duration_s": round(time.time() - t0, 1),
        "revision": g.get("revision"), "local_changes": len(g.get("local_changes", [])) if g.get("available") else None,
        "config": {"status": cfg["status"], "errors": cfg["errors"], "warnings": cfg["warnings"], "written": written},
        "modules": out_modules, "actions": next_actions(out_modules, cfg), "fix_plan": fix_plan, "delta": delta,
        "notes": notes, "integrity": integrity,
    }
    emit(fix_plan, str(out_dir / "fix-plan.json"))
    emit(result, str(out_dir / "checkup.json"))
    (out_dir / "checkup.md").write_text(to_markdown(result), encoding="utf-8")

    # resumo para o terminal / agente
    print(f"Check-up: {out_dir / 'checkup.md'}")
    for m in out_modules:
        b = m.get("baseline") or {}
        print(f"- {m['path']}: {m['health']} · linha de base {b.get('status')} · {len(m['fix_items'])} correção(ões) · "
              f"{len(m['discarded'])} falso(s) positivo(s) descartado(s)")
    for n, a in enumerate(result["actions"][:5], 1):
        print(f"{n}. {a['text']} → {a['command']}")
    if delta:
        print(f"Desde o último check-up: {len(delta['resolved'])} resolvido(s), {len(delta['new'])} novo(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
