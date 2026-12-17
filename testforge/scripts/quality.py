#!/usr/bin/env python3
"""Sinais de qualidade em testes: verde perpétuo, mock que testa a si mesmo,
asserção insuficiente, espera fixa, teste ignorado sem justificativa etc.

Uso:
    python3 quality.py MODULO [--root RAIZ] [--module-name NOME] [--helpers verifica,valida] [--out ARQUIVO]

Cada achado é um SINAL a confirmar (seção 7 da especificação). A ausência
literal de assert não basta: verificadores auxiliares (funções do próprio
projeto que contêm asserções), expectativas de exceção e verificações de
interação contam como verificação.
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from testscan import TestCase, Tok, collect  # noqa: E402
from tf_common import SEVERITY_ORDER, emit, now_iso, rel  # noqa: E402

DEFAULT_HELPER_PREFIXES = ("assert", "verify", "verifica", "valida", "check", "confere", "expect", "should", "must")
MOCK_FACTORIES = {"Mock", "MagicMock", "AsyncMock", "NonCallableMock", "NonCallableMagicMock", "PropertyMock"}
NEUTRAL_CALLS = {
    "len", "str", "int", "float", "bool", "dict", "list", "set", "tuple", "print", "isinstance", "range", "sorted",
    "repr", "type", "getattr", "hasattr", "call", "patch", "object", "sentinel", "ANY", "next", "iter", "any", "all",
}
MUTATING_HTTP = {"post", "put", "patch", "delete"}

SIGNALS = {
    "sem_verificacao": ("média", "O teste executa código mas não verifica resultado observável.",
                        "Pode passar mesmo com a regra quebrada.",
                        "Verificar retorno, estado ou efeito persistido; ou exceção específica."),
    "assercao_constante": ("alta", "A verificação compara constantes ou um valor com ele mesmo.",
                           "Teste sempre verde: não detecta nenhum defeito.",
                           "Substituir por verificação do resultado produzido pelo código da aplicação."),
    "excecao_engolida": ("alta", "Um try/except captura a falha (inclusive AssertionError) e não a propaga.",
                         "Teste sempre verde: erros e asserções falhas são silenciados.",
                         "Remover o try/except; usar pytest.raises/assertThrows com exceção específica."),
    "excecao_sem_garantia": ("média", "A verificação está apenas no bloco except/catch; se a exceção não ocorrer, o teste passa.",
                             "A ausência do erro esperado passa despercebida.",
                             "Usar pytest.raises/assertThrows ou chamar fail() após a ação."),
    "verificacao_inalcancavel": ("alta", "Há verificações que nunca executam (após return, em if False ou laço vazio).",
                                 "O teste não verifica o que aparenta.",
                                 "Tornar a verificação alcançável e confirmar que ela falha com o defeito."),
    "mock_testa_mock": ("alta", "Nenhum código da aplicação é exercitado: as chamadas verificadas são do próprio mock.",
                        "O teste valida a configuração do mock, não o comportamento.",
                        "Chamar o componente real e simular apenas a fronteira necessária."),
    "excecao_generica": ("baixa", "A expectativa aceita qualquer exceção (Exception/RuntimeException/Throwable).",
                         "Um erro diferente do esperado (ex.: TypeError, NullPointerException) também passa.",
                         "Esperar a exceção específica e, se relevante, a mensagem."),
    "espera_fixa": ("média", "O teste pausa por tempo fixo.",
                    "Instabilidade e lentidão; mascara problemas de concorrência.",
                    "Aguardar um resultado observável (polling com prazo, expect com timeout)."),
    "ignorado_sem_justificativa": ("média", "Teste desativado sem motivo registrado.",
                                   "Lacuna de proteção invisível no relatório da CI.",
                                   "Registrar motivo e condição de reativação, ou corrigir e reativar."),
    "teste_focado": ("alta", "Teste marcado com `.only` (ou fit/fdescribe).",
                     "Na execução, os demais testes do arquivo deixam de rodar e a CI pode ficar verde sem eles.",
                     "Remover o `.only`."),
    "ignorado": ("info", "Teste desativado com justificativa.", "Comportamento não protegido enquanto estiver desativado.",
                 "Conferir se a justificativa continua válida."),
    "relogio_nao_controlado": ("baixa", "O teste lê o relógio real.",
                               "Resultado pode variar por data, horário ou fuso.",
                               "Controlar o tempo (freezegun/time-machine, Clock injetado)."),
    "verificacao_apenas_status": ("baixa", "A requisição altera estado, mas o teste verifica apenas o status HTTP.",
                                  "Uma gravação indevida ou ausente pode passar despercebida.",
                                  "Comparar o estado persistido antes e depois da requisição quando o contrato exigir."),
}


def _finding(signal: str, case: TestCase, line: int, detail: str, module: str | None) -> dict:
    sev, evidence, risk, action = SIGNALS[signal]
    return {
        "signal": signal, "module": module, "test": case.id, "file": case.file, "line": line,
        "severity": sev, "evidence": f"{evidence} {detail}".strip(), "risk": risk, "action": action,
        "status": "proposto", "validation": "não executada",
    }


# ==========================================================================
# Python
# ==========================================================================

def _call_name(node: ast.Call) -> str:
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def _root_name(node) -> str | None:
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def _dotted(node) -> str:
    try:
        return ast.unparse(node)
    except Exception:
        return ""


def _contains_assertion(nodes, helpers: set[str], prefixes) -> bool:
    for root in nodes:
        for n in ast.walk(root):
            if isinstance(n, ast.Assert):
                return True
            if isinstance(n, ast.Call):
                name = _call_name(n)
                low = name.lower()
                if low.startswith(prefixes) or name in helpers or name in {"fail", "raises", "warns", "deprecated_call"}:
                    return True
    return False


def _is_fail_call(n) -> bool:
    return isinstance(n, ast.Call) and _call_name(n) == "fail"


def python_helpers(trees: dict[str, ast.Module], prefixes) -> set[str]:
    """Funções auxiliares (fora de testes) que verificam algo: contam como asserção."""
    found: set[str] = set()
    changed = True
    funcs = []
    for tree in trees.values():
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("test"):
                funcs.append(n)
    while changed:  # auxiliares que chamam auxiliares
        changed = False
        for fn in funcs:
            if fn.name not in found and _contains_assertion(fn.body, found, prefixes):
                found.add(fn.name)
                changed = True
    return found


def _same(a, b) -> bool:
    return ast.dump(a) == ast.dump(b)


def _constant_assert(n) -> str | None:
    if isinstance(n, ast.Assert):
        t = n.test
        if isinstance(t, ast.Constant) and t.value:
            return f"`assert {t.value!r}`"
        if isinstance(t, ast.Compare) and len(t.comparators) == 1:
            left, right = t.left, t.comparators[0]
            if isinstance(left, ast.Constant) and isinstance(right, ast.Constant):
                return f"`{ast.unparse(t)}`"
            if _same(left, right) and not isinstance(left, ast.Call):
                return f"`{ast.unparse(t)}`"
    if isinstance(n, ast.Call):
        name = _call_name(n)
        args = n.args
        if name in {"assertTrue", "assertIsNotNone"} and args and isinstance(args[0], ast.Constant) and args[0].value:
            return f"`{ast.unparse(n)}`"
        if name == "assertFalse" and args and isinstance(args[0], ast.Constant) and not args[0].value:
            return f"`{ast.unparse(n)}`"
        if name in {"assertEqual", "assertEquals", "assertIs"} and len(args) >= 2 and (
                (isinstance(args[0], ast.Constant) and isinstance(args[1], ast.Constant) and args[0].value == args[1].value)
                or (_same(args[0], args[1]) and not isinstance(args[0], ast.Call))):
            return f"`{ast.unparse(n)}`"
    return None


def _broad(handler: ast.ExceptHandler) -> bool:
    if handler.type is None:
        return True
    names = [handler.type] if not isinstance(handler.type, ast.Tuple) else list(handler.type.elts)
    return any(_dotted(x).split(".")[-1] in {"Exception", "BaseException", "AssertionError"} for x in names)


def _has_raise(nodes) -> bool:
    return any(isinstance(n, ast.Raise) or _is_fail_call(n) for root in nodes for n in ast.walk(root))


def _unreachable(body: list[ast.stmt], helpers, prefixes) -> str | None:
    for i, stmt in enumerate(body):
        if isinstance(stmt, ast.Return) and _contains_assertion(body[i + 1:], helpers, prefixes):
            return f"verificação após `return` na linha {stmt.lineno}"
        if isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Constant) and not stmt.test.value \
                and _contains_assertion(stmt.body, helpers, prefixes):
            return f"verificação dentro de `if {stmt.test.value!r}` na linha {stmt.lineno}"
        if isinstance(stmt, (ast.For, ast.AsyncFor)) and isinstance(stmt.iter, (ast.List, ast.Tuple, ast.Set)) \
                and not stmt.iter.elts and _contains_assertion(stmt.body, helpers, prefixes):
            return f"verificação em laço sobre coleção vazia na linha {stmt.lineno}"
        for sub in ("body", "orelse", "finalbody"):
            inner = getattr(stmt, sub, None)
            if isinstance(inner, list) and inner and isinstance(inner[0], ast.stmt):
                r = _unreachable(inner, helpers, prefixes)
                if r:
                    return r
    return None


def check_python(case: TestCase, file_tree: ast.Module, helpers: set[str], prefixes, module: str | None) -> list[dict]:
    fn = case.node
    out = []
    body = fn.body
    body_nodes = list(body)

    # Desativado
    for d in fn.decorator_list:
        src = _dotted(d)
        if re.search(r"(mark\.skip|mark\.skipif|mark\.xfail|unittest\.skip|^skip|skipIf|skipUnless|expectedFailure)", src):
            has_reason = isinstance(d, ast.Call) and (
                any(k.arg == "reason" and isinstance(k.value, ast.Constant) and str(k.value.value).strip() for k in d.keywords)
                or ("skipif" not in src.lower() and "skipIf" not in src and "skipUnless" not in src and "xfail" not in src
                    and any(isinstance(a, ast.Constant) and str(a.value).strip() for a in d.args))
                or (("skipIf" in src or "skipUnless" in src) and len(d.args) >= 2 and isinstance(d.args[1], ast.Constant) and str(d.args[1].value).strip()))
            out.append(_finding("ignorado" if has_reason else "ignorado_sem_justificativa", case, d.lineno, f"Decorador: `{src}`.", module))

    has_check = _contains_assertion(body_nodes, helpers, prefixes)

    # Asserção constante
    for n in (x for root in body_nodes for x in ast.walk(root)):
        c = _constant_assert(n)
        if c:
            out.append(_finding("assercao_constante", case, n.lineno, f"Encontrado {c}.", module))
            break

    # try/except
    for n in (x for root in body_nodes for x in ast.walk(root)):
        if not isinstance(n, ast.Try):
            continue
        for h in n.handlers:
            if _broad(h) and not _has_raise(h.body) and not _contains_assertion(h.body, helpers, prefixes):
                out.append(_finding("excecao_engolida", case, h.lineno,
                                    f"`except {_dotted(h.type) if h.type else ''}` na linha {h.lineno} não propaga a falha.", module))
                break
            if _contains_assertion(h.body, helpers, prefixes) and not _contains_assertion(n.body, helpers, prefixes) \
                    and not _has_raise(n.body) and not _has_raise(n.orelse):
                out.append(_finding("excecao_sem_garantia", case, h.lineno,
                                    f"Bloco try na linha {n.lineno} sem `pytest.fail`/`self.fail` após a ação.", module))
                break

    # Inalcançável
    u = _unreachable(body, helpers, prefixes)
    if u:
        out.append(_finding("verificacao_inalcancavel", case, case.line, u.capitalize() + ".", module))

    # Sem verificação (após checar casos piores)
    if not has_check and not any(f["signal"] in {"excecao_engolida", "ignorado", "ignorado_sem_justificativa"} for f in out):
        trivial = all(isinstance(s, (ast.Pass, ast.Expr)) and (isinstance(s, ast.Pass) or isinstance(getattr(s, "value", None), ast.Constant)) for s in body)
        out.append(_finding("sem_verificacao", case, case.line,
                            "Corpo vazio." if trivial else "Nenhum assert, verificador auxiliar, expectativa de exceção ou verificação de interação encontrado.", module))

    # Mock que testa a si mesmo
    mocks = set()
    for n in (x for root in body_nodes for x in ast.walk(root)):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and _call_name(n.value) in MOCK_FACTORIES:
            mocks |= {t.id for t in n.targets if isinstance(t, ast.Name)}
        if isinstance(n, ast.withitem) and isinstance(n.context_expr, ast.Call) and "patch" in _dotted(n.context_expr.func) \
                and isinstance(n.optional_vars, ast.Name):
            mocks.add(n.optional_vars.id)
    if mocks and has_check:
        app_calls = []
        for n in (x for root in body_nodes for x in ast.walk(root)):
            if not isinstance(n, ast.Call):
                continue
            name = _call_name(n)
            root = _root_name(n.func)
            if name in MOCK_FACTORIES or name in NEUTRAL_CALLS or root in mocks or root in {"pytest", "mock", "unittest", "mocker"}:
                continue
            if name.lower().startswith(prefixes) or name in helpers or name.startswith("assert_"):
                continue
            app_calls.append(_dotted(n.func))
        if not app_calls:
            out.append(_finding("mock_testa_mock", case, case.line, f"Mocks: {', '.join(sorted(mocks))}.", module))

    # Exceção genérica, espera fixa, relógio, apenas status
    froze = re.search(r"freeze_time|freezegun|time_machine|travel\(|mock_now|patch\(.+(now|today|time)", ast.unparse(file_tree)) is not None
    mutating, status_only_candidates, other_checks = False, [], False
    for n in (x for root in body_nodes for x in ast.walk(root)):
        if isinstance(n, ast.Call):
            name = _call_name(n)
            dotted = _dotted(n.func)
            if name in {"raises", "assertRaises"} and n.args and _dotted(n.args[0]).split(".")[-1] in {"Exception", "BaseException"}:
                out.append(_finding("excecao_generica", case, n.lineno, f"`{_dotted(n)}`.", module))
            if dotted in {"time.sleep", "sleep", "asyncio.sleep"} and n.args and not (isinstance(n.args[0], ast.Constant) and n.args[0].value == 0) \
                    or name in {"wait_for_timeout", "waitForTimeout"}:
                out.append(_finding("espera_fixa", case, n.lineno, f"`{_dotted(n)}`.", module))
            if not froze and dotted in {"datetime.now", "datetime.utcnow", "date.today", "time.time", "datetime.datetime.now",
                                        "datetime.date.today", "timezone.now"}:
                out.append(_finding("relogio_nao_controlado", case, n.lineno, f"`{dotted}()`.", module))
            if name in MUTATING_HTTP and isinstance(n.func, ast.Attribute) and re.search(r"client|api|app", _dotted(n.func.value), re.I):
                mutating = True
            if name.startswith("assert") and name not in {"assertEqual", "assertEquals"}:
                other_checks = True
            if name in {"assertEqual", "assertEquals"}:
                if any("status" in _dotted(a) for a in n.args):
                    status_only_candidates.append(n)
                else:
                    other_checks = True
        if isinstance(n, ast.Assert):
            if re.search(r"status(_code)?\b", _dotted(n.test)) and not re.search(r"json|content|data|text|count|objects|query", _dotted(n.test)):
                status_only_candidates.append(n)
            else:
                other_checks = True
    if mutating and status_only_candidates and not other_checks:
        out.append(_finding("verificacao_apenas_status", case, status_only_candidates[0].lineno,
                            "Verificação encontrada: `" + _dotted(status_only_candidates[0]).replace("\n", " ") + "`.", module))
    return _dedupe(out)


def _dedupe(findings: list[dict]) -> list[dict]:
    seen, out = set(), []
    for f in findings:
        k = (f["signal"], f["test"])
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out


# ==========================================================================
# Java
# ==========================================================================

JAVA_ASSERT_RE = re.compile(r"^(assert\w*|verify\w*|fail|expect\w*|then|andExpect|should\w*|verifyNoMoreInteractions|verifyNoInteractions)$")
JAVA_STATIC_HELPERS = {
    "when", "thenReturn", "thenThrow", "doReturn", "doThrow", "doNothing", "mock", "spy", "any", "eq", "anyString",
    "anyInt", "anyLong", "times", "never", "atLeast", "argThat", "given", "willReturn", "status", "jsonPath", "content",
    "of", "asList", "valueOf", "format", "assertThat", "isEqualTo", "isTrue", "isFalse", "contains", "hasSize",
    "isInstanceOf", "isEmpty", "isNotNull", "isNull", "println", "equals", "hashCode", "toString", "class",
}
JAVA_SAFE_RECEIVERS = {"Mockito", "Assertions", "Assert", "List", "Map", "Set", "Optional", "String", "Arrays", "Collections",
                       "Objects", "System", "Integer", "Long", "BDDMockito", "MockMvcResultMatchers", "Thread", "LocalDate",
                       "LocalDateTime", "Instant", "Duration", "UUID", "BigDecimal", "Stream", "IntStream"}


def _calls(body: list[Tok]) -> list[tuple[str | None, str, int]]:
    """(receptor, método, índice) para cada chamada `x.m(` ou `m(`."""
    out = []
    for i, t in enumerate(body):
        if t.kind == "id" and i + 1 < len(body) and body[i + 1].value == "(":
            recv = None
            if i >= 2 and body[i - 1].value == ".":
                recv = body[i - 2].value if body[i - 2].kind == "id" else ")"
            elif i >= 1 and body[i - 1].value == "new":
                recv = "new"
            out.append((recv, t.value, i))
    return out


def _brace_block(body: list[Tok], start: int) -> tuple[int, int]:
    depth = 0
    for j in range(start, len(body)):
        if body[j].value == "{":
            depth += 1
        elif body[j].value == "}":
            depth -= 1
            if depth == 0:
                return start, j
    return start, len(body) - 1


def java_helpers(cases_by_file: dict[str, list[TestCase]], sources: dict[str, list[Tok]]) -> set[str]:
    """Métodos não anotados como teste que contêm asserções."""
    helpers = set()
    for path, toks in sources.items():
        test_names = {c.name for c in cases_by_file.get(path, [])}
        for i, t in enumerate(toks):
            if t.kind == "id" and i + 1 < len(toks) and toks[i + 1].value == "(" and t.value not in test_names:
                # declaração de método: id ( ... ) [throws ...] {
                depth, j = 0, i + 1
                while j < len(toks):
                    if toks[j].value == "(":
                        depth += 1
                    elif toks[j].value == ")":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                k = j + 1
                while k < len(toks) and toks[k].value not in ("{", ";", ")", "(", "."):
                    k += 1
                if k < len(toks) and toks[k].value == "{" and i >= 1 and toks[i - 1].kind == "id" and toks[i - 1].value not in ("new", "return"):
                    s, e = _brace_block(toks, k)
                    if any(JAVA_ASSERT_RE.match(x.value) and x.kind == "id" for x in toks[s:e]):
                        helpers.add(t.value)
    return helpers


def check_java(case: TestCase, helpers: set[str], module: str | None) -> list[dict]:
    body: list[Tok] = case.node
    out = []
    ann = case.extra.get("annotations", [])
    for a in ann:
        if re.match(r"@(Disabled|Ignore)\b", a):
            has_reason = bool(re.search(r"\(\s*\"[^\"]+", a))
            out.append(_finding("ignorado" if has_reason else "ignorado_sem_justificativa", case, case.line, f"Anotação `{a}`.", module))
    calls = _calls(body)
    names = [m for _, m, _ in calls]
    has_check = any(JAVA_ASSERT_RE.match(m) or m in helpers for m in names)
    text = " ".join(t.value for t in body)

    m = re.search(r"\b(assertTrue \( true \)|assertFalse \( false \)|assertEquals \( (\S+) , \2 \)|assertNotNull \( new )", text)
    if m:
        out.append(_finding("assercao_constante", case, case.line, f"Encontrado `{m.group(1).replace(' ', '')}`.", module))

    # try/catch
    for i, t in enumerate(body):
        if t.value != "try" or i + 1 >= len(body) or body[i + 1].value not in ("{", "("):
            continue
        k = i + 1
        if body[k].value == "(":  # try-with-resources
            depth = 0
            while k < len(body):
                depth += body[k].value == "("
                depth -= body[k].value == ")"
                if depth == 0:
                    break
                k += 1
            k += 1
        ts, te = _brace_block(body, k)
        try_has_check = any(JAVA_ASSERT_RE.match(x.value) or x.value in helpers for x in body[ts:te] if x.kind == "id")
        try_has_fail = any(x.value == "fail" for x in body[ts:te])
        j = te + 1
        while j < len(body) and body[j].value == "catch":
            p = j + 1
            pe = p
            while pe < len(body) and body[pe].value != ")":
                pe += 1
            caught = " ".join(x.value for x in body[p + 1:pe])
            cs, ce = _brace_block(body, pe + 1)
            catch_tokens = body[cs + 1:ce]
            catch_check = any(JAVA_ASSERT_RE.match(x.value) or x.value in helpers for x in catch_tokens if x.kind == "id")
            catch_throw = any(x.value in ("throw", "fail") for x in catch_tokens)
            broad = re.search(r"\b(Exception|Throwable|AssertionError|RuntimeException|Error)\b", caught)
            if broad and not catch_check and not catch_throw:
                out.append(_finding("excecao_engolida", case, body[j].line, f"`catch ({caught})` na linha {body[j].line} não propaga a falha.", module))
            elif catch_check and not try_has_check and not try_has_fail:
                out.append(_finding("excecao_sem_garantia", case, body[j].line, "Bloco try sem `fail()` após a ação.", module))
            j = ce + 1

    if not has_check and not any(f["signal"] in {"excecao_engolida", "ignorado", "ignorado_sem_justificativa"} for f in out):
        out.append(_finding("sem_verificacao", case, case.line,
                            "Nenhum assert*/verify/assertThrows/andExpect ou verificador auxiliar encontrado.", module))

    # Mock que testa a si mesmo
    mocks = {f.split(":")[2] for f in case.extra.get("mock_fields", [])}
    for i, t in enumerate(body):
        if t.kind == "id" and i + 2 < len(body) and body[i + 1].value == "=" and body[i + 2].value in ("mock", "Mockito"):
            mocks.add(t.value)
    if mocks and has_check:
        app = [(r, m) for r, m, _ in calls
               if not (JAVA_ASSERT_RE.match(m) or m in helpers or m in JAVA_STATIC_HELPERS or r in mocks or r in JAVA_SAFE_RECEIVERS
                       or (r is None and m in JAVA_STATIC_HELPERS) or r == ")")]
        if not app:
            out.append(_finding("mock_testa_mock", case, case.line, f"Mocks: {', '.join(sorted(mocks))}.", module))

    for r, mname, idx in calls:
        if mname == "assertThrows" and idx + 2 < len(body) and body[idx + 2].value in ("Exception", "Throwable", "RuntimeException"):
            out.append(_finding("excecao_generica", case, body[idx].line, f"`assertThrows({body[idx + 2].value}.class, ...)`.", module))
        if (r == "Thread" and mname == "sleep") or (r == "TimeUnit" and mname == "sleep"):
            out.append(_finding("espera_fixa", case, body[idx].line, "`Thread.sleep(...)`.", module))
        if mname in ("now",) and r in ("LocalDate", "LocalDateTime", "Instant", "ZonedDateTime", "OffsetDateTime") \
                and not (idx + 2 < len(body) and body[idx + 2].kind == "id" and body[idx + 2].value.lower().startswith("clock")):
            out.append(_finding("relogio_nao_controlado", case, body[idx].line, f"`{r}.now()` sem Clock.", module))

    if re.search(r"perform \( (post|put|patch|delete) \(", text):
        expects = re.findall(r"andExpect \( (\w+)", text)
        others = [m for _, m, _ in calls if JAVA_ASSERT_RE.match(m) and m not in ("andExpect",)]
        if expects and all(e == "status" for e in expects) and not others:
            out.append(_finding("verificacao_apenas_status", case, case.line, "Apenas `andExpect(status()...)`.", module))
    return _dedupe(out)


# ==========================================================================
# JavaScript / TypeScript (Vitest, Jest, Playwright, Cypress)
# ==========================================================================

JS_CHECK_NAMES = {"expect", "assert", "should", "and", "expectTypeOf", "assertType"}
JS_SAFE_RECEIVERS = {"vi", "jest", "expect", "Math", "JSON", "Object", "Array", "Promise", "console", "Number", "String",
                     "Boolean", "Date", "Symbol", "Reflect", "Error", "Set", "Map", "RegExp", "Intl", "URL", "test", "it"}
JS_NEUTRAL_CALLS = {"require", "String", "Number", "Boolean", "Array", "Object", "Promise", "Symbol", "parseInt", "parseFloat",
                    "describe", "it", "test", "beforeEach", "afterEach", "act", "waitFor", "async", "function", "if", "for",
                    "while", "switch", "catch", "return", "typeof", "await"}
JS_FAKE_CLOCK = re.compile(r"\b(useFakeTimers|setSystemTime|mockdate|MockDate|page\.clock|cy\.clock|clock\.install)\b")


def js_helpers(sources: dict[str, list[Tok]], prefixes) -> set[str]:
    """Funções declaradas nos arquivos de teste que contêm expect/assert."""
    helpers = set()
    for toks in sources.values():
        n = len(toks)
        for i, t in enumerate(toks):
            name = None
            if t.value == "function" and i + 1 < n and toks[i + 1].kind == "id":
                name, k = toks[i + 1].value, i + 2
            elif t.value in ("const", "let") and i + 3 < n and toks[i + 1].kind == "id" and toks[i + 2].value == "=":
                name, k = toks[i + 1].value, i + 3
            else:
                continue
            while k < n and toks[k].value not in ("{", ";"):
                k += 1
            if k < n and toks[k].value == "{":
                s, e = _brace_block(toks, k)
                if any(x.kind == "id" and (x.value in JS_CHECK_NAMES or x.value.lower().startswith(prefixes)) for x in toks[s:e]):
                    helpers.add(name)
    return helpers


def _js_args(body: list[Tok], open_idx: int) -> tuple[list[Tok], int]:
    depth = 0
    for j in range(open_idx, len(body)):
        v = body[j].value
        if v in "([{":
            depth += 1
        elif v in ")]}":
            depth -= 1
            if depth == 0:
                return body[open_idx + 1:j], j
    return body[open_idx + 1:], len(body) - 1


def check_js(case: TestCase, helpers: set[str], prefixes, file_text: str, module: str | None) -> list[dict]:
    body: list[Tok] = case.node
    out = []
    mods = set(case.extra.get("modifiers", []))
    inherited = set(case.extra.get("inherited", []))
    fn = case.extra.get("framework_fn")
    if "only" in mods or "describe.only" in inherited:
        out.append(_finding("teste_focado", case, case.line, f"`{fn}.only` / describe focado.", module))
    if mods & {"skip", "todo", "fixme"} or inherited & {"describe.skip", "describe.todo", "describe.fixme"}:
        reason = case.extra.get("comment")
        out.append(_finding("ignorado" if reason else "ignorado_sem_justificativa", case, case.line,
                            f"Desativado ({', '.join(sorted(mods | inherited))})" + (f": {reason}" if reason else " sem comentário de motivo."),
                            module))
        return _dedupe(out)
    if not body:
        return _dedupe(out)
    calls = _calls(body)
    names = [m for _, m, _ in calls]

    def is_check(name: str) -> bool:
        return name in JS_CHECK_NAMES or name in helpers or name.lower().startswith(prefixes)

    has_check = any(is_check(m) for m in names) or any(t.value == "should" for t in body)

    # expect(<constante>) / expect(x).toBe(x)
    for r, m, idx in calls:
        if m != "expect" or r not in (None,):
            continue
        args, close = _js_args(body, idx + 1)
        if len(args) == 1 and (args[0].kind in ("num", "str") or args[0].value in ("true", "false", "null", "undefined")):
            out.append(_finding("assercao_constante", case, body[idx].line, f"`expect({args[0].value})` verifica uma constante.", module))
            continue
        if close + 3 < len(body) and body[close + 1].value == "." and body[close + 2].kind == "id" and body[close + 3].value == "(":
            margs, _ = _js_args(body, close + 3)
            if args and [t.value for t in margs] == [t.value for t in args] and body[close + 2].value in ("toBe", "toEqual", "toStrictEqual"):
                out.append(_finding("assercao_constante", case, body[idx].line,
                                    f"`expect({' '.join(t.value for t in args)}).{body[close + 2].value}(...)` compara o valor com ele mesmo.", module))

    # try/catch
    for i, t in enumerate(body):
        if t.value != "try" or i + 1 >= len(body) or body[i + 1].value != "{":
            continue
        ts, te = _brace_block(body, i + 1)
        try_check = any(x.kind == "id" and is_check(x.value) for x in body[ts:te])
        try_fail = any(x.value in ("fail", "throw") for x in body[ts:te]) or "expect . assertions" in " ".join(x.value for x in body) \
            or "expect . hasAssertions" in " ".join(x.value for x in body)
        j = te + 1
        if j < len(body) and body[j].value == "catch":
            k = j + 1
            if k < len(body) and body[k].value == "(":
                _, k = _js_args(body, k)
                k += 1
            cs, ce = _brace_block(body, k)
            ctoks = body[cs + 1:ce]
            catch_check = any(x.kind == "id" and is_check(x.value) for x in ctoks)
            catch_throw = any(x.value in ("throw", "fail") for x in ctoks)
            if not catch_check and not catch_throw:
                out.append(_finding("excecao_engolida", case, body[j].line, f"`catch` na linha {body[j].line} não propaga a falha.", module))
            elif catch_check and not try_check and not try_fail:
                out.append(_finding("excecao_sem_garantia", case, body[j].line,
                                    "A verificação só ocorre no catch: sem `expect.assertions(n)` nem `rejects`/`toThrow`.", module))

    if not has_check and not any(f["signal"] == "excecao_engolida" for f in out):
        out.append(_finding("sem_verificacao", case, case.line, "Nenhum expect/assert/should ou verificador auxiliar encontrado.", module))

    # mock que testa mock
    mocks = set()
    for i, t in enumerate(body):
        if t.kind == "id" and i + 4 < len(body) and body[i + 1].value == "=" and body[i + 2].value in ("vi", "jest") \
                and body[i + 3].value == "." and body[i + 4].value == "fn":
            mocks.add(t.value)
    if mocks and has_check:
        app = [(r, m) for r, m, _ in calls
               if not (is_check(m) or m in mocks or r in mocks or r in JS_SAFE_RECEIVERS or r == ")" or m in JS_NEUTRAL_CALLS
                       or m.startswith(("toHave", "toBe", "toEqual", "toMatch", "toContain", "toThrow", "mock")))]
        if not app:
            out.append(_finding("mock_testa_mock", case, case.line, f"Apenas mocks são chamados: {', '.join(sorted(mocks))}.", module))

    fake_clock = bool(JS_FAKE_CLOCK.search(file_text))
    for r, m, idx in calls:
        nxt = body[idx + 2].value if idx + 2 < len(body) else ""
        if m in ("toThrow", "toThrowError") and nxt == ")":
            out.append(_finding("excecao_generica", case, body[idx].line, f"`.{m}()` sem tipo nem mensagem aceita qualquer erro.", module))
        if m == "waitForTimeout" or (r == "cy" and m == "wait" and body[idx + 2].kind == "num") or m in ("sleep", "delay") \
                or (m == "setTimeout" and not fake_clock and any(x.value == "Promise" for x in body[max(0, idx - 8):idx])):
            out.append(_finding("espera_fixa", case, body[idx].line, f"`{m}(...)`.", module))
        if not fake_clock and ((r == "Date" and m == "now") or (r == "new" and m == "Date" and nxt == ")")):
            out.append(_finding("relogio_nao_controlado", case, body[idx].line,
                                "`Date.now()`/`new Date()` sem `vi.useFakeTimers`/`setSystemTime`.", module))

    text = " ".join(t.value for t in body)
    if re.search(r"\. (post|put|patch|delete) \(", text) or re.search(r"method : ['\"](POST|PUT|PATCH|DELETE)['\"]", text):
        exp_args = []
        for r, m, idx in calls:
            if m == "expect" and r is None:
                args, close = _js_args(body, idx + 1)
                matcher = body[close + 2].value if close + 2 < len(body) else ""
                exp_args.append((" ".join(t.value for t in args), matcher))
        if exp_args and all(re.search(r"\b(status|statusCode|ok)\b", a) or mt == "toHaveStatus" for a, mt in exp_args):
            out.append(_finding("verificacao_apenas_status", case, case.line, "Apenas o status da resposta é verificado.", module))
    return _dedupe(out)


# ==========================================================================


def audit_quality(module_dir: Path, root: Path, module_name: str | None, prefixes=DEFAULT_HELPER_PREFIXES) -> dict:
    from testscan import java_tokens
    from tf_common import read_text

    data = collect(module_dir, root)
    cases: list[TestCase] = data["cases"]
    all_trees = {**data["trees"], **data["support_trees"]}
    py_helpers = python_helpers(all_trees, prefixes)
    java_files = {c.file for c in cases if c.language == "java"}
    sources = {f: java_tokens(read_text(root / f)) for f in java_files}
    by_file: dict[str, list[TestCase]] = {}
    for c in cases:
        by_file.setdefault(c.file, []).append(c)
    j_helpers = java_helpers(by_file, sources)
    from testscan import js_tokens
    js_files = {c.file for c in cases if c.language in ("typescript", "javascript")}
    js_text = {f: read_text(root / f) for f in js_files}
    s_helpers = js_helpers({f: js_tokens(t) for f, t in js_text.items()}, prefixes)

    findings = []
    for c in cases:
        if c.language == "python":
            findings += check_python(c, data["trees"].get(c.file), py_helpers, prefixes, module_name)
        elif c.language == "java":
            findings += check_java(c, j_helpers, module_name)
        else:
            findings += check_js(c, s_helpers, prefixes, js_text.get(c.file, ""), module_name)
    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["file"], f["line"]))
    for n, f in enumerate(findings, 1):
        f["id"] = f"QA-{n:03d}"
    return {
        "generated_at": now_iso(),
        "module": module_name,
        "tests_analyzed": len(cases),
        "helpers_recognized": sorted(py_helpers | j_helpers | s_helpers),
        "findings": findings,
        "summary": {s: sum(1 for f in findings if f["signal"] == s) for s in SIGNALS if any(f["signal"] == s for f in findings)},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module")
    ap.add_argument("--root")
    ap.add_argument("--module-name")
    ap.add_argument("--helpers", help="prefixos adicionais de verificadores auxiliares, separados por vírgula")
    ap.add_argument("--out")
    args = ap.parse_args()
    module = Path(args.module).resolve()
    root = Path(args.root).resolve() if args.root else module
    prefixes = DEFAULT_HELPER_PREFIXES + tuple(p.strip().lower() for p in (args.helpers or "").split(",") if p.strip())
    emit(audit_quality(module, root, args.module_name or rel(module, root), prefixes), args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
