#!/usr/bin/env python3
"""Suíte de regressão da própria Skill TestForge.

Uso:
    python3 evals/run_evals.py                      # verificações estáticas (sem dependências)
    python3 evals/run_evals.py --python /caminho/venv/bin/python
                                                    # + execução real, mutações e defeitos intencionais
    python3 evals/run_evals.py --node-modules /caminho/node_modules
                                                    # + execução do módulo TypeScript (Vitest já instalado)
    python3 evals/run_evals.py --json resultado.json

Compara a saída dos scripts com evals/expected/monorepo.json. A execução real
roda sempre em cópias temporárias dos projetos de referência. Ferramentas
ausentes (ex.: Maven) devem produzir "bloqueado": um bloqueio nunca conta como
aprovado, e a suíte verifica exatamente isso.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SCRIPTS = REPO / "testforge" / "scripts"
FIXTURE = HERE / "fixtures" / "monorepo"
sys.path.insert(0, str(SCRIPTS))

import boundaries as bnd  # noqa: E402
import duplicates as dup  # noqa: E402
import quality as qa  # noqa: E402
from compare import compare  # noqa: E402
from config_check import check as check_config  # noqa: E402
from discover import discover  # noqa: E402
from testscan import collect  # noqa: E402
from tf_common import parse_yaml_subset, read_text, snapshot  # noqa: E402

RESULTS: list[dict] = []
NODE_MODULES: Path | None = None  # node_modules com vitest, ligado às cópias de web/painel
JS_MODULE = "web/painel"


def record(area: str, name: str, ok: bool | None, detail: str = ""):
    status = "PASS" if ok else ("SKIP" if ok is None else "FAIL")
    RESULTS.append({"area": area, "check": name, "status": status, "detail": detail})


def ends(test_id: str, suffix: str) -> bool:
    return test_id.endswith(suffix)


# --------------------------------------------------------------------------


def check_config_and_yaml(exp: dict):
    cfg = exp["config"]
    valid = check_config(FIXTURE)
    record("config", "configuração de referência é válida", valid["status"] == "valida", "; ".join(valid["errors"]))
    parsed = parse_yaml_subset(read_text(REPO / cfg["valid"]))
    record("config", "leitor YAML embutido interpreta a configuração", parsed == cfg["parsed"],
           "" if parsed == cfg["parsed"] else json.dumps(parsed, ensure_ascii=False))
    try:
        import yaml  # type: ignore
        same = yaml.safe_load(read_text(REPO / cfg["valid"])) == parsed
        record("config", "leitor embutido equivale ao PyYAML", same)
    except ImportError:
        record("config", "leitor embutido equivale ao PyYAML", None, "PyYAML não instalado")
    invalid = check_config(FIXTURE, REPO / cfg["invalid"])
    joined = " | ".join(invalid["errors"])
    missing = [s for s in cfg["invalid_errors_contain"] if s not in joined]
    record("config", "configuração inválida é recusada com erros específicos",
           invalid["status"] == "invalida" and not missing, f"não citados: {missing}" if missing else "")
    record("config", "configuração inválida não concede permissões",
           invalid["effective"]["policy"]["allow_duplicate_removal"] is False)
    with tempfile.TemporaryDirectory() as tmp:
        absent = check_config(Path(tmp))
        record("config", "configuração ausente mantém exclusões desativadas",
               absent["status"] == "ausente" and absent["effective"]["policy"]["allow_duplicate_removal"] is False)


def _module_summary(m: dict) -> dict:
    return {"language": m["language"], "framework": m["framework"]["value"], "test_runner": m["test_runner"]["value"],
            "build": m["build"]["tool"], "test_files": m["test_files"]}


def check_discovery(exp: dict):
    inv = discover(FIXTURE)
    found = {m["path"]: _module_summary(m) for m in inv["modules"]}
    for path, want in exp["discovery"].items():
        got = found.get(path)
        diffs = {k: (v, got.get(k) if got else None) for k, v in want.items() if not got or got.get(k) != v}
        record("descoberta", f"monorepositório: {path}", not diffs, json.dumps(diffs, ensure_ascii=False) if diffs else "")
    extra = set(found) - set(exp["discovery"])
    record("descoberta", "monorepositório: nenhum módulo extra", not extra, ", ".join(sorted(extra)))
    record("descoberta", "configuração sem divergências", inv["config"] and not inv["config"]["divergences"],
           "; ".join((inv["config"] or {}).get("divergences", [])))
    record("descoberta", "comandos de CI encontrados", any(c["test_commands"] for c in inv["ci"]))
    for path, want in exp["discovery"].items():
        alone = discover(FIXTURE / path)
        mods = [_module_summary(m) for m in alone["modules"]]
        ok = len(mods) == 1 and all(mods[0].get(k) == v for k, v in want.items())
        record("descoberta", f"projeto separado: {path}", ok, "" if ok else json.dumps(mods, ensure_ascii=False))


def check_module(path: str, exp: dict):
    mdir = FIXTURE / path
    cases = collect(mdir, mdir)["cases"]
    d = dup.find_duplicates(cases, path)
    groups = d["groups"]

    def in_group(group, tests):
        ids = [t["test"] for t in group["tests"]]
        return all(any(ends(i, t) for i in ids) for t in tests)

    for want in exp["duplicates"].get("must_include", []):
        ok = any(g["classification"] == want["classification"] and in_group(g, want["tests"]) for g in groups)
        record(f"duplicidade {path}", f"{want['classification']}: {' + '.join(t.split('::')[-1] for t in want['tests'])}", ok)
    for pair in exp["duplicates"].get("never_exact", []):
        bad = [g for g in groups if g["classification"] == "candidata_exata" and in_group(g, pair)]
        record(f"duplicidade {path}", f"não é duplicidade exata: {' × '.join(t.split('::')[-1] for t in pair)}", not bad)
    for pair in exp["duplicates"].get("never_grouped", []):
        bad = [g for g in groups if in_group(g, pair)]
        record(f"duplicidade {path}", f"sobreposição entre camadas preservada: {' × '.join(t.split('::')[-1] for t in pair)}", not bad)

    q = qa.audit_quality(mdir, mdir, path)
    findings = q["findings"]
    for want in exp["quality"].get("must_include", []):
        ok = any(ends(f["test"], want["test"]) and f["signal"] == want["signal"] for f in findings)
        record(f"qualidade {path}", f"detecta {want['signal']} em {want['test'].split('::')[-1]}", ok)
    for want in exp["quality"].get("must_not_include", []):
        bad = [f["signal"] for f in findings if ends(f["test"], want["test"]) and want["signal"] in ("*", f["signal"])]
        record(f"qualidade {path}", f"sem falso positivo ({want['signal']}) em {want['test'].split('::')[-1]}", not bad, ", ".join(bad))

    b = bnd.analyze(mdir, mdir, path)
    for want in exp["boundaries"]["gaps"]:
        ok = any(g["file"] == want["file"] and g["value"] == want["value"] and g["missing_values"] == want["missing"] for g in b["gaps"])
        record(f"fronteira {path}", f"lacuna em {want['file']} ({want['value']})", ok)
    for want in exp["boundaries"]["covered"]:
        ok = any(c["file"] == want["file"] and c["value"] == want["value"] for c in b["covered"]) and \
            not any(g["file"] == want["file"] and g["value"] == want["value"] for g in b["gaps"])
        record(f"fronteira {path}", f"fronteira coberta não é reportada: {want['file']} ({want['value']})", ok)
    if "exact_gap_count" in exp["boundaries"]:
        record(f"fronteira {path}", f"exatamente {exp['boundaries']['exact_gap_count']} lacuna(s) (sem falso positivo de JSX/expressão composta)",
               len(b["gaps"]) == exp["boundaries"]["exact_gap_count"], ", ".join(f"{g['file']}:{g['line']}" for g in b["gaps"]))
    if not exp["boundaries"]["gaps"]:
        record(f"fronteira {path}", "nenhuma lacuna inesperada", not b["gaps"], ", ".join(f"{g['file']}:{g['line']}" for g in b["gaps"]))


def check_audit_readonly():
    before = snapshot(FIXTURE)
    with tempfile.TemporaryDirectory() as tmp:
        outs = []
        for n in (1, 2):
            out = Path(tmp) / f"audit{n}"
            proc = subprocess.run([sys.executable, str(SCRIPTS / "audit.py"), str(FIXTURE), "--out-dir", str(out)],
                                  capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            record("auditoria", f"execução {n} termina com sucesso", proc.returncode == 0, proc.stderr[-400:])
            report = json.loads((out / "report.json").read_text()) if (out / "report.json").exists() else {}
            outs.append(report)
            record("auditoria", f"execução {n}: integridade registrada como intacta",
                   report.get("integrity", {}).get("versioned_content_intact") is True)
            record("auditoria", f"execução {n}: relatório Markdown gerado", (out / "report.md").exists())
        strip = lambda r: [(f["id"], f["evidence"], f["action"]) for f in r.get("findings", [])]  # noqa: E731
        record("auditoria", "segunda execução sobre o mesmo estado produz os mesmos achados", strip(outs[0]) == strip(outs[1]) and strip(outs[0]))
        r = outs[0]
        required = {"id", "module", "test", "scenario", "severity", "evidence", "risk", "action", "status", "validation"}
        missing = [f["id"] for f in r.get("findings", []) if not required <= f.keys()]
        record("auditoria", "achados seguem o contrato de saída (seção 9)", not missing, ", ".join(missing[:5]))
        metrics = r.get("metrics", {})
        record("auditoria", "métricas ausentes marcadas como não medidas",
               bool(metrics) and all(m["line_coverage"] == "não medida" for m in metrics.values()))
    after = snapshot(FIXTURE)
    changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    record("auditoria", "projetos de referência intactos após a auditoria", not changed, ", ".join(sorted(changed)[:5]))


def check_run_and_compare():
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "r.json"
        proc = subprocess.run([sys.executable, str(SCRIPTS / "run.py"), "--cwd", tmp, "--cmd", "comando-que-nao-existe-tf --x",
                               "--out", str(out)], capture_output=True, text=True)
        r = json.loads(out.read_text())
        record("execução", "comando inexistente resulta em bloqueado (nunca aprovado)", r["status"] == "bloqueado" and proc.returncode != 0)
        env = {k: v for k, v in os.environ.items() if k not in ("CI", "TESTFORGE_ENV", "APP_ENV", "ENV", "ENVIRONMENT", "DJANGO_SETTINGS_MODULE",
                                                               "SPRING_PROFILES_ACTIVE", "FLASK_ENV", "NODE_ENV", "DATABASE_URL")}
        proc = subprocess.run([sys.executable, str(SCRIPTS / "run.py"), "--cwd", tmp, "--cmd", "true", "--layer", "integration",
                               "--out", str(out)], capture_output=True, text=True, env=env)
        r = json.loads(out.read_text())
        record("execução", "integração sem ambiente de teste identificado é bloqueada", r["status"] == "bloqueado")
        proc = subprocess.run([sys.executable, str(SCRIPTS / "run.py"), "--cwd", tmp, "--cmd", "true", "--layer", "integration",
                               "--out", str(out)], capture_output=True, text=True,
                              env={**env, "TESTFORGE_ENV": "test", "DATABASE_URL": "postgres://u:p@prod-db.empresa.com/app"})
        r = json.loads(out.read_text())
        record("execução", "banco fora de ambiente de teste é bloqueado", r["status"] == "bloqueado")
    before = {"label": "antes", "status": "falhou", "tests": {"a": "aprovado", "b": "falhou", "c": "aprovado"}}
    after = {"label": "depois", "status": "falhou", "tests": {"a": "falhou", "b": "falhou", "d": "aprovado"}}
    c = compare(before, after)
    record("comparação", "distingue regressão nova de falha preexistente",
           c["regressoes_novas"] == ["a"] and c["falhas_preexistentes"] == ["b"] and c["removidos"] == ["c"] and c["verdict"] == "regressao")
    c = compare(before, {"label": "depois", "status": "bloqueado", "tests": {}, "blocked_reason": "x"})
    record("comparação", "execução bloqueada torna a comparação inconclusiva", c["verdict"] == "inconclusivo")


# --------------------------------------------------------------------------
# Execução real (opcional)
# --------------------------------------------------------------------------

def _copy_fixture(tmp: Path) -> Path:
    dst = tmp / "monorepo"
    shutil.copytree(FIXTURE, dst, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "target", "*.sqlite3", "node_modules"))
    if NODE_MODULES:
        (dst / JS_MODULE / "node_modules").symlink_to(NODE_MODULES, target_is_directory=True)
    return dst


def _run(cwd: Path, cmd: str, junit: str | None = None) -> dict:
    out = cwd / ".tf-run.json"
    args = [sys.executable, str(SCRIPTS / "run.py"), "--cwd", str(cwd), "--cmd", cmd, "--out", str(out), "--timeout", "900"]
    if junit:
        args += ["--junit", junit]
    subprocess.run(args, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    data = json.loads(out.read_text())
    out.unlink()
    return data


def _tool_available(tool: str, python: str | None) -> bool:
    if tool == "python":
        return bool(python)
    if tool == "vitest":
        return NODE_MODULES is not None
    return shutil.which(tool) is not None


def check_exec(exp: dict, python: str | None):
    with tempfile.TemporaryDirectory() as tmp:
        root = _copy_fixture(Path(tmp))
        for path, mexp in exp["modules"].items():
            ex = mexp["exec"]
            cmd = ex["cmd"].format(python=python or "python3")
            available = _tool_available(ex["tool"], python)
            if ex["tool"] == "python" and not python:
                record(f"execução {path}", "linha de base", None, "use --python para executar")
                continue
            r = _run(root / path, cmd, ex.get("junit"))
            if not available:
                record(f"execução {path}", f"{ex['tool']} indisponível resulta em bloqueado", r["status"] == "bloqueado", r.get("blocked_reason") or "")
            else:
                ok = r["status"] == ex["baseline_status"] and all((r["counts"] or {}).get(k) == v for k, v in ex.get("baseline_counts", {}).items())
                record(f"execução {path}", "linha de base", ok, f"{r['status']} {r['counts']} {r.get('blocked_reason') or ''}")
            # mutações de fronteira
            proc = subprocess.run([sys.executable, str(SCRIPTS / "probe_mutations.py"), "--module", str(root / path), "--cmd", cmd, "--all",
                                   "--timeout", "900"], capture_output=True, text=True)
            try:
                m = json.loads(proc.stdout)
            except ValueError:
                record(f"mutação {path}", "sonda executa", False, proc.stderr[-300:])
                continue
            if not available:
                record(f"mutação {path}", "sonda bloqueada sem ferramenta (não conta como aprovada)", m["status"] == "bloqueado")
                continue
            for want in ex["mutants"]:
                got = next((x for x in m.get("mutants", []) if x["file"] == want["file"] and x["line"] == want["line"]), None)
                ok = got is not None and got["status"] == want["status"]
                if ok and want.get("killed_by"):
                    ok = all(any(k.endswith(w) for k in got["killed_by"]) for w in want["killed_by"])
                record(f"mutação {path}", f"{want['file']}:{want['line']} {want['status']}", ok, json.dumps(got, ensure_ascii=False) if not ok else "")
        # defeitos intencionais
        for d in exp["defects"]:
            ex = exp["modules"][d["module"]]["exec"]
            if not _tool_available(ex["tool"], python):
                record("defeitos", f"{d['id']} ({d['why']})", None, f"{ex['tool']} indisponível")
                continue
            target = root / d["module"] / d["file"]
            original = target.read_text(encoding="utf-8")
            if d["find"] not in original:
                record("defeitos", f"{d['id']}", False, "trecho do defeito não encontrado")
                continue
            target.write_text(original.replace(d["find"], d["replace"], 1), encoding="utf-8")
            try:
                r = _run(root / d["module"], ex["cmd"].format(python=python or "python3"), ex.get("junit"))
            finally:
                target.write_text(original, encoding="utf-8")
            failed = r.get("failed_tests", [])
            ok = all(any(f.endswith(w) for f in failed) for w in d["expect_fail"])
            if d.get("expect_status"):
                ok = ok and r["status"] == d["expect_status"]
            else:
                ok = ok and r["status"] == "falhou"
            record("defeitos", f"{d['id']}: {d['why']}", ok, f"{r['status']} falhas={failed}")


# --------------------------------------------------------------------------
# Check-up e fix (v0.2)
# --------------------------------------------------------------------------

def _git_copy(tmp: Path, keep_config: bool = True) -> Path:
    root = _copy_fixture(tmp)
    if not keep_config:
        (root / "testforge.yml").unlink()
    if shutil.which("git"):
        for cmd in (["init", "-q"], ["add", "-A"], ["-c", "user.email=e@e", "-c", "user.name=e", "commit", "-qm", "base"]):
            subprocess.run(["git", *cmd], cwd=root, capture_output=True)
    return root


def _checkup(root: Path, env: dict, *extra: str) -> tuple[dict, dict, Path]:
    proc = subprocess.run([sys.executable, str(SCRIPTS / "checkup.py"), str(root), *extra], capture_output=True, text=True,
                          env=env, timeout=1800)
    dirs = sorted((root / "reports" / "testforge").glob("checkup-*"))
    if proc.returncode != 0 or not dirs:
        raise RuntimeError(proc.stderr[-500:] or proc.stdout[-500:])
    d = dirs[-1]
    return json.loads((d / "checkup.json").read_text()), json.loads((d / "fix-plan.json").read_text()), d


def _item_matches(item: dict, want: dict, exec_mode: bool) -> bool:
    for k, v in want.items():
        if k == "confirmation_exec":
            if exec_mode and item.get("confirmation") != v:
                return False
        elif k == "also":
            if not set(v) <= {a["signal"] for a in item.get("also", [])}:
                return False
        elif item.get(k) != v:
            return False
    return True


def check_config_init():
    with tempfile.TemporaryDirectory() as tmp:
        root = _git_copy(Path(tmp), keep_config=False)
        before = snapshot(root)
        proc = subprocess.run([sys.executable, str(SCRIPTS / "config_init.py"), str(root), "--write"], capture_output=True, text=True)
        out = json.loads(proc.stdout or "{}")
        record("check-up", "config_init gera testforge.yml válido", out.get("validation", {}).get("status") == "valida"
               and "testforge.yml" in out.get("written", []))
        record("check-up", "config_init protege reports/ no .gitignore", "reports/" in (root / ".gitignore").read_text())
        after = snapshot(root)
        changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
        record("check-up", "config_init altera só testforge.yml e .gitignore", changed <= {"testforge.yml", ".gitignore"}, ", ".join(sorted(changed)))
        cfg = check_config(root)
        mods = sorted(m["path"] for m in cfg["effective"]["modules"])
        record("check-up", f"configuração gerada contém os {len(mods)} módulos", mods == sorted(json.loads((HERE / "expected" / "monorepo.json").read_text())["discovery"]))
        original = (root / "testforge.yml").read_text()
        proc = subprocess.run([sys.executable, str(SCRIPTS / "config_init.py"), str(root), "--write"], capture_output=True, text=True)
        record("check-up", "config_init nunca sobrescreve testforge.yml existente",
               (root / "testforge.yml").read_text() == original and "skipped" in json.loads(proc.stdout or "{}"))


def check_checkup_static(exp: dict):
    with tempfile.TemporaryDirectory() as tmp:
        root = _git_copy(Path(tmp))
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            result, plan, d = _checkup(root, env, "--no-run")
        except RuntimeError as exc:
            record("check-up", "check-up estático executa", False, str(exc))
            return
        record("check-up", "check-up estático gera painel, JSON e plano",
               all((d / f).exists() for f in ("checkup.md", "checkup.json", "fix-plan.json")))
        record("check-up", "check-up estático não altera o projeto", not result["integrity"]["changed_by_run"],
               ", ".join(result["integrity"]["changed_by_run"]))
        for want in exp["checkup"]["fix_items_include"]:
            ok = any(_item_matches(i, want, False) for i in plan["items"])
            record("check-up", f"plano inclui {want.get('signal') or 'fronteira'} em {want['module']}", ok)
        for want in exp["checkup"]["fix_items_exclude"]:
            bad = [i["id"] for i in plan["items"] if all(i.get(k) == v for k, v in want.items())]
            record("check-up", f"plano não inclui {want.get('signal') or want.get('kind')} em {want['module']}", not bad, ", ".join(bad))
        ids = [i["id"] for i in plan["items"]]
        prios = [i["priority"] for i in plan["items"]]
        record("check-up", "itens ordenados por prioridade e com IDs únicos", prios == sorted(prios) and len(ids) == len(set(ids)))
        record("check-up", "um item por teste (sinais agrupados)",
               len({i["test"] for i in plan["items"] if i["kind"] == "qualidade"}) == sum(1 for i in plan["items"] if i["kind"] == "qualidade"))


def check_checkup_exec(exp: dict, python: str | None):
    if not python:
        record("check-up", "check-up com execução, mutação e fix", None, "use --python para executar")
        return
    ck = exp["checkup"]
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PATH": f"{Path(python).parent}{os.pathsep}{os.environ.get('PATH', '')}"}
    with tempfile.TemporaryDirectory() as tmp:
        root = _git_copy(Path(tmp))
        try:
            result, plan, d = _checkup(root, env)
        except RuntimeError as exc:
            record("check-up", "check-up completo executa", False, str(exc))
            return
        mods = {m["path"]: m for m in result["modules"]}
        for path, want in ck["baseline_exec"].items():
            got = (mods.get(path, {}).get("baseline") or {}).get("status")
            if path.endswith("processos") and shutil.which("mvn"):
                want = "aprovado"
            if path == JS_MODULE and not NODE_MODULES:
                want = "bloqueado"  # sem node_modules: bloqueia em vez de instalar
            record("check-up", f"linha de base {path}: {want}", got == want, str(got))
        for want in ck["fix_items_include"]:
            w = dict(want)
            if w.get("confirmation_exec") == "nao_sondada" and shutil.which("mvn"):
                w["confirmation_exec"] = "sobreviveu"
            if w["module"] == JS_MODULE and "confirmation_exec" in w and not NODE_MODULES:
                w["confirmation_exec"] = "nao_sondada"
            ok = any(_item_matches(i, w, True) for i in plan["items"])
            record("check-up", f"execução: {want.get('signal') or 'fronteira ' + want.get('confirmation_exec', '')} em {want['module']}", ok)
        record("check-up", "execução do check-up não altera o projeto", not result["integrity"]["changed_by_run"],
               ", ".join(result["integrity"]["changed_by_run"]))

        fx = ck["fix"]
        item = next((i for i in plan["items"] if i["kind"] == "fronteira" and i["file"] == fx["boundary_file"]), None)
        if not item:
            record("fix", "item de fronteira do portal no plano", False)
            return

        def verify(item_id: str) -> tuple[int, dict]:
            proc = subprocess.run([sys.executable, str(SCRIPTS / "fix_plan.py"), "verify", item_id, "--root", str(root),
                                   "--plan", str(d / "fix-plan.json")],
                                  capture_output=True, text=True, env=env, timeout=1800)
            p = json.loads((d / "fix-plan.json").read_text())
            return proc.returncode, next(i for i in p["items"] if i["id"] == item_id)

        test_file = root / fx["test_file"]
        original = test_file.read_text()
        test_file.write_text(original + fx["bad"])
        rc, it = verify(item["id"])
        record("fix", "correção que não toca a fronteira é rejeitada", rc != 0 and it["status"] == "falhou_verificacao",
               json.dumps(it.get("verification", {}).get("checks"), ensure_ascii=False))
        test_file.write_text(original + fx["good"])
        rc, it = verify(item["id"])
        record("fix", "correção com os dois lados da fronteira é aceita", rc == 0 and it["status"] == "corrigido",
               json.dumps(it.get("verification", {}).get("checks"), ensure_ascii=False))
        br = fx["breaking"]
        bf = root / br["file"]
        good_text = bf.read_text()
        bf.write_text(good_text.replace(br["find"], br["replace"], 1))
        rc, it = verify(item["id"])
        record("fix", "correção que quebra outro teste é rejeitada", rc != 0 and it["status"] == "falhou_verificacao")
        bf.write_text(good_text)
        verify(item["id"])
        nxt = subprocess.run([sys.executable, str(SCRIPTS / "fix_plan.py"), "next", "--module", fx["module"], "--root", str(root)],
                             capture_output=True, text=True, env=env)
        record("fix", "next pula itens corrigidos", item["id"] not in nxt.stdout)
        result2, _, _ = _checkup(root, env, "--module", fx["module"])
        delta = result2.get("delta") or {}
        record("fix", "novo check-up registra a fronteira como resolvida", item["key"] in delta.get("resolved", []),
               json.dumps(delta, ensure_ascii=False)[:300])

        fj = ck.get("fix_js")
        if not fj:
            return
        if not NODE_MODULES:
            record("fix", "TypeScript: ciclo de correção com Vitest", None, "use --node-modules para executar")
            return
        item = next((i for i in plan["items"] if i["kind"] == "fronteira" and i["file"] == fj["boundary_file"]), None)
        if not item:
            record("fix", "TypeScript: item de fronteira no plano", False)
            return
        tf = root / fj["test_file"]
        original = tf.read_text()
        tf.write_text(original + fj["bad"])
        rc, it = verify(item["id"])
        record("fix", "TypeScript: correção que não toca a fronteira é rejeitada", rc != 0 and it["status"] == "falhou_verificacao",
               json.dumps(it.get("verification", {}).get("checks"), ensure_ascii=False))
        tf.write_text(original + fj["good"])
        rc, it = verify(item["id"])
        checks = it.get("verification", {}).get("checks") or []
        record("fix", "TypeScript: correção com os dois lados da fronteira é aceita", rc == 0 and it["status"] == "corrigido",
               json.dumps(checks, ensure_ascii=False))
        record("fix", "TypeScript: mutação morta pelo teste novo", any("desconto na fronteira" in c["detail"] for c in checks),
               json.dumps(checks, ensure_ascii=False))


# --------------------------------------------------------------------------
# Testes do que mudou e hook (v0.4)
# --------------------------------------------------------------------------

def _apply_edit(root: Path, e: dict):
    f = root / e["file"]
    if "append" in e:
        f.write_text((f.read_text() if f.exists() else "") + e["append"])
    else:
        old, new = e["replace"]
        f.write_text(f.read_text().replace(old, new, 1))


def _hook(root: Path, action: str, event: dict, env_extra: dict | None = None) -> str:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root), "PYTHONDONTWRITEBYTECODE": "1", **(env_extra or {})}
    proc = subprocess.run([sys.executable, str(SCRIPTS / "hook.py"), action], input=json.dumps(event), capture_output=True,
                          text=True, env=env, timeout=300)
    return proc.stdout.strip() if proc.returncode == 0 else f"ERRO rc={proc.returncode}"


def check_changes_and_hook(exp: dict, python: str | None):
    ch = exp["changes"]
    with tempfile.TemporaryDirectory() as tmp:
        root = _git_copy(Path(tmp))
        if not shutil.which("git"):
            record("novo", "alterações locais", None, "git indisponível")
            return
        _apply_edit(root, ch["prior_edit"])  # trabalho anterior do desenvolvedor
        started = _hook(root, "start", {"session_id": "ev"})
        record("hook", "start não escreve nada no contexto", started == "", started[:200])
        stop0 = _hook(root, "stop", {"session_id": "ev", "stop_hook_active": False})
        record("hook", "não cobra trabalho anterior à tarefa", stop0 == "", stop0[:200])
        for e in ch["edits"]:
            _apply_edit(root, e)

        proc = subprocess.run([sys.executable, str(SCRIPTS / "changes.py"), str(root), "--no-write"], capture_output=True, text=True,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        try:
            r = json.loads(proc.stdout)
        except ValueError:
            record("novo", "changes.py executa", False, proc.stderr[-300:])
            return
        for want in ch["must_include"]:
            ok = any(all(i.get(k) == v for k, v in want.items()) for i in r["items"])
            record("novo", f"aponta {want['kind']} {want.get('function') or want.get('file')}", ok)
        for want in ch["must_not_include"]:
            bad = [i["id"] for i in r["items"] if all(i.get(k) == v for k, v in want.items())]
            record("novo", f"ignora {want.get('function') or want.get('file')} (sem regra alterada)", not bad, ", ".join(bad))

        out = _hook(root, "stop", {"session_id": "ev", "stop_hook_active": False})
        try:
            block = json.loads(out)
        except ValueError:
            block = {}
        record("hook", "bloqueia o encerramento quando a tarefa mudou regra sem teste", block.get("decision") == "block", out[:200])
        reason = block.get("reason", "")
        record("hook", "a instrução lista as funções novas e não o trabalho anterior",
               "freteGratis" in reason and "pode_arquivar" in reason and "legado" not in reason, reason[:300])
        record("hook", "não bloqueia de novo na mesma tarefa (stop_hook_active)",
               _hook(root, "stop", {"session_id": "ev", "stop_hook_active": True}) == "")
        record("hook", "TESTFORGE_HOOK=off desliga", _hook(root, "stop", {"session_id": "ev"}, {"TESTFORGE_HOOK": "off"}) == "")
        record("hook", "sessão sem registro de início não é cobrada", _hook(root, "stop", {"session_id": "outra"}) == "")
        bad_in = subprocess.run([sys.executable, str(SCRIPTS / "hook.py"), "stop"], input="lixo", capture_output=True, text=True,
                                env={**os.environ, "CLAUDE_PROJECT_DIR": str(root)})
        record("hook", "entrada inválida não interfere", bad_in.returncode == 0 and not bad_in.stdout.strip())

        # instalador
        settings = root / ".claude" / "settings.local.json"
        settings.parent.mkdir(exist_ok=True)
        other = {"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo outro"}]}]}}
        settings.write_text(json.dumps(other))
        inst = [sys.executable, str(SCRIPTS / "hook_install.py"), str(root)]
        subprocess.run(inst, capture_output=True)
        subprocess.run(inst, capture_output=True)
        data = json.loads(settings.read_text())
        ours = [h["command"] for ev in data["hooks"].values() for e in ev for h in e["hooks"] if "testforge-hook" in h["command"]]
        record("hook", "instalação idempotente com start e stop", len(ours) == 2, json.dumps(ours))
        record("hook", "instalação preserva outros hooks e permissões",
               data["permissions"] == other["permissions"] and any(h["command"] == "echo outro" for e in data["hooks"]["Stop"] for h in e["hooks"]))
        subprocess.run(inst + ["--remove"], capture_output=True)
        record("hook", "remoção devolve a configuração original", json.loads(settings.read_text()) == other)
        (root / ".claude" / "settings.json").write_text("{quebrado")
        rc = subprocess.run(inst + ["--shared"], capture_output=True).returncode
        record("hook", "JSON inválido é recusado sem alterar o arquivo", rc == 2 and (root / ".claude" / "settings.json").read_text() == "{quebrado")
        (root / ".claude" / "settings.json").unlink()
        settings.unlink()

        if not python:
            record("novo", "ciclo novo → verify com execução", None, "use --python para executar")
            return
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PATH": f"{Path(python).parent}{os.pathsep}{os.environ.get('PATH', '')}"}
        proc = subprocess.run([sys.executable, str(SCRIPTS / "changes.py"), str(root), "--run", "--files", "servicos/documentos"],
                              capture_output=True, text=True, env=env, timeout=1800)
        plans = sorted((root / "reports" / "testforge").glob("changes-*/fix-plan.json"))
        if not plans:
            record("novo", "changes.py --run grava o plano", False, proc.stderr[-300:])
            return
        plan = json.loads(plans[-1].read_text())
        fx = ch["fix_python"]
        item = next((i for i in plan["items"] if i.get("function") == fx["item_function"] and i["kind"] == "funcao"), None)
        record("novo", "plano com linha de base registrada", bool(plan["baselines"]) and item is not None)
        if not item:
            return

        def verify() -> tuple[int, dict]:
            pr = subprocess.run([sys.executable, str(SCRIPTS / "fix_plan.py"), "verify", item["id"], "--root", str(root),
                                 "--plan", str(plans[-1])], capture_output=True, text=True, env=env, timeout=1800)
            it = next(i for i in json.loads(plans[-1].read_text())["items"] if i["id"] == item["id"])
            return pr.returncode, it

        tf = root / fx["test_file"]
        tf.write_text(fx["bad"])
        rc, it = verify()
        record("novo", "teste que só chama a função (assert True) é rejeitado", rc != 0 and it["status"] == "falhou_verificacao",
               json.dumps(it.get("verification", {}).get("checks"), ensure_ascii=False))
        tf.write_text(fx["good"])
        rc, it = verify()
        record("novo", "testes com resultado verificado são aceitos", rc == 0 and it["status"] == "corrigido",
               json.dumps(it.get("verification", {}).get("checks"), ensure_ascii=False))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--python", help="interpretador com fastapi, httpx, flask, django e pytest instalados")
    ap.add_argument("--node-modules", help="node_modules com vitest instalado (npm install em evals/fixtures/monorepo/web/painel)")
    ap.add_argument("--json", help="grava o resultado detalhado")
    args = ap.parse_args()
    global NODE_MODULES
    if args.node_modules:
        NODE_MODULES = Path(args.node_modules).resolve()
        if not (NODE_MODULES / ".bin" / "vitest").exists():
            ap.error(f"{NODE_MODULES} não contém .bin/vitest")
    exp = json.loads((HERE / "expected" / "monorepo.json").read_text(encoding="utf-8"))

    check_config_and_yaml(exp)
    check_discovery(exp)
    for path, mexp in exp["modules"].items():
        check_module(path, mexp)
    check_audit_readonly()
    check_run_and_compare()
    check_exec(exp, args.python)
    check_config_init()
    check_checkup_static(exp)
    check_checkup_exec(exp, args.python)
    check_changes_and_hook(exp, args.python)

    width = max(len(r["area"]) for r in RESULTS)
    for r in RESULTS:
        line = f"{r['status']:4}  {r['area']:<{width}}  {r['check']}"
        if r["detail"] and r["status"] != "PASS":
            line += f"\n      ↳ {r['detail']}"
        print(line)
    totals = {s: sum(1 for r in RESULTS if r["status"] == s) for s in ("PASS", "FAIL", "SKIP")}
    print(f"\n{totals['PASS']} PASS · {totals['FAIL']} FAIL · {totals['SKIP']} SKIP")
    if args.json:
        Path(args.json).write_text(json.dumps({"totals": totals, "results": RESULTS}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 1 if totals["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
