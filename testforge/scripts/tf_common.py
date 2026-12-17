"""Utilitários compartilhados pelos scripts do TestForge.

Somente biblioteca padrão: os scripts precisam rodar em qualquer projeto sem
instalar dependências. PyYAML é usado quando disponível; caso contrário, um
leitor do subconjunto de YAML usado em testforge.yml assume o lugar.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Iterable, Iterator

IGNORED_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", ".tox", ".nox",
    "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", "target",
    "build", "dist", ".gradle", ".idea", ".vscode", "site-packages", ".next",
    "htmlcov", ".eggs", "out", "bin", "obj", "playwright-report",
    "test-results", ".mutmut-cache", "mutants",
}

SEVERITY_ORDER = {"alta": 0, "média": 1, "baixa": 2, "info": 3}


def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def walk_files(root: Path, extra_ignored: Iterable[str] = ()) -> Iterator[Path]:
    """Percorre arquivos ignorando dependências, ambientes virtuais e saídas de build."""
    ignored = IGNORED_DIRS | set(extra_ignored)
    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in ignored
            and not d.endswith(".egg-info")
            and not (Path(dirpath, d, "pyvenv.cfg")).exists()
        )
        for name in sorted(filenames):
            yield Path(dirpath, name)


def rel(path: Path, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix() or "."
    except ValueError:
        return Path(path).as_posix()


def read_text(path: Path, limit: int = 2_000_000) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


# --------------------------------------------------------------------------
# Classificação de arquivos de teste
# --------------------------------------------------------------------------

def is_python_test_file(path: Path) -> bool:
    if path.suffix != ".py":
        return False
    name = path.name
    if name.startswith("test_") or name.endswith("_test.py") or name == "tests.py":
        return True
    parts = set(path.parts[:-1])
    return bool(parts & {"tests", "test"}) and name not in {"__init__.py"}


def is_python_test_support(path: Path) -> bool:
    return path.name == "conftest.py" or (is_python_test_file(path) and not (
        path.name.startswith("test_") or path.name.endswith("_test.py") or path.name == "tests.py"))


def is_java_test_file(path: Path) -> bool:
    if path.suffix not in {".java", ".kt"}:
        return False
    posix = path.as_posix()
    if "/src/test/" in posix or posix.startswith("src/test/"):
        return True
    return bool(re.search(r"(Test|Tests|IT|TestCase)\.(java|kt)$", path.name))


def is_js_test_file(path: Path) -> bool:
    return bool(re.search(r"\.(spec|test|cy)\.(t|j)sx?$", path.name))


# --------------------------------------------------------------------------
# Git
# --------------------------------------------------------------------------

def git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip()


def git_info(root: Path) -> dict[str, Any]:
    top = git(root, "rev-parse", "--show-toplevel")
    if top is None:
        return {"available": False}
    status = git(root, "status", "--porcelain") or ""
    return {
        "available": True,
        "toplevel": top,
        "revision": git(root, "rev-parse", "HEAD"),
        "branch": git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "local_changes": [line for line in status.splitlines() if line.strip()],
    }


# --------------------------------------------------------------------------
# Integridade (auditoria somente leitura)
# --------------------------------------------------------------------------

def snapshot(root: Path, exclude: Iterable[Path] = ()) -> dict[str, str]:
    """Hash de cada arquivo. Com git, considera os arquivos versionados e os não ignorados."""
    root = Path(root).resolve()
    excluded = [Path(p).resolve() for p in exclude]
    files: list[Path]
    listed = git(root, "ls-files", "-co", "--exclude-standard", "-z")
    if listed is not None:
        files = [root / p for p in listed.split("\0") if p]
    else:
        files = list(walk_files(root))
    result: dict[str, str] = {}
    for f in files:
        fr = f.resolve()
        if any(fr == e or e in fr.parents for e in excluded):
            continue
        if not f.is_file():
            continue
        h = hashlib.sha256()
        try:
            with open(f, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
        except OSError:
            continue
        result[rel(f, root)] = h.hexdigest()
    return result


def diff_snapshots(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    return {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "modified": sorted(k for k in before.keys() & after.keys() if before[k] != after[k]),
    }


# --------------------------------------------------------------------------
# Saída
# --------------------------------------------------------------------------

def emit(data: Any, out: str | None = None) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n", encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")


def load_json(path: str | Path) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------
# YAML (subconjunto)
# --------------------------------------------------------------------------

class YamlError(ValueError):
    pass


def load_yaml(path: Path) -> Any:
    text = read_text(path)
    try:
        import yaml  # type: ignore

        return yaml.safe_load(text)
    except ImportError:
        return parse_yaml_subset(text)
    except Exception as exc:  # erro de sintaxe do PyYAML
        raise YamlError(str(exc)) from exc


def _strip_comment(line: str) -> str:
    out, quote = [], None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _split_inline(text: str) -> list[str]:
    parts, depth, quote, cur = [], 0, None, []
    for ch in text:
        if quote:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
            continue
        cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur).strip())
    return parts


def _scalar(text: str) -> Any:
    t = text.strip()
    if t == "":
        return None
    if len(t) >= 2 and t[0] in "\"'" and t[-1] == t[0]:
        return t[1:-1]
    if t.startswith("[") and t.endswith("]"):
        return [_scalar(p) for p in _split_inline(t[1:-1])]
    if t.startswith("{") and t.endswith("}"):
        result = {}
        for p in _split_inline(t[1:-1]):
            k, _, v = p.partition(":")
            result[_scalar(k)] = _scalar(v)
        return result
    low = t.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in {"null", "~"}:
        return None
    if re.fullmatch(r"[-+]?\d+", t):
        return int(t)
    if re.fullmatch(r"[-+]?\d*\.\d+", t):
        return float(t)
    return t


_KEY_RE = re.compile(r"^((?:\"[^\"]*\"|'[^']*'|[^:#\"'][^:]*?)):(?:\s+(.*))?$")


def parse_yaml_subset(text: str) -> Any:
    lines = []
    for n, raw in enumerate(text.splitlines(), 1):
        if "\t" in raw[: len(raw) - len(raw.lstrip())]:
            raise YamlError(f"linha {n}: use espaços, não tabulação, na indentação")
        stripped = _strip_comment(raw)
        if not stripped.strip() or stripped.strip() in {"---", "..."}:
            continue
        lines.append([len(stripped) - len(stripped.lstrip()), stripped.strip(), n])
    if not lines:
        return None
    value, i = _parse_block(lines, 0, lines[0][0])
    if i != len(lines):
        raise YamlError(f"linha {lines[i][2]}: indentação inesperada")
    return value


def _parse_block(lines, i, indent):
    if lines[i][1].startswith("- ") or lines[i][1] == "-":
        return _parse_list(lines, i, indent)
    return _parse_map(lines, i, indent)


def _parse_map(lines, i, indent):
    result: dict[str, Any] = {}
    while i < len(lines):
        ind, text, n = lines[i]
        if ind < indent:
            break
        if ind > indent:
            raise YamlError(f"linha {n}: indentação inesperada")
        if text.startswith("- ") or text == "-":
            break
        m = _KEY_RE.match(text)
        if not m:
            raise YamlError(f"linha {n}: esperado 'chave: valor', encontrado '{text}'")
        key = _scalar(m.group(1))
        if key in result:
            raise YamlError(f"linha {n}: chave duplicada '{key}'")
        rest = m.group(2)
        i += 1
        if rest not in (None, ""):
            result[key] = _scalar(rest)
            continue
        if i < len(lines) and (
            lines[i][0] > indent
            or (lines[i][0] == indent and (lines[i][1].startswith("- ") or lines[i][1] == "-"))
        ):
            result[key], i = _parse_block(lines, i, lines[i][0])
        else:
            result[key] = None
    return result, i


def _parse_list(lines, i, indent):
    result: list[Any] = []
    while i < len(lines):
        ind, text, n = lines[i]
        if ind < indent:
            break
        if ind > indent:
            raise YamlError(f"linha {n}: indentação inesperada")
        if not (text.startswith("- ") or text == "-"):
            break
        item = text[1:].strip()
        if not item:
            i += 1
            if i < len(lines) and lines[i][0] > indent:
                value, i = _parse_block(lines, i, lines[i][0])
            else:
                value = None
            result.append(value)
        elif _KEY_RE.match(item) and not item.startswith(("[", "{", "\"", "'")):
            offset = indent + (len(text) - len(text[1:].lstrip()))
            lines[i] = [offset, item, n]
            value, i = _parse_map(lines, i, offset)
            result.append(value)
        else:
            result.append(_scalar(item))
            i += 1
    return result, i


def find_config(root: Path) -> Path | None:
    for name in ("testforge.yml", "testforge.yaml", ".testforge.yml", ".testforge.yaml"):
        candidate = Path(root) / name
        if candidate.is_file():
            return candidate
    return None
