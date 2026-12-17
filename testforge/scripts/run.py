#!/usr/bin/env python3
"""Executa um comando de teste e registra evidências (referência inicial e "depois").

Uso:
    python3 run.py --cwd MODULO --cmd "python -m pytest -q" [--label baseline]
                   [--layer unit|integration|e2e] [--junit "target/surefire-reports/*.xml"]
                   [--timeout 1800] [--repeat N] [--out ARQUIVO]

Registra revisão, alterações locais, comando, duração, testes coletados,
aprovados, falhos, ignorados e o resultado de cada teste (via JUnit XML quando
disponível; para pytest o XML é gerado automaticamente em diretório temporário).

Status:
  aprovado   código 0 e ao menos um teste executado sem falhas
  falhou     testes executaram e algum falhou ou teve erro
  vazio      nenhum teste coletado (não conta como aprovado)
  bloqueado  comando inexistente, tempo esgotado, ambiente não identificado
             como teste ou falha sem nenhum teste executado (compilação,
             dependência, infraestrutura). Nunca conta como aprovado.
Com --repeat N, testes com resultados diferentes entre execuções são
marcados como instáveis.
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tf_common import emit, git_info, now_iso  # noqa: E402

TEST_ENV_VARS = ("TESTFORGE_ENV", "APP_ENV", "ENV", "ENVIRONMENT", "FLASK_ENV", "SPRING_PROFILES_ACTIVE", "NODE_ENV", "RAILS_ENV")
TEST_VALUES = re.compile(r"^(test|testing|ci|dev-test|e2e|integration)$|(^|[-_,])test", re.I)
PROD_VALUES = re.compile(r"^(prod|production|prd|live|main)$|(^|[-_,])prod", re.I)
SAFE_DB_HOSTS = re.compile(r"^(localhost|127\.0\.0\.1|::1|\[::1\]|db|database|postgres|mysql|mariadb|.*test.*|.*ci.*)$", re.I)
SENSITIVE = re.compile(r"(authorization:|bearer\s+[\w.-]+|password=|senha=|token=|api[_-]?key=|secret=)[^\s&]*", re.I)


def redact(text: str) -> str:
    return SENSITIVE.sub(lambda m: m.group(1) + "***", text)


def check_environment(env: dict, strict: bool = True) -> tuple[bool, list[str]]:
    """Ambiente identificável como teste?

    strict=True (integração/E2E): exige indicador positivo de ambiente de teste.
    strict=False (suíte padrão do projeto, ex.: check-up): bloqueia apenas sinais
    explícitos de produção ou banco fora de teste.
    """
    reasons, positive = [], False
    for var in TEST_ENV_VARS:
        val = env.get(var)
        if not val:
            continue
        if PROD_VALUES.search(val):
            return False, [f"{var}={val} indica produção"]
        if TEST_VALUES.search(val):
            positive = True
            reasons.append(f"{var}={val}")
    dsm = env.get("DJANGO_SETTINGS_MODULE", "")
    if dsm:
        if PROD_VALUES.search(dsm.split(".")[-1]):
            return False, [f"DJANGO_SETTINGS_MODULE={dsm} indica produção"]
        if "test" in dsm.lower():
            positive = True
            reasons.append(f"DJANGO_SETTINGS_MODULE={dsm}")
    if env.get("CI", "").lower() in ("true", "1"):
        positive = True
        reasons.append("CI=true")
    for var in ("DATABASE_URL", "DB_URL", "SQLALCHEMY_DATABASE_URI", "SPRING_DATASOURCE_URL", "JDBC_URL"):
        url = env.get(var)
        if not url:
            continue
        if url.startswith("sqlite") or "testcontainers" in url or ":memory:" in url:
            reasons.append(f"{var}: banco local/descartável")
            continue
        m = re.search(r"//(?:[^@/]*@)?(\[[^\]]+\]|[^:/?]+)", url)
        host = m.group(1) if m else ""
        if not SAFE_DB_HOSTS.match(host):
            return False, [f"{var} aponta para host '{host}', que não é identificável como teste"]
        reasons.append(f"{var}: host {host}")
    if not positive:
        if not strict:
            return True, reasons + ["nenhum indicador explícito de ambiente de teste (aceito para a suíte padrão)"]
        return False, ["nenhum indicador de ambiente de teste; defina TESTFORGE_ENV=test em um ambiente isolado"]
    return True, reasons


def parse_junit(files: list[str]) -> dict[str, str]:
    results: dict[str, str] = {}
    for f in files:
        try:
            tree = ET.parse(f)
        except (ET.ParseError, OSError):
            continue
        for tc in tree.iter("testcase"):
            name = f"{tc.get('classname', '')}::{tc.get('name', '')}".strip(":")
            status = "aprovado"
            for child in tc:
                tag = child.tag
                if tag == "failure":
                    status = "falhou"
                elif tag == "error":
                    status = "erro"
                elif tag == "skipped":
                    status = "ignorado"
            results[name] = status
    return results


def counts_from_results(results: dict[str, str]) -> dict:
    c = {"coletados": len(results), "aprovados": 0, "falhos": 0, "erros": 0, "ignorados": 0}
    for s in results.values():
        c[{"aprovado": "aprovados", "falhou": "falhos", "erro": "erros", "ignorado": "ignorados"}[s]] += 1
    return c


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def counts_from_output(out: str) -> dict | None:
    out = ANSI.sub("", out)
    # Vitest: "Tests  5 passed | 1 failed | 2 skipped (8)"
    vt = re.search(r"^\s*Tests\s+((?:\d+ \w+(?: \| )?)+)\s*\((\d+)\)", out, re.M)
    if vt:
        d = {k: int(n) for n, k in re.findall(r"(\d+) (\w+)", vt.group(1))}
        fa, sk = d.get("failed", 0), d.get("skipped", 0) + d.get("todo", 0)
        total = int(vt.group(2))
        return {"coletados": total, "aprovados": d.get("passed", 0), "falhos": fa, "erros": 0, "ignorados": sk}
    # Jest: "Tests:       1 failed, 2 skipped, 5 passed, 8 total"
    jt = re.search(r"^Tests:\s+(.+?), (\d+) total", out, re.M)
    if jt:
        d = {k: int(n) for n, k in re.findall(r"(\d+) (\w+)", jt.group(1))}
        total = int(jt.group(2))
        return {"coletados": total, "aprovados": d.get("passed", 0), "falhos": d.get("failed", 0), "erros": 0,
                "ignorados": d.get("skipped", 0) + d.get("todo", 0)}
    # Playwright: "  5 passed (3.2s)" / "  1 failed" / "  2 skipped" / "  1 flaky"
    if re.search(r"^\s+\d+ passed \([\d.]+m?s\)", out, re.M) or re.search(r"Running \d+ tests? using", out):
        d = {k: int(n) for n, k in re.findall(r"^\s+(\d+) (passed|failed|skipped|flaky|did not run|interrupted)", out, re.M)}
        if d:
            ap, fa, sk = d.get("passed", 0) + d.get("flaky", 0), d.get("failed", 0) + d.get("interrupted", 0), d.get("skipped", 0) + d.get("did not run", 0)
            return {"coletados": ap + fa + sk, "aprovados": ap, "falhos": fa, "erros": 0, "ignorados": sk}
    # pytest: "== 3 passed, 1 failed, 2 skipped in 0.12s =="
    m = re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected)", out)
    if m and re.search(r"(passed|failed|error|skipped).* in [\d.]+s", out):
        d = {}
        for n, k in m:
            d[k] = d.get(k, 0) + int(n)
        ap, fa, er, sk = d.get("passed", 0) + d.get("xfailed", 0), d.get("failed", 0) + d.get("xpassed", 0), d.get("error", 0) + d.get("errors", 0), d.get("skipped", 0)
        return {"coletados": ap + fa + er + sk, "aprovados": ap, "falhos": fa, "erros": er, "ignorados": sk}
    # unittest / django: "Ran 5 tests" + "FAILED (failures=1, errors=1, skipped=2)" ou "OK (skipped=1)"
    ran = re.search(r"Ran (\d+) tests?", out)
    if ran:
        total = int(ran.group(1))
        fa = sum(int(x) for x in re.findall(r"failures=(\d+)", out))
        er = sum(int(x) for x in re.findall(r"errors=(\d+)", out))
        sk = sum(int(x) for x in re.findall(r"skipped=(\d+)", out))
        return {"coletados": total, "aprovados": total - fa - er - sk, "falhos": fa, "erros": er, "ignorados": sk}
    # Maven surefire: "Tests run: 10, Failures: 1, Errors: 0, Skipped: 2" (linha de resumo final)
    mv = re.findall(r"Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+)\s*$", out, re.M)
    if mv:
        t, fa, er, sk = map(int, mv[-1])
        return {"coletados": t, "aprovados": t - fa - er - sk, "falhos": fa, "erros": er, "ignorados": sk}
    # Gradle: "10 tests completed, 1 failed, 2 skipped"
    gr = re.search(r"(\d+) tests? completed(?:, (\d+) failed)?(?:, (\d+) skipped)?", out)
    if gr:
        t, fa, sk = int(gr.group(1)), int(gr.group(2) or 0), int(gr.group(3) or 0)
        return {"coletados": t, "aprovados": t - fa - sk, "falhos": fa, "erros": 0, "ignorados": sk}
    if re.search(r"no tests ran|collected 0 items|Ran 0 tests|No tests found|No test files found", out):
        return {"coletados": 0, "aprovados": 0, "falhos": 0, "erros": 0, "ignorados": 0}
    return None


def run_once(cmd: str, cwd: Path, timeout: int, junit_globs: list[str], env: dict) -> dict:
    start = time.time()
    junit_tmp = None
    argv = shlex.split(cmd)
    if any(re.search(r"(^|/)pytest$", a) or a == "pytest" for a in argv) and not any(a.startswith("--junitxml") for a in argv):
        junit_tmp = Path(tempfile.mkdtemp(prefix="testforge-junit-")) / "pytest.xml"
        argv.append(f"--junitxml={junit_tmp}")
    elif any(a == "vitest" or a.endswith("/vitest") for a in argv) and not any(a.startswith("--outputFile") for a in argv):
        junit_tmp = Path(tempfile.mkdtemp(prefix="testforge-junit-")) / "vitest.xml"
        if not any(a.startswith("--reporter") for a in argv):
            argv.append("--reporter=default")
        argv += ["--reporter=junit", f"--outputFile.junit={junit_tmp}"]
    try:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
        rc, out, err = proc.returncode, proc.stdout, proc.stderr
        block = None
        if rc in (126, 127):
            block = f"comando não executável (código {rc})"
    except FileNotFoundError as exc:
        rc, out, err, block = None, "", str(exc), f"comando não encontrado: {argv[0]}"
    except subprocess.TimeoutExpired as exc:
        rc = None
        out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        block = f"tempo esgotado após {timeout}s"
    duration = round(time.time() - start, 2)

    xml_files = []
    if junit_tmp and junit_tmp.exists():
        xml_files.append(str(junit_tmp))
    for g in junit_globs:
        for f in glob.glob(str(cwd / g)):
            if os.path.getmtime(f) >= start - 1:
                xml_files.append(f)
    results = parse_junit(xml_files)
    combined = out + "\n" + err
    failed = sorted(n for n, st in results.items() if st in ("falhou", "erro"))
    if not results:  # unittest/Django sem JUnit XML: "FAIL: test_x (modulo.Classe.test_x)"
        failed = sorted({f"{m.group(3).rsplit('.', 1)[0] if m.group(3).endswith(m.group(2)) else m.group(3)}::{m.group(2)}"
                         for m in re.finditer(r"^(FAIL|ERROR): (\w+) \(([^)]+)\)", combined, re.M)})
    counts = counts_from_results(results) if results else counts_from_output(combined)

    if block:
        status = "bloqueado"
    elif counts is None:
        status = "bloqueado" if rc != 0 else "indeterminado"
        block = "falha sem testes executados (compilação, dependência ou infraestrutura)" if rc != 0 else "resultado não interpretado"
    elif counts["coletados"] == 0:
        status = "vazio" if rc in (0, 5) else "bloqueado"
        if status == "bloqueado":
            block = "falha antes da execução dos testes"
    elif counts["falhos"] or counts["erros"] or rc != 0:
        status = "falhou"
    else:
        status = "aprovado"
    if junit_tmp:
        try:
            junit_tmp.unlink(missing_ok=True)
            junit_tmp.parent.rmdir()
        except OSError:
            pass
    return {
        "status": status, "exit_code": rc, "duration_s": duration, "blocked_reason": block,
        "counts": counts, "tests": results, "failed_tests": failed, "junit_files": [f for f in xml_files if not junit_tmp or f != str(junit_tmp)],
        "output_tail": redact("\n".join(combined.strip().splitlines()[-40:])),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cwd", default=".")
    ap.add_argument("--cmd", required=True)
    ap.add_argument("--label", default="execucao")
    ap.add_argument("--layer", choices=["unit", "integration", "e2e", "all"], default="unit")
    ap.add_argument("--require-test-env", action="store_true",
                    help="bloqueia se o ambiente não for identificável como teste (padrão para integration/e2e)")
    ap.add_argument("--junit", action="append", default=[], help="glob de relatórios JUnit XML relativo a --cwd")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--out")
    args = ap.parse_args()

    cwd = Path(args.cwd).resolve()
    env = dict(os.environ)
    record = {
        "label": args.label, "started_at": now_iso(), "cwd": str(cwd), "command": args.cmd, "layer": args.layer,
        "git": git_info(cwd),
    }
    if args.layer in ("integration", "e2e", "all") or args.require_test_env:
        ok, reasons = check_environment(env)
        record["environment"] = {"identified_as_test": ok, "evidence": reasons}
        if not ok:
            record.update({"status": "bloqueado", "blocked_reason": "; ".join(reasons), "counts": None, "tests": {},
                           "runs": [], "duration_s": 0})
            emit(record, args.out)
            return 2

    runs = [run_once(args.cmd, cwd, args.timeout, args.junit, env) for _ in range(max(1, args.repeat))]
    last = runs[-1]
    record.update({k: last[k] for k in ("status", "exit_code", "blocked_reason", "counts", "tests", "failed_tests", "junit_files", "output_tail")})
    record["duration_s"] = round(sum(r["duration_s"] for r in runs), 2)
    if len(runs) > 1:
        names = set().union(*(r["tests"].keys() for r in runs))
        flaky = sorted(n for n in names if len({r["tests"].get(n) for r in runs} - {None}) > 1)
        record["repeat"] = {"runs": len(runs), "statuses": [r["status"] for r in runs], "instaveis": flaky}
        if flaky and record["status"] == "aprovado":
            record["status"] = "instavel"
    emit(record, args.out)
    return {"aprovado": 0, "falhou": 1, "instavel": 1, "vazio": 3}.get(record["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
