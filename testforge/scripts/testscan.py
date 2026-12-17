"""Extração e normalização estrutural de casos de teste (Python e Java).

Python usa a AST da biblioteca padrão. Java usa um analisador léxico próprio
com casamento de chaves: é uma aproximação estrutural, suficiente para
encontrar candidatos, nunca para provar equivalência.

Normalização aplicada (seção 6 da especificação):
- remove nome do teste, docstring e @DisplayName;
- renomeia variáveis locais de forma canônica (_v0, _v1...);
- PRESERVA constantes, operadores, chamadas, atributos, fixtures e decoradores.
Uma segunda impressão digital ("abstrata") troca constantes por um marcador
para encontrar candidatos a parametrização.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from tf_common import is_java_test_file, is_js_test_file, is_python_test_file, read_text, rel, walk_files

JS_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"}
TEST_ANNOTATIONS = {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}
SETUP_ANNOTATIONS = {"BeforeEach", "BeforeAll", "Before", "BeforeClass", "BeforeMethod"}
UNITTEST_SETUP = {"setUp", "setUpClass", "setUpTestData", "asyncSetUp"}


@dataclass
class TestCase:
    id: str
    file: str
    line: int
    end_line: int
    name: str
    language: str
    params: tuple = ()
    decorators: tuple = ()
    context: str = ""
    scope: str = ""
    body: str = ""
    body_abstract: str = ""
    constants: tuple = ()
    statements: int = 0
    source: str = ""
    node: object = None  # ast.FunctionDef ou lista de tokens (Java)
    class_name: str | None = None
    extra: dict = field(default_factory=dict)

    @property
    def key_exact(self):
        return (self.language, self.body, self.params, self.decorators, self.context, self.scope)

    @property
    def key_body(self):
        return (self.language, self.body)

    @property
    def key_abstract(self):
        return (self.language, self.body_abstract, self.params, self.decorators, self.context, self.scope)


def _h(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


# ==========================================================================
# Python
# ==========================================================================

class _Renamer(ast.NodeTransformer):
    def __init__(self, keep: set[str]):
        self.keep = keep
        self.map: dict[str, str] = {}

    def _new(self, name: str) -> str:
        if name not in self.map:
            self.map[name] = f"_v{len(self.map)}"
        return self.map[name]

    def visit_Name(self, node: ast.Name):
        if node.id in self.map:
            node.id = self.map[node.id]
        elif isinstance(node.ctx, ast.Store) and node.id not in self.keep:
            node.id = self._new(node.id)
        return node

    def visit_ExceptHandler(self, node: ast.ExceptHandler):
        if node.name:
            node.name = self._new(node.name)
        self.generic_visit(node)
        return node

    def visit_arg(self, node: ast.arg):  # parâmetros de lambdas internas
        if node.arg not in self.keep:
            node.arg = self._new(node.arg)
        node.annotation = None
        return node


class _Abstract(ast.NodeTransformer):
    def __init__(self):
        self.constants: list = []

    def visit_Constant(self, node: ast.Constant):
        if isinstance(node.value, (int, float, complex, str, bytes)) and not isinstance(node.value, bool):
            self.constants.append(node.value)
            return ast.copy_location(ast.Constant(value="§C"), node)
        return node


def _strip_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:] or [ast.Pass()]
    return body


def _dump(nodes) -> str:
    return "\n".join(ast.dump(n, annotate_fields=False, include_attributes=False) for n in nodes)


def _is_pytest_fixture(fn: ast.AST) -> bool:
    for d in getattr(fn, "decorator_list", []):
        src = ast.unparse(d)
        if src.startswith(("pytest.fixture", "fixture")):
            return True
    return False


def _is_test_class(cls: ast.ClassDef) -> bool:
    if cls.name.startswith("Test"):
        return True
    for b in cls.bases:
        src = ast.unparse(b)
        if src.endswith(("TestCase", "SimpleTestCase", "TransactionTestCase", "LiveServerTestCase", "APITestCase")):
            return True
    return False


def _class_context(cls: ast.ClassDef) -> str:
    parts = ["bases=" + ",".join(sorted(ast.unparse(b) for b in cls.bases)),
             "decorators=" + ",".join(sorted(ast.unparse(d) for d in cls.decorator_list))]
    for item in cls.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and (item.name in UNITTEST_SETUP or _is_pytest_fixture(item)):
            parts.append(item.name + ":" + _h(_dump(item.body)))
        elif isinstance(item, ast.Assign):
            parts.append("attr:" + ast.unparse(item))
    return "|".join(parts)


def _module_context(tree: ast.Module) -> str:
    parts = []
    for item in tree.body:
        if isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in item.targets):
            parts.append(ast.unparse(item))
    return "|".join(parts)


def _py_case(fn, tree_ctx: str, cls: ast.ClassDef | None, path: str, scope: str, source_lines: list[str]) -> TestCase:
    params = tuple(sorted(a.arg for a in fn.args.args + fn.args.kwonlyargs))
    decorators = tuple(sorted(ast.unparse(d) for d in fn.decorator_list))
    context = tree_ctx + ("||" + _class_context(cls) if cls else "") + ("||async" if isinstance(fn, ast.AsyncFunctionDef) else "")
    body = _strip_docstring(copy.deepcopy(fn.body))
    renamer = _Renamer(set(params) | {"self", "cls"})
    norm = [renamer.visit(n) for n in body]
    body_dump = _dump(norm)
    abstr = _Abstract()
    abs_nodes = [abstr.visit(copy.deepcopy(n)) for n in norm]
    end = getattr(fn, "end_lineno", fn.lineno)
    name = f"{cls.name}::{fn.name}" if cls else fn.name
    return TestCase(
        id=f"{path}::{name}", file=path, line=fn.lineno, end_line=end, name=fn.name, language="python",
        params=params, decorators=decorators, context=_h(context), scope=scope,
        body=_h(body_dump), body_abstract=_h(_dump(abs_nodes)), constants=tuple(abstr.constants),
        statements=sum(1 for n in ast.walk(ast.Module(body=body, type_ignores=[])) if isinstance(n, ast.stmt)),
        source="\n".join(source_lines[fn.lineno - 1:end]), node=fn, class_name=cls.name if cls else None,
    )


def scan_python_file(path: Path, root: Path) -> tuple[list[TestCase], ast.Module | None]:
    text = read_text(path)
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        return [], None
    r = rel(path, root)
    scope = str(Path(r).parent)
    lines = text.splitlines()
    ctx = _module_context(tree)
    cases = []
    for item in tree.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test"):
            cases.append(_py_case(item, ctx, None, r, scope, lines))
        elif isinstance(item, ast.ClassDef) and _is_test_class(item):
            for sub in item.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test"):
                    cases.append(_py_case(sub, ctx, item, r, scope, lines))
    return cases, tree


# ==========================================================================
# Java
# ==========================================================================

_JAVA_TOKEN = re.compile(r'''
    (?P<ws>\s+)
  | (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<text>"""(?:.|\n)*?""")
  | (?P<str>"(?:\\.|[^"\\\n])*")
  | (?P<chr>'(?:\\.|[^'\\\n])*')
  | (?P<num>0[xX][0-9a-fA-F_]+[lL]?|\d[\d_]*(?:\.\d+)?(?:[eE][-+]?\d+)?[lLfFdD]?)
  | (?P<id>[A-Za-z_$][\w$]*)
  | (?P<op>>>>=|<<=|>>=|\.\.\.|->|::|\+\+|--|&&|\|\||[=!<>]=|[-+*/%&|^]=|[@{}()\[\];,.<>=!~?:+\-*/%&|^])
''', re.S | re.X)


@dataclass
class Tok:
    kind: str
    value: str
    line: int


def java_tokens(text: str) -> list[Tok]:
    toks, line, pos = [], 1, 0
    while pos < len(text):
        m = _JAVA_TOKEN.match(text, pos)
        if not m:
            pos += 1
            continue
        kind = m.lastgroup
        value = m.group()
        if kind not in ("ws", "comment"):
            if kind in ("text", "str", "chr"):
                kind = "str"
            toks.append(Tok(kind, value, line))
        line += value.count("\n")
        pos = m.end()
    return toks


def _match(toks: list[Tok], i: int, open_: str, close: str) -> int:
    depth = 0
    for j in range(i, len(toks)):
        if toks[j].value == open_:
            depth += 1
        elif toks[j].value == close:
            depth -= 1
            if depth == 0:
                return j
    return len(toks) - 1


def _parse_annotation(toks: list[Tok], i: int) -> tuple[str, str, int]:
    """toks[i] é '@'. Retorna (nome simples, texto completo, índice seguinte)."""
    j = i + 1
    parts = []
    if j < len(toks) and toks[j].kind == "id":
        parts.append(toks[j].value)
        j += 1
        while j + 1 < len(toks) and toks[j].value == "." and toks[j + 1].kind == "id":
            parts += [".", toks[j + 1].value]
            j += 2
    name = "".join(parts).split(".")[-1]
    full = "@" + "".join(parts)
    if j < len(toks) and toks[j].value == "(":
        k = _match(toks, j, "(", ")")
        full += " ".join(t.value for t in toks[j:k + 1])
        j = k + 1
    return name, full, j


_JAVA_KEYWORDS = {
    "return", "new", "throw", "if", "else", "for", "while", "do", "try", "catch", "finally", "switch", "case",
    "break", "continue", "this", "super", "null", "true", "false", "instanceof", "final", "assert", "yield",
}


def normalize_java_body(body: list[Tok]) -> tuple[list[str], list[str], list[str]]:
    """Retorna (tokens normalizados, tokens abstratos, constantes)."""
    names: dict[str, str] = {}
    for idx, t in enumerate(body):
        if t.kind != "id" or t.value in _JAVA_KEYWORDS or idx == 0:
            continue
        prev = body[idx - 1]
        nxt = body[idx + 1] if idx + 1 < len(body) else None
        before_prev = body[idx - 2] if idx >= 2 else None
        if nxt is None or nxt.value not in ("=", ";", ":", ")", ","):
            continue
        is_decl = (prev.kind == "id" and prev.value not in _JAVA_KEYWORDS - {"final"} and (before_prev is None or before_prev.value != ".")) \
            or prev.value in (">", "]")
        if nxt.value in (")", ","):  # parâmetros de lambda/catch: (Exception e)
            is_decl = is_decl and before_prev is not None and before_prev.value in ("(", ",")
        if is_decl and t.value not in names:
            names[t.value] = f"_v{len(names)}"
    norm, abstract, consts = [], [], []
    for idx, t in enumerate(body):
        v = t.value
        if t.kind == "id" and v in names and (idx == 0 or body[idx - 1].value != "."):
            v = names[v]
        norm.append(v)
        if t.kind in ("num", "str"):
            consts.append(t.value)
            abstract.append("§C")
        else:
            abstract.append(v)
    return norm, abstract, consts


def scan_java_file(path: Path, root: Path) -> list[TestCase]:
    text = read_text(path)
    toks = java_tokens(text)
    r = rel(path, root)
    scope = str(Path(r).parent)
    lines = text.splitlines()
    cases: list[TestCase] = []
    # pilha de classes: (nome, índice do '}' de fechamento, anotações, contexto)
    classes: list[dict] = []
    pending: list[tuple[str, str]] = []
    i = 0
    while i < len(toks):
        while classes and i > classes[-1]["end"]:
            classes.pop()
        t = toks[i]
        if t.value == "@" and i + 1 < len(toks) and toks[i + 1].value != "interface":
            name, full, i = _parse_annotation(toks, i)
            pending.append((name, full))
            continue
        if t.kind == "id" and t.value in ("class", "interface", "enum") and i + 1 < len(toks) \
                and (i == 0 or toks[i - 1].value != ".") and toks[i + 1].kind == "id":
            j = i
            while j < len(toks) and toks[j].value != "{":
                j += 1
            end = _match(toks, j, "{", "}")
            classes.append({"name": toks[i + 1].value, "end": end, "annotations": [p[1] for p in pending],
                            "setup": [], "fields": []})
            pending = []
            i = j + 1
            continue
        if pending and t.value in ("{", ";", "="):
            # fim do cabeçalho de método/campo anotado
            names = {p[0] for p in pending}
            if t.value == "{" and _has_paren_before(toks, i):
                end = _match(toks, i, "{", "}")
                method_name = _method_name(toks, i)
                body = toks[i + 1:end]
                if names & TEST_ANNOTATIONS:
                    decorators = tuple(sorted(p[1] for p in pending if p[0] != "DisplayName"))
                    params_end = i - 1
                    while params_end > 0 and toks[params_end].value != ")":
                        params_end -= 1
                    params_start = _match_back(toks, params_end)
                    params = tuple(x.value for x in toks[params_start + 1:params_end])
                    norm, abstract, consts = normalize_java_body(body)
                    cls = classes[-1] if classes else None
                    context = "|".join((cls["annotations"] + cls["setup"] + cls["fields"]) if cls else [])
                    start_line = toks[i].line
                    for p in pending:
                        start_line = min(start_line, _find_line(lines, p[1], start_line))
                    cname = cls["name"] if cls else None
                    cases.append(TestCase(
                        id=f"{r}::{cname + '::' if cname else ''}{method_name}", file=r, line=start_line,
                        end_line=toks[end].line, name=method_name, language="java", params=params,
                        decorators=decorators, context=_h(context), scope=scope,
                        body=_h(" ".join(norm)), body_abstract=_h(" ".join(abstract)), constants=tuple(consts),
                        statements=sum(1 for x in body if x.value == ";"),
                        source="\n".join(lines[start_line - 1:toks[end].line]), node=body, class_name=cname,
                        extra={"annotations": [p[1] for p in pending], "class_annotations": cls["annotations"] if cls else [],
                               "mock_fields": [f for f in (cls["fields"] if cls else []) if f.startswith("mock:")]},
                    ))
                elif names & SETUP_ANNOTATIONS and classes:
                    classes[-1]["setup"].append(method_name + ":" + _h(" ".join(normalize_java_body(body)[0])))
                pending = []
                i = end + 1
                continue
            # campo anotado (@Mock, @Autowired...)
            if classes and t.value in (";", "="):
                field_name = toks[i - 1].value
                type_name = toks[i - 2].value if i >= 2 else "?"
                kind = "mock" if names & {"Mock", "MockBean", "MockitoBean"} else "field"
                classes[-1]["fields"].append(f"{kind}:{type_name}:{field_name}:{','.join(sorted(names))}")
            pending = []
        i += 1
    return cases


def _match_back(toks, close_idx):
    depth = 0
    for j in range(close_idx, -1, -1):
        if toks[j].value == ")":
            depth += 1
        elif toks[j].value == "(":
            depth -= 1
            if depth == 0:
                return j
    return 0


def _has_paren_before(toks, brace_idx):
    j = brace_idx - 1
    while j > 0 and toks[j].value not in (")", ";", "}", "{", "="):
        j -= 1
    return toks[j].value == ")"


def _method_name(toks, brace_idx):
    j = brace_idx - 1
    while j > 0 and toks[j].value != ")":
        j -= 1
    start = _match_back(toks, j)
    return toks[start - 1].value if start > 0 else "?"


def _find_line(lines, annotation_text, default):
    simple = annotation_text.split("(")[0].replace(" ", "")
    for n in range(default - 1, max(default - 15, 0) - 1, -1):
        if n < len(lines) and simple in lines[n].replace(" ", ""):
            default = n + 1
    return default


# ==========================================================================
# JavaScript / TypeScript (Vitest, Jest, Playwright, Cypress)
# ==========================================================================

JS_TEST_FNS = {"it", "test", "specify", "xit", "fit", "xtest"}
JS_DESCRIBE_FNS = {"describe", "xdescribe", "fdescribe", "context", "suite"}
JS_HOOKS = {"beforeEach", "beforeAll", "before", "afterEach", "afterAll", "after"}
JS_MODIFIERS = {"skip", "only", "todo", "concurrent", "fails", "each", "serial", "parallel", "fixme", "slow", "sequential", "failing"}
_REGEX_PREV = set("(,=:[!&|?{};+-*%~^") | {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void",
                                              "throw", "=>", "&&", "||", "??", "==", "===", "!=", "!==", "<=", ">=", "+=", "-=", "*=", "/="}  # sem < e >: `</tag>` em JSX não é regex
_JS_PUNCT = sorted(["===", "!==", "**=", "...", "<<=", ">>=", ">>>", "=>", "==", "!=", "<=", ">=", "&&", "||", "??", "?.", "**",
                    "++", "--", "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "<<"], key=len, reverse=True)
_JS_ID = re.compile(r"[A-Za-z_$][\w$]*")
_JS_NUM = re.compile(r"0[xX][0-9a-fA-F_]+n?|0[bB][01_]+n?|0[oO][0-7_]+n?|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][-+]?\d+)?n?")


def js_tokens(text: str, comments: list | None = None) -> list[Tok]:
    """Analisador léxico JS/TS: strings, template literals, regex e comentários."""
    toks: list[Tok] = []
    i, line, n = 0, 1, len(text)
    while i < n:
        c = text[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c in " \t\r\f\v\ufeff":
            i += 1
            continue
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j == -1 else j
            if comments is not None:
                comments.append((line, text[i + 2:j].strip()))
            i = j
            continue
        if text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            if comments is not None:
                comments.append((line + text.count("\n", i, j), text[i + 2:j - 2].strip()))
            line += text.count("\n", i, j)
            i = j
            continue
        if c in "\"'":
            j = i + 1
            while j < n and text[j] != c and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            toks.append(Tok("str", text[i:j + 1], line))
            i = j + 1
            continue
        if c == "`":
            j, depth = i + 1, 0
            while j < n:
                ch = text[j]
                if ch == "\\":
                    j += 2
                    continue
                if depth == 0 and ch == "`":
                    break
                if ch == "$" and j + 1 < n and text[j + 1] == "{":
                    depth += 1
                    j += 2
                    continue
                if ch == "}" and depth:
                    depth -= 1
                j += 1
            toks.append(Tok("str", text[i:j + 1], line))
            line += text.count("\n", i, j + 1)
            i = j + 1
            continue
        if c == "/" :
            prev = toks[-1].value if toks else "("
            if prev in _REGEX_PREV and not text.startswith("/>", i):
                j, in_class, closed = i + 1, False, False
                while j < n and text[j] != "\n":
                    ch = text[j]
                    if ch == "\\":
                        j += 2
                        continue
                    if ch == "[":
                        in_class = True
                    elif ch == "]":
                        in_class = False
                    elif ch == "/" and not in_class:
                        closed = True
                        break
                    j += 1
                if closed:  # sem a barra final na mesma linha não é regex (ex.: `/>` do JSX)
                    j += 1
                    while j < n and text[j].isalpha():
                        j += 1
                    toks.append(Tok("regex", text[i:j], line))
                    i = j
                    continue
        m = _JS_NUM.match(text, i) if (c.isdigit() or (c == "." and i + 1 < n and text[i + 1].isdigit())) else None
        if m and m.group():
            toks.append(Tok("num", m.group(), line))
            i = m.end()
            continue
        m = _JS_ID.match(text, i)
        if m:
            toks.append(Tok("id", m.group(), line))
            i = m.end()
            continue
        for p in _JS_PUNCT:
            if text.startswith(p, i):
                toks.append(Tok("op", p, line))
                i += len(p)
                break
        else:
            toks.append(Tok("op", c, line))
            i += 1
    return toks


def _match_fwd(toks: list[Tok], i: int) -> int:
    pairs = {"(": ")", "{": "}", "[": "]"}
    open_, close = toks[i].value, pairs[toks[i].value]
    depth = 0
    for j in range(i, len(toks)):
        if toks[j].value == open_:
            depth += 1
        elif toks[j].value == close:
            depth -= 1
            if depth == 0:
                return j
    return len(toks) - 1


def _js_callback(toks: list[Tok], k: int) -> tuple[list[Tok], int, int] | None:
    """A partir de toks[k], reconhece `async? (params) => {…}`, `x => …` ou `function (…) {…}`.
    Retorna (parâmetros, início do corpo, fim do corpo)."""
    n = len(toks)
    if k < n and toks[k].value == "async":
        k += 1
    if k >= n:
        return None
    if toks[k].value == "function":
        k += 1
        if k < n and toks[k].kind == "id":
            k += 1
        if k >= n or toks[k].value != "(":
            return None
        pe = _match_fwd(toks, k)
        params = toks[k + 1:pe]
        b = pe + 1
        while b < n and toks[b].value != "{":
            b += 1
        return (params, b, _match_fwd(toks, b)) if b < n else None
    if toks[k].value == "(":
        pe = _match_fwd(toks, k)
        params = toks[k + 1:pe]
        a = pe + 1
        while a < n and toks[a].value not in ("=>", "{", ";"):  # anotação de retorno em TS
            a += 1
        if a >= n or toks[a].value != "=>":
            return None
    elif toks[k].kind == "id" and k + 1 < n and toks[k + 1].value == "=>":
        params, a = [toks[k]], k + 1
    else:
        return None
    b = a + 1
    if b < n and toks[b].value == "{":
        return params, b, _match_fwd(toks, b)
    # corpo de expressão: até a vírgula/parêntese que fecha a chamada
    depth, e = 0, b
    while e < n:
        v = toks[e].value
        if v in "([{":
            depth += 1
        elif v in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif v == "," and depth == 0:
            break
        e += 1
    return params, b - 1, e


def normalize_js_body(body: list[Tok]) -> tuple[list[str], list[str], list[str]]:
    names: dict[str, str] = {}

    def bind(name: str):
        if name not in names:
            names[name] = f"_v{len(names)}"

    n = len(body)
    for i, t in enumerate(body):
        if t.value in ("const", "let", "var") and i + 1 < n:
            nxt = body[i + 1]
            if nxt.kind == "id":
                bind(nxt.value)
            elif nxt.value in ("{", "["):
                end = _match_fwd(body, i + 1)
                for j in range(i + 2, end):
                    tj = body[j]
                    if tj.kind != "id":
                        continue
                    after = body[j + 1].value if j + 1 < n else ""
                    before = body[j - 1].value
                    if after == ":" and before in ("{", ","):
                        continue  # chave de propriedade
                    if before in ("{", ",", ":", "[", "..."):
                        bind(tj.value)
        elif t.value == "=>" and i > 0:
            prev = body[i - 1]
            if prev.kind == "id":
                bind(prev.value)
            elif prev.value == ")":
                depth, j = 0, i - 1
                while j >= 0:
                    if body[j].value == ")":
                        depth += 1
                    elif body[j].value == "(":
                        depth -= 1
                        if depth == 0:
                            break
                    j -= 1
                for k in range(j + 1, i - 1):
                    if body[k].kind == "id" and body[k - 1].value in ("(", ","):
                        bind(body[k].value)
        elif t.value == "catch" and i + 2 < n and body[i + 1].value == "(" and body[i + 2].kind == "id":
            bind(body[i + 2].value)
    norm, abstract, consts = [], [], []
    for i, t in enumerate(body):
        v = t.value
        if t.kind == "id" and v in names:
            prev = body[i - 1].value if i else ""
            nxt = body[i + 1].value if i + 1 < n else ""
            if prev not in (".", "?.") and not (nxt == ":" and prev in ("{", ",")):
                v = names[v]
        norm.append(v)
        if t.kind in ("num", "str"):
            consts.append(t.value)
            abstract.append("§C")
        else:
            abstract.append(v)
    return norm, abstract, consts


def _js_chain(toks: list[Tok], i: int) -> tuple[list[str], int]:
    names, j = [toks[i].value], i
    while j + 2 < len(toks) and toks[j + 1].value == "." and toks[j + 2].kind == "id":
        names.append(toks[j + 2].value)
        j += 2
    return names, j


def scan_js_file(path: Path, root: Path) -> list[TestCase]:
    text = read_text(path)
    comments: list = []
    toks = js_tokens(text, comments)
    comment_by_line: dict[int, str] = {}
    for ln, c in comments:
        comment_by_line[ln] = (comment_by_line.get(ln, "") + " " + c).strip()
    r = rel(path, root)
    scope = str(Path(r).parent)
    lines = text.splitlines()
    lang = "typescript" if path.suffix in (".ts", ".tsx", ".mts", ".cts") else "javascript"
    cases: list[TestCase] = []
    stack: list[dict] = []  # describes abertos: nome, fim, modificadores, hooks
    file_hooks: list[str] = []
    i, n = 0, len(toks)
    while i < n:
        while stack and i > stack[-1]["end"]:
            stack.pop()
        t = toks[i]
        if t.kind != "id" or (i > 0 and toks[i - 1].value in (".", "?.")):
            i += 1
            continue
        chain, j = _js_chain(toks, i)
        base = chain[0]
        is_describe = base in JS_DESCRIBE_FNS or (base in ("test", "it") and "describe" in chain)
        is_test = base in JS_TEST_FNS and not is_describe
        is_hook = base in JS_HOOKS or (len(chain) > 1 and chain[-1] in JS_HOOKS and base in ("test",))
        if not (is_describe or is_test or is_hook):
            i += 1
            continue
        mods = [c for c in chain[1:] if c in JS_MODIFIERS]
        if base in ("xit", "xdescribe", "xtest"):
            mods.append("skip")
        if base in ("fit", "fdescribe"):
            mods.append("only")
        k = j + 1
        if "each" in mods and k < n:
            if toks[k].value == "(":
                k = _match_fwd(toks, k) + 1
            elif toks[k].kind == "str":
                k += 1
        if k >= n or toks[k].value != "(":
            i += 1
            continue
        call_end = _match_fwd(toks, k)
        if is_hook:
            cb = _js_callback(toks, k + 1)
            if cb:
                h = chain[-1] + ":" + _h(" ".join(normalize_js_body(toks[cb[1] + 1:cb[2]])[0]))
                (stack[-1]["hooks"] if stack else file_hooks).append(h)
                i = cb[2] + 1
            else:
                i += 1
            continue
        a = k + 1
        if a >= n or toks[a].kind != "str":
            # test.skip(cond, "motivo") em tempo de execução, ou chamada de outro tipo
            i += 1
            continue
        title = toks[a].value[1:-1]
        a += 1
        if a < n and toks[a].value == ",":
            a += 1
        if a < n and toks[a].value == "{" and not (a + 1 < n and toks[a + 1].value == "}" and False):
            # objeto de opções do Playwright: test("x", { tag: … }, async () => {})
            maybe_end = _match_fwd(toks, a)
            if maybe_end + 1 < n and toks[maybe_end + 1].value == ",":
                a = maybe_end + 2
        cb = _js_callback(toks, a) if a < call_end else None
        if is_describe:
            if cb:
                stack.append({"name": title, "end": cb[2], "mods": mods, "hooks": []})
                i = cb[1] + 1
            else:
                i = call_end + 1
            continue
        line = toks[i].line
        if cb is None:  # it.todo("x") ou teste sem corpo
            body, params = [], ()
        else:
            params = tuple(x.value for x in cb[0])
            body = toks[cb[1] + 1:cb[2]] if toks[cb[1]].value == "{" else toks[cb[1] + 1:cb[2]]
        names = [d["name"] for d in stack] + [title]
        inherited = sorted({f"describe.{m}" for d in stack for m in d["mods"]})
        decorators = tuple(sorted(f"{base}.{m}" for m in mods)) + tuple(inherited)
        context = "|".join(file_hooks + [h for d in stack for h in d["hooks"]])
        norm, abstract, consts = normalize_js_body(body)
        end_line = toks[call_end].line
        comment = comment_by_line.get(line - 1) or comment_by_line.get(line)
        cases.append(TestCase(
            id=f"{r}::{' > '.join(names)}", file=r, line=line, end_line=end_line, name=title, language=lang,
            params=params, decorators=decorators, context=_h(context), scope=scope,
            body=_h(" ".join(norm)), body_abstract=_h(" ".join(abstract)), constants=tuple(consts),
            statements=len({x.line for x in body}),
            source="\n".join(lines[line - 1:end_line]), node=body, class_name=" > ".join(names[:-1]) or None,
            extra={"modifiers": sorted(set(mods)), "inherited": inherited, "comment": comment, "framework_fn": base},
        ))
        i = call_end + 1
    return cases


# ==========================================================================
# Coleta por módulo
# ==========================================================================

def collect(module_root: Path, report_root: Path | None = None) -> dict:
    """Retorna casos de teste e árvores Python de um módulo."""
    report_root = report_root or module_root
    cases: list[TestCase] = []
    trees: dict[str, ast.Module] = {}
    support_trees: dict[str, ast.Module] = {}
    for f in walk_files(module_root):
        relative = Path(rel(f, module_root))
        if f.suffix == ".py" and (is_python_test_file(relative) or f.name == "conftest.py"):
            found, tree = scan_python_file(f, report_root)
            cases.extend(found)
            if tree is not None:
                (trees if found else support_trees)[rel(f, report_root)] = tree
        elif f.suffix == ".java" and is_java_test_file(relative):
            cases.extend(scan_java_file(f, report_root))
        elif f.suffix in JS_SUFFIXES and is_js_test_file(relative):
            cases.extend(scan_js_file(f, report_root))
    return {"cases": cases, "trees": trees, "support_trees": support_trees}
