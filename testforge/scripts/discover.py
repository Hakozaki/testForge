#!/usr/bin/env python3
"""Inventário de módulos, ferramentas de teste e comandos a partir de evidências.

Uso:
    python3 discover.py [RAIZ] [--format json|markdown] [--out ARQUIVO]

Examina manifestos, versões, dependências, comandos de CI e os testes reais de
cada diretório. Um arquivo de build isolado não determina o framework: cada
conclusão traz as evidências e a confiança (alta = declarado e observado no
código; média = só uma das fontes; baixa = indício fraco). Nada é instalado ou
executado.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tf_common import (  # noqa: E402
    emit, find_config, git_info, is_java_test_file, is_js_test_file,
    is_python_test_file, now_iso, read_text, rel, walk_files,
)

JAVA_MANIFESTS = ("pom.xml", "build.gradle", "build.gradle.kts")
PY_MANIFESTS = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile", "manage.py")
JS_MANIFESTS = ("package.json",)
CI_FILES = (".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml", "bitbucket-pipelines.yml", ".drone.yml")
CI_CMD_RE = re.compile(
    r"(pytest|python3? -m pytest|manage\.py test|\./mvnw|\bmvn\b|\./gradlew|\bgradle\b|"
    r"npm (run )?test|npx playwright|npx cypress|yarn test|pnpm test|\btox\b|\bnox\b|make test|"
    r"coverage run|mutmut|pitest|stryker)"
)


def _is_py_requirements(name: str) -> bool:
    return bool(re.fullmatch(r"requirements([-_.][\w.-]+)?\.(txt|in)", name))


def _manifest_kind(path: Path) -> str | None:
    n = path.name
    if n in JAVA_MANIFESTS:
        return "java"
    if n in PY_MANIFESTS or _is_py_requirements(n):
        return "python"
    if n in JS_MANIFESTS:
        return "js"
    return None


class Evidence:
    def __init__(self):
        self.items: dict[str, list[str]] = {}

    def add(self, key: str, what: str):
        lst = self.items.setdefault(key, [])
        if what not in lst and len(lst) < 8:
            lst.append(what)

    def has(self, key: str) -> bool:
        return key in self.items


def _confidence(declared: bool, observed: bool) -> str:
    if declared and observed:
        return "alta"
    if declared or observed:
        return "média"
    return "baixa"


# --------------------------------------------------------------------------


def find_candidates(root: Path) -> dict[Path, set[str]]:
    candidates: dict[Path, set[str]] = {}
    for f in walk_files(root):
        kind = _manifest_kind(f)
        if kind:
            candidates.setdefault(f.parent, set()).add(kind)
        elif f.parent.name == "requirements" and f.suffix in {".txt", ".in"}:
            candidates.setdefault(f.parent.parent, set()).add("python")
    if not candidates:
        candidates[root] = set()
    return candidates


def owner(path: Path, candidates: list[Path]) -> Path | None:
    best = None
    for c in candidates:
        if c == path.parent or c in path.parents:
            if best is None or len(c.parts) > len(best.parts):
                best = c
    return best


def _wrapper(module: Path, root: Path, name: str) -> str | None:
    cur = module
    while True:
        if (cur / name).is_file():
            return rel(cur / name, root)
        if cur == root or root not in cur.parents:
            return None
        cur = cur.parent


def _wrapper_cmd(module: Path, root: Path, wrapper: str) -> str:
    import os
    path = os.path.relpath(root / wrapper, module)
    return path if "/" in path else f"./{path}"


def analyze_java(module: Path, root: Path, files: list[Path]) -> dict:
    ev = Evidence()
    build_texts = []
    tool = None
    for name in JAVA_MANIFESTS:
        p = module / name
        if p.is_file():
            build_texts.append((name, read_text(p)))
    names = [n for n, _ in build_texts]
    if "pom.xml" in names:
        tool = "maven"
    if any(n.startswith("build.gradle") for n in names):
        tool = "gradle" if tool is None else "conflito"
    build = "\n".join(t for _, t in build_texts)

    declared = {
        "junit5": bool(re.search(r"junit-jupiter|org\.junit\.jupiter|junit-bom", build)),
        "junit4": bool(re.search(r"<artifactId>junit</artifactId>|junit:junit", build)),
        "testng": "testng" in build,
        "mockito": "mockito" in build,
        "assertj": "assertj" in build,
        "jacoco": "jacoco" in build,
        "pitest": "pitest" in build,
        "testcontainers": "testcontainers" in build,
        "rest-assured": "rest-assured" in build,
        "spring-boot": bool(re.search(r"spring-boot", build)),
        "quarkus": "io.quarkus" in build,
        "micronaut": "io.micronaut" in build,
    }
    observed = {k: False for k in declared}
    test_files = [f for f in files if is_java_test_file(Path(rel(f, module)))]
    for f in files:
        if f.suffix not in {".java", ".kt"}:
            continue
        text = read_text(f, 200_000)
        r = rel(f, root)
        is_test = f in test_files
        checks = {
            "junit5": r"import (static )?org\.junit\.jupiter",
            "junit4": r"import (static )?org\.junit\.(Test|Assert|Before)\b",
            "testng": r"import org\.testng",
            "mockito": r"import (static )?org\.mockito",
            "assertj": r"import (static )?org\.assertj",
            "testcontainers": r"import org\.testcontainers",
            "rest-assured": r"io\.restassured",
            "spring-boot": r"import org\.springframework\.boot|@SpringBootApplication|@SpringBootTest|@WebMvcTest",
            "quarkus": r"import io\.quarkus",
            "micronaut": r"import io\.micronaut",
        }
        for key, pattern in checks.items():
            if re.search(pattern, text):
                observed[key] = True
                ev.add(key, f"{r} ({'teste' if is_test else 'código'})")
    for key, val in declared.items():
        if val:
            ev.add(key, f"declarado no build ({', '.join(names)})")

    junit = "junit5" if (declared["junit5"] or observed["junit5"]) else (
        "junit4" if (declared["junit4"] or observed["junit4"]) else (
            "testng" if (declared["testng"] or observed["testng"]) else None))
    framework, fconf = "none", "média"
    for fw in ("spring-boot", "quarkus", "micronaut"):
        if declared[fw] or observed[fw]:
            framework, fconf = fw, _confidence(declared[fw], observed[fw])
            break

    version = None
    for pattern in (r"<maven\.compiler\.release>(\d+)", r"<java\.version>(\d+)", r"<release>(\d+)</release>",
                    r"<maven\.compiler\.source>(\d+)", r"JavaLanguageVersion\.of\((\d+)\)",
                    r"JavaVersion\.VERSION_(\d+)", r"sourceCompatibility\s*=\s*['\"]?(\d+)"):
        m = re.search(pattern, build)
        if m:
            version = m.group(1)
            break
    for fname in (".java-version", ".sdkmanrc", ".tool-versions"):
        p = module / fname
        if p.is_file() and not version:
            m = re.search(r"(\d{1,2})(\.\d+)*", read_text(p))
            version = m.group(1) if m else None

    commands = []
    if tool == "maven":
        w = _wrapper(module, root, "mvnw")
        commands.append({"cmd": f"{_wrapper_cmd(module, root, w)} test" if w else "mvn test",
                         "cwd": rel(module, root), "source": "wrapper" if w else "padrão"})
        junit_glob, cov = "target/surefire-reports/*.xml", "target/site/jacoco/jacoco.xml"
    elif tool == "gradle":
        w = _wrapper(module, root, "gradlew")
        commands.append({"cmd": f"{_wrapper_cmd(module, root, w)} test" if w else "gradle test", "cwd": rel(module, root), "source": "wrapper" if w else "padrão"})
        junit_glob, cov = "build/test-results/test/*.xml", "build/reports/jacoco/test/jacocoTestReport.xml"
    else:
        junit_glob, cov = None, None

    conflicts = []
    if tool == "conflito":
        conflicts.append("pom.xml e build.gradle no mesmo módulo: confirmar qual build a CI usa")
    if declared["junit4"] and declared["junit5"]:
        conflicts.append("JUnit 4 e 5 declarados: verificar se o vintage engine está ativo antes de escrever testes")
    for fw in ("spring-boot", "quarkus", "micronaut"):
        if declared[fw] != observed[fw] and (declared[fw] or observed[fw]):
            conflicts.append(f"{fw}: {'declarado no build mas não observado no código' if declared[fw] else 'observado no código mas ausente do build'}")

    return {
        "language": "java",
        "framework": {"value": framework, "confidence": fconf if framework != "none" else ("alta" if build else "baixa"),
                      "evidence": ev.items.get(framework, [])},
        "build": {"tool": tool, "files": names},
        "test_runner": {"value": junit, "evidence": ev.items.get(junit or "", [])},
        "libraries": sorted(k for k in ("mockito", "assertj", "testcontainers", "rest-assured", "jacoco", "pitest")
                            if declared[k] or observed[k]),
        "versions": {"java": version},
        "test_files": len(test_files),
        "commands": commands,
        "reports": {"junit": junit_glob, "coverage": cov if (declared["jacoco"]) else None},
        "conflicts": conflicts,
    }


PY_DEP_LIBS = {
    "pytest": r"\bpytest\b(?![-_])", "pytest-django": r"pytest[-_]django", "pytest-cov": r"pytest[-_]cov",
    "pytest-asyncio": r"pytest[-_]asyncio", "pytest-xdist": r"pytest[-_]xdist", "pytest-randomly": r"pytest[-_]randomly",
    "hypothesis": r"\bhypothesis\b", "httpx": r"\bhttpx\b", "freezegun": r"\bfreezegun\b",
    "time-machine": r"time[-_]machine", "factory-boy": r"factory[-_]boy", "coverage": r"\bcoverage\b",
    "mutmut": r"\bmutmut\b", "djangorestframework": r"djangorestframework", "testcontainers": r"testcontainers",
    "fastapi": r"\bfastapi\b", "flask": r"\bflask\b(?![-_])", "django": r"\bdjango\b(?![-_])",
    "playwright": r"\bplaywright\b", "pytest-flask": r"pytest[-_]flask",
}


def analyze_python(module: Path, root: Path, files: list[Path]) -> dict:
    ev = Evidence()
    dep_text = ""
    dep_files = []
    for f in files:
        if f.parent == module and (f.name in ("pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "tox.ini") or _is_py_requirements(f.name)):
            dep_text += "\n" + read_text(f).lower()
            dep_files.append(f.name)
        elif f.parent == module / "requirements" and f.suffix in {".txt", ".in"}:
            dep_text += "\n" + read_text(f).lower()
            dep_files.append(f"requirements/{f.name}")
    declared = {k: bool(re.search(p, dep_text)) for k, p in PY_DEP_LIBS.items()}
    for k, v in declared.items():
        if v:
            ev.add(k, f"dependência em {', '.join(dep_files)}")

    observed = {"fastapi": False, "flask": False, "django": False, "pytest": False, "unittest": False,
                "django-testcase": False, "drf": False, "hypothesis": False}
    test_files = []
    has_conftest = False
    for f in files:
        if f.suffix != ".py":
            continue
        r = rel(f, root)
        text = read_text(f, 300_000)
        is_test = is_python_test_file(Path(rel(f, module)))
        if f.name == "conftest.py":
            has_conftest = True
            observed["pytest"] = True
            ev.add("pytest", f"{r} (conftest)")
        if is_test and re.search(r"^\s*(async\s+)?def test_|^\s*class Test", text, re.M):
            test_files.append(f)
        if re.search(r"=\s*FastAPI\(|from fastapi import|import fastapi", text):
            observed["fastapi"] = True
            ev.add("fastapi", f"{r} ({'teste' if is_test else 'código'})")
        if re.search(r"Flask\(__name__|from flask import|def create_app\(", text):
            observed["flask"] = True
            ev.add("flask", f"{r} ({'teste' if is_test else 'código'})")
        if re.search(r"from django|import django|DJANGO_SETTINGS_MODULE", text):
            observed["django"] = True
            ev.add("django", f"{r} ({'teste' if is_test else 'código'})")
        if is_test:
            if re.search(r"^\s*import pytest|^\s*from pytest|@pytest\.", text, re.M):
                observed["pytest"] = True
                ev.add("pytest", r)
            if re.search(r"unittest\.TestCase|from unittest import TestCase", text):
                observed["unittest"] = True
                ev.add("unittest", r)
            if re.search(r"from django\.test import|django\.test\.(TestCase|TransactionTestCase|SimpleTestCase)", text):
                observed["django-testcase"] = True
                ev.add("django-testcase", r)
            if "APIClient" in text or "rest_framework" in text:
                observed["drf"] = True
            if re.search(r"from hypothesis|import hypothesis", text):
                observed["hypothesis"] = True
    if (module / "manage.py").is_file():
        observed["django"] = True
        ev.add("django", f"{rel(module / 'manage.py', root)}")
    pytest_cfg = None
    for name, pattern in (("pytest.ini", r""), ("pyproject.toml", r"\[tool\.pytest"), ("setup.cfg", r"\[tool:pytest\]"), ("tox.ini", r"\[pytest\]")):
        p = module / name
        if p.is_file() and (not pattern or re.search(pattern, read_text(p))):
            pytest_cfg = name
            ev.add("pytest", f"configuração em {name}")
            break

    frameworks = [fw for fw in ("django", "fastapi", "flask") if declared[fw] or observed[fw]]
    strong = [fw for fw in frameworks if observed[fw]]
    primary = (strong or frameworks or ["none"])[0]
    fconf = _confidence(declared.get(primary, False), observed.get(primary, False)) if primary != "none" else "média"

    uses_pytest = declared["pytest"] or observed["pytest"] or bool(pytest_cfg) or declared["pytest-django"]
    if primary == "django" and not (declared["pytest-django"] or (pytest_cfg and "DJANGO_SETTINGS" in read_text(module / pytest_cfg))):
        runner = "django-test" if observed["django-testcase"] or not uses_pytest else "pytest"
    elif uses_pytest:
        runner = "pytest-django" if declared["pytest-django"] else "pytest"
    elif observed["unittest"]:
        runner = "unittest"
    else:
        runner = None

    prefix = ""
    for marker, pre in (("uv.lock", "uv run "), ("poetry.lock", "poetry run "), ("Pipfile.lock", "pipenv run "), ("Pipfile", "pipenv run ")):
        if (module / marker).is_file() or (root / marker).is_file():
            prefix = pre
            ev.add("tooling", marker)
            break
    commands = []
    if runner in ("pytest", "pytest-django"):
        commands.append({"cmd": f"{prefix}python -m pytest" if not prefix else f"{prefix}pytest", "cwd": rel(module, root), "source": "padrão"})
    elif runner == "django-test":
        commands.append({"cmd": f"{prefix}python manage.py test", "cwd": rel(module, root), "source": "padrão"})
    elif runner == "unittest":
        commands.append({"cmd": f"{prefix}python -m unittest discover", "cwd": rel(module, root), "source": "padrão"})
    for tool_file, cmd in (("tox.ini", "tox"), ("noxfile.py", "nox")):
        if (module / tool_file).is_file():
            commands.append({"cmd": cmd, "cwd": rel(module, root), "source": tool_file})
    mk = module / "Makefile"
    if mk.is_file() and re.search(r"^test\s*:", read_text(mk), re.M):
        commands.insert(0, {"cmd": "make test", "cwd": rel(module, root), "source": "Makefile"})

    py_version = None
    if (module / ".python-version").is_file():
        py_version = read_text(module / ".python-version").strip().splitlines()[0] if read_text(module / ".python-version").strip() else None
    m = re.search(r"requires-python\s*=\s*['\"]([^'\"]+)", dep_text)
    if m and not py_version:
        py_version = m.group(1)

    conflicts = []
    if len(frameworks) > 1:
        conflicts.append(f"mais de um framework web detectado ({', '.join(frameworks)}): confirmar qual é exercitado pelos testes")
    for fw in frameworks:
        if declared[fw] and not observed[fw]:
            conflicts.append(f"{fw}: declarado nas dependências mas não observado no código")
        if observed[fw] and not declared[fw] and dep_files:
            conflicts.append(f"{fw}: usado no código mas ausente de {', '.join(dep_files)}")
    if runner == "pytest" and observed["unittest"] and not observed["pytest"]:
        conflicts.append("pytest configurado mas os testes usam unittest: manter o estilo adotado")

    libs = sorted({k for k in ("pytest-cov", "hypothesis", "httpx", "freezegun", "time-machine", "factory-boy",
                               "pytest-asyncio", "pytest-xdist", "pytest-randomly", "coverage", "mutmut",
                               "testcontainers", "pytest-flask") if declared.get(k)}
                  | ({"djangorestframework"} if declared["djangorestframework"] or observed["drf"] else set())
                  | ({"hypothesis"} if observed["hypothesis"] else set()))
    return {
        "language": "python",
        "framework": {"value": primary, "confidence": fconf, "evidence": ev.items.get(primary, []),
                      "all": frameworks},
        "build": {"tool": prefix.strip().split(" ")[0] if prefix else "pip", "files": dep_files},
        "test_runner": {"value": runner, "config": pytest_cfg, "conftest": has_conftest,
                        "evidence": ev.items.get("pytest" if runner and "pytest" in runner else (runner or ""), [])
                        + ev.items.get("django-testcase", [])[:2] + ev.items.get("unittest", [])[:2]},
        "libraries": libs,
        "versions": {"python": py_version},
        "test_files": len(test_files),
        "commands": commands,
        "reports": {"junit": "pytest: --junitxml=<arquivo>" if runner and "pytest" in runner else None,
                    "coverage": "coverage.xml (pytest --cov --cov-branch --cov-report=xml)" if declared["pytest-cov"] or declared["coverage"] else None},
        "conflicts": conflicts,
    }


def analyze_js(module: Path, root: Path, files: list[Path]) -> dict:
    import json as _json
    try:
        pkg = _json.loads(read_text(module / "package.json") or "{}")
    except ValueError:
        pkg = {}
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    scripts = pkg.get("scripts", {})
    runner = next((r for r in ("vitest", "jest", "mocha") if r in deps), None)
    e2e = [r for r, key in (("playwright", "@playwright/test"), ("cypress", "cypress")) if key in deps]
    framework = next((f for f, k in (("react", "react"), ("vue", "vue"), ("angular", "@angular/core")) if k in deps), "node")
    pm = "pnpm" if (module / "pnpm-lock.yaml").is_file() else "yarn" if (module / "yarn.lock").is_file() else "npm"
    commands = [{"cmd": f"{pm} {'run ' if pm == 'npm' and name != 'test' else ''}{name}", "cwd": rel(module, root), "source": "package.json"}
                for name in scripts if re.match(r"(test|e2e|cy:|playwright)", name)]
    return {
        "language": "typescript" if "typescript" in deps else "javascript",
        "framework": {"value": framework, "confidence": "média", "evidence": ["package.json"]},
        "build": {"tool": pm, "files": ["package.json"]},
        "test_runner": {"value": runner, "evidence": ["package.json"] if runner else []},
        "libraries": sorted(k for k in ("@testing-library/react", "msw", "@stryker-mutator/core") if k in deps),
        "e2e_runners": e2e,
        "versions": {"node": (pkg.get("engines") or {}).get("node")},
        "test_files": sum(1 for f in files if is_js_test_file(f)),
        "commands": commands,
        "reports": {"junit": None, "coverage": None},
        "conflicts": [],
    }


def find_e2e(root: Path) -> list[dict]:
    found = []
    for f in walk_files(root):
        m = re.fullmatch(r"(playwright|cypress)\.config\.(ts|js|mjs|cjs)|cypress\.json", f.name)
        if not m:
            continue
        text = read_text(f)
        base = re.search(r"baseURL\s*:\s*([^,\n]+)|baseUrl\s*[:=]\s*([^,\n]+)", text)
        env_var = re.search(r"baseU[Rr][Ll]\s*[:=]\s*process\.env\.([A-Z_][A-Z0-9_]*)", text) or \
            re.search(r"process\.env\.([A-Z_][A-Z0-9_]*(?:URL|HOST)[A-Z0-9_]*)", text)
        found.append({
            "runner": "playwright" if f.name.startswith("playwright") else "cypress",
            "base_url_env": env_var.group(1) if env_var else None,
            "config": rel(f, root),
            "base_url": (base.group(1) or base.group(2)).strip() if base else None,
            "test_dir": (re.search(r"testDir\s*:\s*['\"]([^'\"]+)", text) or [None, None])[1],
        })
    return found


def find_ci(root: Path) -> list[dict]:
    files = []
    wf = root / ".github" / "workflows"
    if wf.is_dir():
        files += sorted(wf.glob("*.y*ml"))
    files += [root / n for n in CI_FILES if (root / n).is_file()]
    result = []
    for f in files:
        cmds = []
        for n, line in enumerate(read_text(f).splitlines(), 1):
            if CI_CMD_RE.search(line) and not line.strip().startswith("#"):
                cmds.append({"line": n, "text": line.strip().lstrip("- ").removeprefix("run:").strip()})
        result.append({"file": rel(f, root), "test_commands": cmds})
    return result


def compare_config(root: Path, modules: list[dict]) -> dict | None:
    cfg_path = find_config(root)
    if not cfg_path:
        return None
    from config_check import check

    result = check(root, cfg_path)
    notes = []
    declared = {m.get("path"): m for m in (result.get("effective") or {}).get("modules", []) or [] if isinstance(m, dict)}
    found = {m["path"]: m for m in modules}
    for p, d in declared.items():
        if p not in found:
            notes.append(f"módulo declarado '{p}' não foi encontrado pela descoberta")
            continue
        fw = d.get("framework", "auto")
        detected = found[p]["framework"]["value"]
        if fw not in ("auto", None) and fw != detected:
            notes.append(f"{p}: configuração declara framework '{fw}', descoberta encontrou '{detected}'")
        if d.get("language") and d.get("language") != found[p]["language"]:
            notes.append(f"{p}: configuração declara linguagem '{d.get('language')}', descoberta encontrou '{found[p]['language']}'")
    for p in found:
        if declared and p not in declared:
            notes.append(f"módulo descoberto '{p}' não está na configuração")
    return {"path": rel(cfg_path, root), "status": result["status"], "errors": result["errors"],
            "warnings": result["warnings"], "divergences": notes}


def discover(root: Path) -> dict:
    root = root.resolve()
    candidates = find_candidates(root)
    cand_list = list(candidates)
    owned: dict[Path, list[Path]] = {c: [] for c in cand_list}
    for f in walk_files(root):
        o = owner(f, cand_list)
        if o is not None:
            owned[o].append(f)
        elif root in candidates:
            owned[root].append(f)

    modules, aggregators = [], []
    for c in sorted(cand_list, key=lambda p: rel(p, root)):
        kinds = candidates[c]
        children = [o for o in cand_list if o != c and c in o.parents]
        files = owned[c]
        has_tests = any(is_python_test_file(Path(rel(f, c))) or is_java_test_file(Path(rel(f, c))) or is_js_test_file(f) for f in files)
        has_source = any(f.suffix in {".py", ".java", ".kt", ".ts", ".tsx", ".js"} and f.name not in {"setup.py", "manage.py", "noxfile.py"} for f in files)
        if children and not has_tests and not has_source:
            aggregators.append({"path": rel(c, root), "children": [rel(x, root) for x in children], "manifests": sorted(kinds)})
            continue
        analyses = []
        if "java" in kinds:
            analyses.append(analyze_java(c, root, files))
        if "python" in kinds:
            analyses.append(analyze_python(c, root, files))
        if "js" in kinds and not analyses:
            analyses.append(analyze_js(c, root, files))
        elif "js" in kinds:
            analyses[0]["frontend"] = analyze_js(c, root, files)
        if not analyses:
            py = [f for f in files if f.suffix == ".py"]
            java = [f for f in files if f.suffix == ".java"]
            if py:
                analyses.append(analyze_python(c, root, files))
            elif java:
                analyses.append(analyze_java(c, root, files))
            else:
                continue
        for a in analyses:
            a["path"] = rel(c, root)
            modules.append(a)

    result = {
        "root": str(root),
        "generated_at": now_iso(),
        "git": git_info(root),
        "modules": modules,
        "aggregators": aggregators,
        "e2e": find_e2e(root),
        "ci": find_ci(root),
    }
    result["config"] = compare_config(root, modules)
    result["conflicts"] = [f"{m['path']}: {c}" for m in modules for c in m.get("conflicts", [])]
    return result


def to_markdown(d: dict) -> str:
    lines = ["# Inventário TestForge", "", f"Raiz: `{d['root']}` · gerado em {d['generated_at']}", ""]
    g = d["git"]
    lines.append(f"Revisão: `{g.get('revision') or 'sem git'}` · alterações locais: {len(g.get('local_changes', []))}" if g.get("available") else "Revisão: repositório git não identificado")
    lines += ["", "| Módulo | Linguagem | Framework (confiança) | Build | Executor | Testes | Comando sugerido |", "|---|---|---|---|---|---|---|"]
    for m in d["modules"]:
        cmd = m["commands"][0]["cmd"] if m["commands"] else "—"
        lines.append(f"| `{m['path']}` | {m['language']} | {m['framework']['value']} ({m['framework']['confidence']}) | "
                     f"{m['build']['tool'] or '—'} | {m['test_runner']['value'] or '—'} | {m['test_files']} | `{cmd}` |")
    if d["e2e"]:
        lines += ["", "## E2E", ""] + [f"- {e['runner']}: `{e['config']}` (baseURL: {e['base_url'] or 'não definido'})" for e in d["e2e"]]
    if d["ci"]:
        lines += ["", "## Comandos da CI", ""]
        for c in d["ci"]:
            for cmd in c["test_commands"]:
                lines.append(f"- `{c['file']}:{cmd['line']}` — `{cmd['text']}`")
    if d["conflicts"]:
        lines += ["", "## Conflitos e dúvidas", ""] + [f"- {c}" for c in d["conflicts"]]
    if d.get("config"):
        c = d["config"]
        lines += ["", f"## Configuração (`{c['path']}`: {c['status']})", ""]
        lines += [f"- erro: {e}" for e in c["errors"]] + [f"- aviso: {w}" for w in c["warnings"]] + [f"- divergência: {x}" for x in c["divergences"]]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--format", choices=["json", "markdown"], default="json")
    ap.add_argument("--out")
    args = ap.parse_args()
    data = discover(Path(args.root))
    if args.format == "markdown":
        text = to_markdown(data)
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
    else:
        emit(data, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
