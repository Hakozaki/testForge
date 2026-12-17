#!/usr/bin/env python3
"""O que mudou no código e ainda não tem teste: motor do `/testforge novo` e do hook.

Uso (a partir da raiz do projeto):
    python3 changes.py [ROOT]                     # alterações locais (área de trabalho + stage + não rastreados) × HEAD
    python3 changes.py [ROOT] --base main         # tudo desde o ancestral comum com main
    python3 changes.py [ROOT] --files a.py b.ts   # só estes arquivos (usado pelo hook)
    python3 changes.py [ROOT] --run               # registra a linha de base dos módulos afetados (para o fix_plan verify)
    python3 changes.py [ROOT] --no-write          # só imprime o JSON, sem gravar plano

Para cada arquivo de produção alterado (Python, Java, TypeScript/JavaScript):
  - funções/métodos com lógica (decisões: if, comparações, laços, exceções…) tocados
    pela alteração e que nenhum teste do módulo referencia → item "funcao";
  - fronteiras numéricas nas linhas alteradas sem evidência nos testes → item "fronteira";
  - testes alterados com sinal de qualidade corrigível → item "qualidade".
Grava reports/testforge/changes-<data>/{changes.md, fix-plan.json}, consumido por
`fix_plan.py next/verify` exatamente como o plano do check-up. Somente leitura no projeto.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import boundaries as bnd  # noqa: E402
import quality as qa  # noqa: E402
from config_check import check as check_config  # noqa: E402
from diff_scope import classify  # noqa: E402
from discover import discover  # noqa: E402
from testscan import JS_SUFFIXES, java_tokens, js_tokens  # noqa: E402
from tf_common import (SEVERITY_ORDER, emit, git, is_java_test_file, is_js_test_file, is_python_test_file,  # noqa: E402
                       now_iso, read_text, walk_files)

VERSION = "0.4"
CODE_SUFFIXES = {".py", ".java"} | JS_SUFFIXES
FIXABLE = {"teste_focado", "assercao_constante", "excecao_engolida", "verificacao_inalcancavel", "mock_testa_mock",
           "sem_verificacao", "excecao_sem_garantia", "espera_fixa"}
PY_SKIP_FILES = {"settings.py", "manage.py", "setup.py", "conftest.py", "wsgi.py", "asgi.py", "urls.py", "apps.py",
                 "admin.py", "noxfile.py"}
SKIP_PARTS = {"migrations", "tests", "test", "__tests__", "__mocks__", "e2e", "cypress", "fixtures", "mocks", "stories"}


# --------------------------------------------------------------------------
# Alterações (git)
# --------------------------------------------------------------------------

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.M)


def changed_lines(root: Path, base: str | None, only: list[str] | None) -> tuple[dict[str, set[int] | None], str | None, str]:
    """{arquivo relativo à raiz: linhas alteradas (None = arquivo inteiro novo)}."""
    top = git(root, "rev-parse", "--show-toplevel")
    if top is None:
        raise SystemExit("changes.py precisa de um repositório git.")
    has_head = git(root, "rev-parse", "--verify", "-q", "HEAD") is not None
    if base:
        ref = git(root, "merge-base", "HEAD", base)
        if ref is None:
            raise SystemExit(f"Ancestral comum com '{base}' não encontrado.")
        desc = f"desde {base} ({ref[:8]})"
    else:
        ref = "HEAD" if has_head else None
        desc = "alterações locais não commitadas"
    out: dict[str, set[int] | None] = {}
    scope = ["--", *only] if only else ["--", "."]
    if ref:
        diff = git(root, "diff", "-U0", "--no-color", "--no-ext-diff", "--relative", ref, *scope) or ""
        current = None
        for line in diff.splitlines():
            if line.startswith("+++ "):
                p = line[4:]
                current = None if p == "/dev/null" else p[2:] if p.startswith("b/") else p
                if current:
                    out.setdefault(current, set())
            elif line.startswith("@@") and current:
                m = _HUNK.match(line)
                if m:
                    start, count = int(m.group(1)), int(m.group(2) or "1")
                    lines = out[current]
                    if lines is not None:
                        lines.update(range(start, start + count) if count else {max(start, 1)})
    tracked_listing = git(root, "ls-files", "--others", "--exclude-standard", *scope) or ""
    for p in tracked_listing.splitlines():
        out[p] = None
    if not ref:  # repositório sem commits: tudo é novo
        for p in (git(root, "ls-files", *scope) or "").splitlines():
            out[p] = None
    return out, ref, desc


# --------------------------------------------------------------------------
# Funções com lógica
# --------------------------------------------------------------------------

def _py_decisions(node: ast.AST) -> tuple[int, set[int]]:
    n, lines = 0, set()
    for x in ast.walk(node):
        k = 0
        if isinstance(x, (ast.If, ast.IfExp, ast.For, ast.While, ast.Try, ast.Raise, ast.Assert, ast.Match)):
            k = 1
        elif isinstance(x, ast.BoolOp):
            k = len(x.values) - 1
        elif isinstance(x, ast.Compare):
            k = len(x.ops)
        elif isinstance(x, ast.comprehension):
            k = len(x.ifs)
        if k:
            n += k
            lines.add(x.lineno)
    return n, lines


def python_functions(path: Path) -> list[dict]:
    try:
        tree = ast.parse(read_text(path))
    except SyntaxError:
        return []
    out = []

    def visit(body, prefix: str | None):
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, node.name)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                dec, dec_lines = _py_decisions(node)
                out.append({"name": node.name, "qualname": f"{prefix}.{node.name}" if prefix else node.name,
                            "start": node.lineno, "end": node.end_lineno or node.lineno,
                            "decisions": dec, "decision_lines": dec_lines, "private": node.name.startswith("_")})
    visit(tree.body, None)
    return out


JS_DECISION_TOKENS = {"if", "switch", "case", "for", "while", "throw", "catch", "&&", "||", "??", "?",
                      "<", ">", "<=", ">=", "===", "!==", "==", "!="}


def js_functions(path: Path) -> list[dict]:
    toks = js_tokens(read_text(path))
    bodies = bnd._js_function_bodies(toks)
    spans = sorted((b, e, name) for b, (name, e) in bodies.items())
    jsx = path.suffix in (".tsx", ".jsx")
    out = []
    for b, e, name in spans:
        if any(b2 < b and e <= e2 for b2, e2, _ in spans):
            continue  # função aninhada (handler dentro do componente): conta para a de fora
        component = jsx and name[:1].isupper()
        n, dec_lines = 0, set()
        for i in range(b + 1, e):
            v = toks[i].value
            if v not in JS_DECISION_TOKENS:
                continue
            if v in ("<", ">") and bnd._jsx_tag(toks, i):
                continue
            nxt = toks[i + 1].value if i + 1 < len(toks) else ""
            if component and v in ("&&", "?", "||", "??") and nxt in ("<", "("):
                continue  # renderização condicional não é regra de negócio
            n += 1
            dec_lines.add(toks[i].line)
        start_line = toks[b].line
        # inclui a linha da assinatura
        k = b
        while k > 0 and toks[k - 1].line >= start_line - 3 and toks[k - 1].value not in (";", "}"):
            k -= 1
        out.append({"name": name, "qualname": name, "start": toks[k].line, "end": toks[e].line, "decisions": n,
                    "decision_lines": dec_lines, "private": name.startswith("_"), "component": component})
    return out


JAVA_DECISION_TOKENS = JS_DECISION_TOKENS - {"??", "===", "!=="}


def java_functions(path: Path) -> list[dict]:
    from testscan import _match_fwd
    toks = java_tokens(read_text(path))
    out = []
    n = len(toks)
    for i, t in enumerate(toks):
        if t.value not in ("public", "protected"):
            continue
        j = i + 1
        while j < n and toks[j].value not in ("(", ";", "{", "=", "class", "interface", "enum", "record"):
            j += 1
        if j >= n or toks[j].value != "(" or toks[j - 1].kind != "id":
            continue
        name = toks[j - 1].value
        if name[:1].isupper():
            continue  # construtor
        pe = _match_fwd(toks, j)
        k = pe + 1
        while k < n and toks[k].value not in ("{", ";"):
            k += 1
        if k >= n or toks[k].value != "{":
            continue
        e = _match_fwd(toks, k)
        dec_toks = [x for x in toks[k + 1:e] if x.value in JAVA_DECISION_TOKENS]
        out.append({"name": name, "qualname": name, "start": t.line, "end": toks[e].line, "decisions": len(dec_toks),
                    "decision_lines": {x.line for x in dec_toks}, "private": False})
    return out


def functions_of(path: Path) -> list[dict]:
    if path.suffix == ".py":
        return python_functions(path)
    if path.suffix == ".java":
        return java_functions(path)
    if path.suffix in JS_SUFFIXES:
        return js_functions(path)
    return []


def is_production(rel: Path) -> bool:
    if classify(rel) != "produção" or rel.suffix not in CODE_SUFFIXES:
        return False
    if rel.name in PY_SKIP_FILES or rel.name.endswith(".d.ts"):
        return False
    if re.search(r"\.(config|setup|stories|story)\.[cm]?[jt]sx?$", rel.name) or rel.name.startswith(("setupTests", "vite-env")):
        return False
    return not (set(p.lower() for p in rel.parts[:-1]) & SKIP_PARTS)


# --------------------------------------------------------------------------
# Referências nos testes
# --------------------------------------------------------------------------

def test_files(module_dir: Path) -> list[Path]:
    out = []
    for f in walk_files(module_dir):
        r = f.relative_to(module_dir)
        if is_python_test_file(r) or is_java_test_file(r) or is_js_test_file(r) or \
                (f.suffix in JS_SUFFIXES and set(r.parts[:-1]) & {"__tests__"}):
            out.append(f)
    return out


def referencing_tests(module_dir: Path, name: str, texts: dict[Path, str] | None = None) -> list[str]:
    pat = re.compile(rf"(?<![\w$]){re.escape(name)}(?![\w$])")
    texts = texts if texts is not None else {f: read_text(f, 500_000) for f in test_files(module_dir)}
    return sorted(str(f) for f, t in texts.items() if pat.search(t))


# --------------------------------------------------------------------------
# Análise
# --------------------------------------------------------------------------

def _module_of(rel_root: str, modules: list[str]) -> str | None:
    return next((m for m in modules if m == "." or rel_root == m or rel_root.startswith(m + "/")), None)


def analyze(root: Path, base: str | None = None, files: list[str] | None = None) -> dict:
    changes, ref, desc = changed_lines(root, base, files)
    inv = discover(root)
    modules = sorted((m["path"] for m in inv["modules"]), key=len, reverse=True)
    by_module: dict[str, dict] = {}
    ignored = []
    for path, lines in sorted(changes.items()):
        f = root / path
        if not f.is_file():
            continue
        rel = Path(path)
        mod = _module_of(path, modules)
        if mod is None:
            if rel.suffix in CODE_SUFFIXES:
                ignored.append({"file": path, "reason": "fora de um módulo descoberto"})
            continue
        entry = by_module.setdefault(mod, {"production": {}, "tests": {}})
        if is_production(rel):
            entry["production"][path] = lines
        elif classify(rel) == "teste":
            entry["tests"][path] = lines
        elif rel.suffix in CODE_SUFFIXES:
            ignored.append({"file": path, "reason": "configuração/suporte"})

    items, attention, summary = [], [], []
    for mod, entry in sorted(by_module.items()):
        mdir = root / mod
        texts = {t: read_text(t, 500_000) for t in test_files(mdir)}
        mod_summary = {"module": mod, "production_files": sorted(entry["production"]), "test_files": sorted(entry["tests"]),
                       "functions": []}
        for path, lines in sorted(entry["production"].items()):
            for fn in functions_of(root / path):
                touched = lines is None or any(fn["start"] <= ln <= fn["end"] for ln in lines)
                if not touched or fn["decisions"] == 0 or fn["private"]:
                    continue
                refs = referencing_tests(mdir, fn["name"], texts)
                is_new = lines is None or all(ln in lines for ln in range(fn["start"], fn["end"] + 1))
                if not is_new and not (fn["decision_lines"] & lines):
                    continue  # alteração não tocou nenhuma decisão (texto, estilo, logging…)
                info = {"file": path, "function": fn["qualname"], "line": fn["start"], "decisions": fn["decisions"],
                        "new": is_new, "tests": [str(Path(r).relative_to(root)) for r in refs]}
                mod_summary["functions"].append(info)
                if refs:
                    if not entry["tests"]:
                        attention.append({**info, "module": mod,
                                          "note": "função com testes existentes foi alterada, mas nenhum teste mudou: confira se o comportamento novo está coberto"})
                    continue
                state = "nova" if is_new else "alterada"
                items.append({
                    "key": f"fn|{mod}|{path}|{fn['qualname']}", "module": mod, "kind": "funcao", "priority": 3,
                    "severity": "alta" if is_new else "média",
                    "title": f"Testar `{fn['qualname']}` ({state})", "file": path, "line": fn["start"], "end_line": fn["end"],
                    "function": fn["qualname"], "name": fn["name"], "decisions": fn["decisions"],
                    "evidence": f"`{fn['qualname']}` ({state}, {fn['decisions']} decisão(ões)) em {path}:{fn['start']}–{fn['end']}: "
                                f"nenhum teste do módulo a referencia.",
                    "action": "Criar testes para os caminhos principais, casos inválidos e cada decisão relevante (um caso de cada lado), "
                              "verificando resultado observável, no estilo do módulo.",
                    "verify": f"a suíte passa, há teste que chama `{fn['name']}` e esses testes não têm sinais de qualidade",
                })
        # fronteiras nas linhas alteradas
        if entry["production"]:
            bd = bnd.analyze(mdir, root, mod)
            for g in bd["gaps"]:
                lines = entry["production"].get(g["file"], "x")
                if lines == "x" or (lines is not None and g["line"] not in lines):
                    continue
                values = " e ".join(map(str, g["required_values"]))
                items.append({
                    "key": f"bnd|{mod}|{g['file']}|{g.get('function')}|{g['expression']}", "module": mod, "kind": "fronteira",
                    "priority": 2, "severity": "alta",
                    "title": f"Testar a fronteira `{g['expression']}`" + (f" em {g['function']}" if g.get("function") else ""),
                    "file": g["file"], "line": g["line"], "function": g.get("function"), "expression": g["expression"],
                    "values": g["required_values"], "confirmation": "nao_sondada", "mutation": g.get("mutation"),
                    "evidence": g["evidence"], "action": f"Adicionar casos com {values}, verificando o resultado esperado de cada lado.",
                    "verify": "a mutação do operador passa a ser morta",
                })
        # qualidade dos testes alterados
        if entry["tests"]:
            q = qa.audit_quality(mdir, root, mod)
            seen = set()
            for fnd in sorted(q["findings"], key=lambda x: SEVERITY_ORDER.get(x["severity"], 9)):
                if fnd["file"] not in entry["tests"] or fnd["signal"] not in FIXABLE or fnd["test"] in seen:
                    continue
                lines = entry["tests"][fnd["file"]]
                if lines is not None and not any(abs(ln - fnd["line"]) < 40 for ln in lines):
                    continue
                seen.add(fnd["test"])
                items.append({
                    "key": f"qa|{mod}|{fnd['test']}|{fnd['signal']}", "module": mod, "kind": "qualidade", "signal": fnd["signal"],
                    "priority": 1, "severity": fnd["severity"], "title": f"Corrigir {fnd['signal']} em {fnd['test'].split('::')[-1]}",
                    "test": fnd["test"], "file": fnd["file"], "line": fnd["line"], "evidence": fnd["evidence"],
                    "action": fnd["action"], "also": [], "verify": f"quality.py deixa de apontar {fnd['signal']} neste teste",
                })
        summary.append(mod_summary)

    items.sort(key=lambda i: (i["priority"], i["module"], i["file"], i["line"]))
    for n, i in enumerate(items, 1):
        i["id"] = f"NOV-{n:03d}"
        i["status"] = "pendente"
    return {"generated_at": now_iso(), "root": str(root), "scope": desc, "reference": ref, "modules": summary,
            "items": items, "attention": attention, "ignored": ignored,
            "modules_inventory": {m["path"]: m for m in inv["modules"]}}


def to_markdown(r: dict) -> str:
    out = ["# TestForge — o que mudou e está sem teste", "", f"Escopo: {r['scope']} · gerado em {r['generated_at']}", ""]
    if not r["items"] and not r["attention"]:
        out += ["Nenhuma regra alterada sem teste. ✓", ""]
    if r["items"]:
        out += ["## Itens", "", "| ID | Tipo | Item | Onde |", "|---|---|---|---|"]
        out += [f"| {i['id']} | {i['kind']} | {i['title']} | `{i['file']}:{i['line']}` |" for i in r["items"]]
        out.append("")
    if r["attention"]:
        out += ["## Conferir", ""] + [f"- `{a['function']}` ({a['file']}:{a['line']}): {a['note']}" for a in r["attention"]] + [""]
    for b in r.get("baselines_status", []):
        out.append(f"- linha de base {b['module']}: {b['status']}" + (f" — falhas: {', '.join(b['failed'][:5])}" if b["failed"] else ""))
    out += ["", "Próximo passo: `/testforge novo` (ou `fix_plan.py next`/`verify` com este plano)."]
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--base")
    ap.add_argument("--files", nargs="+")
    ap.add_argument("--run", action="store_true", help="executa a suíte dos módulos afetados para registrar a linha de base")
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--no-write", action="store_true")
    ap.add_argument("--out-dir")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    r = analyze(root, args.base, args.files)
    inventory = r.pop("modules_inventory")
    if args.no_write:
        emit(r)
        return 0

    cfg = check_config(root)
    eff = cfg.get("effective") or {}
    configured = {m["path"]: m for m in (eff.get("modules") or []) if isinstance(m, dict)}
    reports_dir = root / ((eff.get("reports") or {}).get("directory") or "reports/testforge")
    out_dir = Path(args.out_dir).resolve() if args.out_dir else reports_dir / f"changes-{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
    raw = out_dir / "raw"
    affected = sorted({i["module"] for i in r["items"]})
    commands, baselines, bstatus = {}, {}, []
    for mod in affected:
        m = inventory[mod]
        commands[mod] = (configured.get(mod) or {}).get("test_command") or (m["commands"][0]["cmd"] if m["commands"] else None)
    if args.run:
        from checkup import run_baseline
        with tempfile.TemporaryDirectory(prefix="testforge-changes-") as tmp:
            for mod in affected:
                if not commands[mod]:
                    continue
                slug = mod.replace("/", "_").replace(".", "root")
                mtmp = Path(tmp) / slug
                mtmp.mkdir()
                b = run_baseline(inventory[mod], root / mod, commands[mod], args.timeout, mtmp, root)
                commands[mod] = (b.get("plan") or {}).get("plain_cmd") or commands[mod]
                emit(b, str(raw / f"run-{slug}.json"))
                baselines[mod] = str(raw / f"run-{slug}.json")
                bstatus.append({"module": mod, "status": b["status"], "failed": b.get("failed_tests") or [],
                                "reason": b.get("blocked_reason")})
    else:
        for mod in affected:  # mesmo comando que o check-up usaria
            from checkup import build_command
            with tempfile.TemporaryDirectory() as tmp:
                commands[mod] = build_command(inventory[mod], root / mod, commands[mod], Path(tmp))["plain_cmd"] if commands[mod] else None
    r["baselines_status"] = bstatus
    plan = {"version": VERSION, "source": "changes", "generated_at": r["generated_at"], "root": str(root), "scope": r["scope"],
            "checkup_dir": str(out_dir), "items": r["items"], "baselines": baselines, "commands": commands,
            "junit": {m: [] for m in affected}}
    emit(plan, str(out_dir / "fix-plan.json"))
    emit(r, str(out_dir / "changes.json"))
    (out_dir / "changes.md").write_text(to_markdown(r), encoding="utf-8")
    print(f"Alterações: {r['scope']} · {len(r['items'])} item(ns) · plano: {out_dir / 'fix-plan.json'}")
    for i in r["items"]:
        print(f"- {i['id']} [{i['kind']}] {i['title']} ({i['file']}:{i['line']})")
    for a in r["attention"]:
        print(f"- conferir: `{a['function']}` ({a['file']}:{a['line']}) — {a['note']}")
    for b in bstatus:
        print(f"- linha de base {b['module']}: {b['status']}" + (f" — falhas já existentes ou causadas pela alteração: {', '.join(b['failed'][:5])}" if b["failed"] else "")
              + (f" — {b['reason']}" if b.get("reason") else ""))
    if not r["items"] and not r["attention"]:
        print("Nenhuma regra alterada sem teste.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
