#!/usr/bin/env python3
"""Fronteiras numéricas do código de produção sem evidência nos testes.

Uso:
    python3 boundaries.py MODULO [--root RAIZ] [--module-name NOME] [--out ARQUIVO]

Para cada comparação `expr OP C` (C literal ou constante nomeada do módulo),
calcula os dois valores que distinguem o operador do seu vizinho:
    x >= C  →  {C-1, C}      x >  C  →  {C, C+1}
    x <= C  →  {C, C+1}      x <  C  →  {C-1, C}
e procura esses valores nos testes do módulo (literais, a constante pelo nome
ou NOME ± k). A ausência é um indício de lacuna de fronteira: confirmar com
cobertura de branches ou com a mutação de fronteira registrada em "mutation"
(veja probe_mutations.py). A presença do valor não prova que a fronteira é
verificada.
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from testscan import JS_SUFFIXES, java_tokens, js_tokens  # noqa: E402
from tf_common import emit, is_java_test_file, is_js_test_file, is_python_test_file, now_iso, read_text, rel, walk_files  # noqa: E402

FLIP = {">=": ">", ">": ">=", "<=": "<", "<": "<="}
SWAP = {">=": "<=", "<=": ">=", ">": "<", "<": ">"}
PY_OPS = {ast.GtE: ">=", ast.Gt: ">", ast.LtE: "<=", ast.Lt: "<"}
SKIP_DIRS = {"migrations", "tests", "test"}


def required(op: str, c):
    if isinstance(c, float) and not c.is_integer():
        return [c]
    c = int(c) if isinstance(c, float) else c
    return {">=": [c - 1, c], ">": [c, c + 1], "<=": [c, c + 1], "<": [c - 1, c]}[op]


# --------------------------------------------------------------------------
# Evidência nos testes
# --------------------------------------------------------------------------

class TestEvidence:
    def __init__(self):
        self.literals: set = set()
        self.names: set[str] = set()
        self.offsets: set[tuple[str, int]] = set()

    def covers(self, value, const_name: str | None, const_value) -> bool:
        if value in self.literals:
            return True
        if const_name and const_value is not None:
            if value == const_value and const_name in self.names:
                return True
            if (const_name, value - const_value) in self.offsets:
                return True
        return False


def _py_test_evidence(tree: ast.AST, ev: TestEvidence):
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            ev.literals.add(n.value)
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub) and isinstance(n.operand, ast.Constant) \
                and isinstance(n.operand.value, (int, float)):
            ev.literals.add(-n.operand.value)
        elif isinstance(n, ast.Name):
            ev.names.add(n.id)
        elif isinstance(n, ast.Attribute):
            ev.names.add(n.attr)
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub)) and isinstance(n.right, ast.Constant) \
                and isinstance(n.right.value, int):
            name = n.left.id if isinstance(n.left, ast.Name) else n.left.attr if isinstance(n.left, ast.Attribute) else None
            if name:
                ev.offsets.add((name, n.right.value if isinstance(n.op, ast.Add) else -n.right.value))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"-?\d+", n.value.strip()):
            ev.literals.add(int(n.value))


def _java_num(text: str):
    t = text.replace("_", "").rstrip("lLfFdD")
    try:
        return int(t, 0) if not re.search(r"[.eE]", t) or t.lower().startswith("0x") else float(t)
    except ValueError:
        return None


def _java_test_evidence(toks, ev: TestEvidence):
    for i, t in enumerate(toks):
        if t.kind == "num":
            v = _java_num(t.value)
            if v is not None:
                neg = i > 0 and toks[i - 1].value == "-" and (i < 2 or toks[i - 2].value in ("(", ",", "=", "return"))
                ev.literals.add(-v if neg else v)
        elif t.kind == "id":
            ev.names.add(t.value)
            if i + 2 < len(toks) and toks[i + 1].value in ("+", "-") and toks[i + 2].kind == "num":
                v = _java_num(toks[i + 2].value)
                if isinstance(v, int):
                    ev.offsets.add((t.value, v if toks[i + 1].value == "+" else -v))
        elif t.kind == "str" and re.fullmatch(r"([\"'`])-?\d+\1", t.value):
            ev.literals.add(int(t.value[1:-1]))


# --------------------------------------------------------------------------
# Produção
# --------------------------------------------------------------------------

def _py_constants(trees) -> dict[str, object]:
    consts = {}
    for tree in trees:
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, (int, float)) \
                    and not isinstance(n.value.value, bool):
                for t in n.targets:
                    if isinstance(t, ast.Name) and t.id.isupper():
                        consts[t.id] = n.value.value
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and isinstance(n.value, ast.Constant) \
                    and isinstance(n.value.value, (int, float)) and n.target.id.isupper():
                consts[n.target.id] = n.value.value
    return consts


def _py_resolve(node, consts):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value, None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        return -node.operand.value, None
    name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
    if name and name in consts:
        return consts[name], name
    return None, None


def _is_trivial_len(expr, value) -> bool:
    return isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "len" and value in (0, 1)


def python_boundaries(files: list[Path], root: Path) -> list[dict]:
    parsed = []
    for f in files:
        try:
            parsed.append((f, read_text(f), ast.parse(read_text(f))))
        except SyntaxError:
            continue
    consts = _py_constants(t for _, _, t in parsed)
    found = []
    for f, text, tree in parsed:
        lines = text.splitlines()
        parents = {}
        for p in ast.walk(tree):
            for ch in ast.iter_child_nodes(p):
                parents[ch] = p
        for n in ast.walk(tree):
            if not isinstance(n, ast.Compare):
                continue
            operands = [n.left] + list(n.comparators)
            for k, op in enumerate(n.ops):
                if type(op) not in PY_OPS:
                    continue
                left, right = operands[k], operands[k + 1]
                sym = PY_OPS[type(op)]
                rv, rname = _py_resolve(right, consts)
                lv, lname = _py_resolve(left, consts)
                if rv is not None and lv is None:
                    expr, value, cname, norm_op = left, rv, rname, sym
                elif lv is not None and rv is None:
                    expr, value, cname, norm_op = right, lv, lname, SWAP[sym]
                else:
                    continue
                if _is_trivial_len(expr, value):
                    continue
                func = n
                while func in parents and not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    func = parents[func]
                # posição do operador para a sonda de mutação
                line_text = lines[left.end_lineno - 1] if left.end_lineno == right.lineno else None
                col = None
                if line_text is not None:
                    seg = line_text[left.end_col_offset:right.col_offset]
                    m = re.search(re.escape(sym) + r"(?!=)", seg)
                    if m:
                        col = left.end_col_offset + m.start()
                found.append({
                    "file": rel(f, root), "line": n.lineno,
                    "function": func.name if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)) else None,
                    "expression": ast.unparse(n), "operator": norm_op, "constant": cname, "value": value,
                    "mutation": {"file": rel(f, root), "line": left.end_lineno, "col": col, "original": sym,
                                 "replacement": FLIP[sym]} if col is not None else None,
                })
    return found


def java_boundaries(files: list[Path], root: Path) -> list[dict]:
    tokenized = [(f, read_text(f), java_tokens(read_text(f))) for f in files]
    consts = {}
    for _, _, toks in tokenized:
        for i, t in enumerate(toks):
            if t.value == "final" and i + 4 < len(toks):
                # static final int NOME = 30;
                j = i + 1
                while j < len(toks) and toks[j].value not in ("=", ";"):
                    j += 1
                if j + 2 < len(toks) and toks[j].value == "=" and toks[j + 1].kind == "num" and toks[j + 2].value == ";":
                    name = toks[j - 1].value
                    if name.isupper():
                        consts[name] = _java_num(toks[j + 1].value)
    found = []
    for f, text, toks in tokenized:
        lines = text.splitlines()
        method = None
        for i, t in enumerate(toks):
            if t.kind == "id" and i + 1 < len(toks) and toks[i + 1].value == "(" and i > 0 and toks[i - 1].kind == "id" \
                    and toks[i - 1].value not in ("new", "return", "throw", "else"):
                method = t.value
            if t.value not in FLIP or i == 0 or i + 1 >= len(toks):
                continue
            prev, nxt = toks[i - 1], toks[i + 1]
            def val(tok):
                if tok.kind == "num":
                    return _java_num(tok.value), None
                if tok.kind == "id" and tok.value in consts:
                    return consts[tok.value], tok.value
                return None, None
            rv, rname = val(nxt)
            lv, lname = val(prev)
            if rv is not None and lv is None and (prev.kind == "id" or prev.value == ")"):
                if i + 2 < len(toks) and toks[i + 2].value == "(":  # chamada genérica, não comparação
                    continue
                value, cname, op = rv, rname, t.value
            elif lv is not None and rv is None and (nxt.kind == "id" or nxt.value == "(") and not (i >= 2 and toks[i - 2].value in JS_ARITH):
                value, cname, op = lv, lname, SWAP[t.value]
            else:
                continue
            line_text = lines[t.line - 1]
            col = None
            for m in re.finditer(re.escape(t.value) + r"(?![=>])", line_text):
                if t.value == "<" and line_text[m.start():m.start() + 2] == "<=":
                    continue
                if t.value == ">" and m.start() > 0 and line_text[m.start() - 1] in "-=>":
                    continue
                col = m.start()
                break
            found.append({
                "file": rel(f, root), "line": t.line, "function": method,
                "expression": line_text.strip(), "operator": op, "constant": cname, "value": value,
                "mutation": {"file": rel(f, root), "line": t.line, "col": col, "original": t.value,
                             "replacement": FLIP[t.value]} if col is not None else None,
            })
    return found


JS_SKIP_DIRS = {"e2e", "tests", "test", "__tests__", "__mocks__", "cypress", "playwright", "mocks", "fixtures", "stories"}
JS_ARITH = {"*", "/", "+", "-", "%", "**", "<<", ">>"}
JS_CONT = {"*", "/", "+", "-", "%", "**", "<<", ">>", "as", "?", ".", "?.", "??", "||", "&&"}


def _js_const_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Z][A-Z0-9_]*", name))


def _js_function_bodies(toks) -> dict[int, tuple[str, int]]:
    """{índice do `{` do corpo: (nome, índice do `}`)} para `function f(...)`, `const f = (...) =>`,
    `const f = async x =>`, `const f = function (...)` e métodos `f(...) {`."""
    from testscan import _match_fwd
    n = len(toks)
    out = {}

    def body_after_params(k: int):
        if k >= n or toks[k].value != "(":
            return None
        pe = _match_fwd(toks, k)
        j = pe + 1
        while j < n and toks[j].value not in ("{", "=>", ";") and j - pe < 40:  # anotação de retorno
            if toks[j].value in ("(", "[", "<") and toks[j].value != "<":
                j = _match_fwd(toks, j)
            j += 1
        if j < n and toks[j].value == "=>":
            j += 1
        return j if j < n and toks[j].value == "{" else None

    for i, t in enumerate(toks):
        name, b = None, None
        if t.value == "function" and i + 1 < n:
            k = i + 1
            if toks[k].kind == "id":
                name, k = toks[k].value, k + 1
            b = body_after_params(k)
        elif t.value in ("const", "let", "var") and i + 3 < n and toks[i + 1].kind == "id":
            k = i + 2
            while k < n and toks[k].value != "=" and k - i < 30:
                k += 1
            k += 1
            if k < n and toks[k].value == "async":
                k += 1
            if k < n and toks[k].value == "function":
                k += 1
            if k + 1 < n and toks[k].kind == "id" and toks[k + 1].value == "=>":
                b = k + 2 if k + 2 < n and toks[k + 2].value == "{" else None
            else:
                b = body_after_params(k)
            name = toks[i + 1].value
        elif t.kind == "id" and i + 1 < n and toks[i + 1].value == "(" and (i == 0 or toks[i - 1].value in ("}", ";", "{", "async", "static", "get", "set", "public", "private", "protected")) \
                and t.value not in ("if", "for", "while", "switch", "catch", "return", "function"):
            name, b = t.value, body_after_params(i + 1)
        if name and b is not None and b not in out:
            out[b] = (name, _match_fwd(toks, b))
    return out


def js_boundaries(files: list[Path], root: Path) -> list[dict]:
    tokenized = [(f, read_text(f), js_tokens(read_text(f))) for f in files]
    consts = {}
    for _, _, toks in tokenized:
        n = len(toks)
        for i, t in enumerate(toks):
            if t.value not in ("const", "let") or i + 1 >= n or toks[i + 1].kind != "id" or not _js_const_name(toks[i + 1].value):
                continue
            j = i + 2
            if j < n and toks[j].value == ":":  # anotação de tipo simples
                j += 2
            if j + 1 < n and toks[j].value == "=" and toks[j + 1].kind == "num" and (j + 2 >= n or toks[j + 2].value not in JS_CONT):
                consts[toks[i + 1].value] = _java_num(toks[j + 1].value)
    found = []
    for f, text, toks in tokenized:
        lines = text.splitlines()
        n = len(toks)
        bodies = _js_function_bodies(toks)
        scopes: list[tuple[str, int]] = []  # (função, índice do `}` que fecha o corpo)
        for i, t in enumerate(toks):
            while scopes and i > scopes[-1][1]:
                scopes.pop()
            if i in bodies:
                scopes.append(bodies[i])
            func = scopes[-1][0] if scopes else None
            if t.value not in FLIP or i == 0 or i + 1 >= n:
                continue
            prev, nxt = toks[i - 1], toks[i + 1]

            def val(tok):
                if tok.kind == "num":
                    return _java_num(tok.value), None
                if tok.kind == "id" and tok.value in consts:
                    return consts[tok.value], tok.value
                return None, None
            rv, rname = val(nxt)
            lv, lname = val(prev)
            if rv is not None and lv is None and (prev.kind == "id" or prev.value in (")", "]")):
                if i + 2 < n and toks[i + 2].value in ("(", ">", ",") or (i + 2 < n and toks[i + 2].value in JS_ARITH):
                    continue  # genérico TS ou expressão composta (`7 * 86400`, `LIMITE + 1`)
                value, cname, op, subject = rv, rname, t.value, prev
            elif lv is not None and rv is None and (nxt.kind == "id" or nxt.value == "("):
                value, cname, op, subject = lv, lname, SWAP[t.value], nxt
            else:
                continue
            if subject.value in ("length", "size") and value in (0, 1):
                continue  # vazio × não vazio: trivial
            if t.value in (">", "<") and _jsx_tag(toks, i):
                continue
            # coluna: k-ésima ocorrência do operador na linha, conferida com os tokens
            same_line = [x for x in toks if x.line == t.line and x.value == t.value]
            k = sum(1 for x in toks[:i] if x.line == t.line and x.value == t.value)
            line_text = lines[t.line - 1]
            occ = [mm.start() for mm in re.finditer(re.escape(t.value) + r"(?![=>])", line_text)
                   if not (t.value == ">" and mm.start() > 0 and line_text[mm.start() - 1] in "-=>")
                   and not (t.value == "<" and mm.start() > 0 and line_text[mm.start() - 1] == "<")]
            col = occ[k] if len(occ) == len(same_line) else None
            found.append({
                "file": rel(f, root), "line": t.line, "function": func,
                "expression": line_text.strip(), "operator": op, "constant": cname, "value": value,
                "mutation": {"file": rel(f, root), "line": t.line, "col": col, "original": t.value,
                             "replacement": FLIP[t.value]} if col is not None else None,
            })
    return found


def _jsx_tag(toks, i: int) -> bool:
    """`>`/`<` que fecha ou abre uma tag JSX (`<div className="x">5`, `</p>`, `<br />`)."""
    if toks[i].value == "<":
        return i + 1 < len(toks) and (toks[i + 1].value == "/" or (toks[i + 1].kind == "id" and toks[i - 1].value in ("(", ">", "}", "return", "=", "?", ":", "&&")))
    depth, j = 0, i - 1
    while j >= 0 and i - j < 60:
        v = toks[j].value
        if v in ("}", ")"):
            depth += 1
        elif v in ("{", "("):
            if depth == 0:
                return False
            depth -= 1
        elif depth == 0 and v in (";",):
            return False
        elif depth == 0 and v == "<" and j + 1 < len(toks) and toks[j + 1].value == "/":
            return True  # `</tag>`: tag de fechamento, seja qual for o texto antes
        elif depth == 0 and v == "<" and j + 1 < len(toks) and toks[j + 1].kind == "id":
            before = toks[j - 1] if j else None
            return before is None or before.kind not in ("id", "num") and before.value not in (")", "]")
        j -= 1
    return False


def _is_js_prod(r: Path) -> bool:
    name = r.name
    if name.endswith(".d.ts") or re.search(r"\.(config|setup|stories|story)\.[cm]?[jt]sx?$", name) or name.startswith(("setupTests", "vite-env")):
        return False
    return not (set(p.lower() for p in r.parts[:-1]) & (JS_SKIP_DIRS | {"dist", "build", "coverage", "public"}))


def analyze(module_dir: Path, root: Path, module_name: str | None) -> dict:
    py_prod, py_test, java_prod, java_test = [], [], [], []
    js_prod, js_test = [], []
    for f in walk_files(module_dir):
        r = Path(rel(f, module_dir))
        if f.suffix == ".py":
            if is_python_test_file(r) or f.name == "conftest.py":
                py_test.append(f)
            elif not (set(r.parts[:-1]) & SKIP_DIRS) and f.name not in {"setup.py", "manage.py", "noxfile.py", "settings.py"}:
                py_prod.append(f)
        elif f.suffix == ".java":
            (java_test if is_java_test_file(r) else java_prod).append(f)
        elif f.suffix in JS_SUFFIXES:
            if is_js_test_file(r) or set(r.parts[:-1]) & {"__tests__", "e2e", "cypress"}:
                js_test.append(f)
            elif _is_js_prod(r):
                js_prod.append(f)
    ev = TestEvidence()
    for f in py_test:
        try:
            _py_test_evidence(ast.parse(read_text(f)), ev)
        except SyntaxError:
            pass
    for f in java_test:
        _java_test_evidence(java_tokens(read_text(f)), ev)
    for f in js_test:
        _java_test_evidence(js_tokens(read_text(f)), ev)

    items = python_boundaries(py_prod, root) + java_boundaries(java_prod, root) + js_boundaries(js_prod, root)
    findings = []
    for item in items:
        req = required(item["operator"], item["value"])
        missing = [v for v in req if not ev.covers(v, item["constant"], item["value"])]
        item["required_values"] = req
        item["missing_values"] = missing
        item["status"] = "lacuna" if missing else "evidência_encontrada"
        findings.append(item)
    gaps = [x for x in findings if x["status"] == "lacuna"]
    for n, g in enumerate(gaps, 1):
        g["id"] = f"BND-{n:03d}"
        g["module"] = module_name
        g["severity"] = "média"
        g["evidence"] = (f"`{g['expression']}` em {g['file']}:{g['line']}"
                         f"{' (' + g['function'] + ')' if g['function'] else ''}: os testes não usam "
                         f"{', '.join(map(str, g['missing_values']))}.")
        g["risk"] = f"Trocar `{g['mutation']['original'] if g['mutation'] else g['operator']}` por `{FLIP[g['mutation']['original']] if g['mutation'] else FLIP[g['operator']]}` pode passar despercebido."
        g["action"] = f"Adicionar casos com {' e '.join(map(str, g['required_values']))}, verificando o resultado esperado em cada lado."
        g["validation"] = "confirmar com cobertura de branches ou probe_mutations.py"
    return {
        "generated_at": now_iso(),
        "module": module_name,
        "comparisons_analyzed": len(findings),
        "gaps": gaps,
        "covered": [x for x in findings if x["status"] != "lacuna"],
        "note": "Heurística por evidência literal: a presença do valor nos testes não prova que a fronteira é verificada.",
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module")
    ap.add_argument("--root")
    ap.add_argument("--module-name")
    ap.add_argument("--out")
    args = ap.parse_args()
    module = Path(args.module).resolve()
    root = Path(args.root).resolve() if args.root else module
    emit(analyze(module, root, args.module_name or rel(module, root)), args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
