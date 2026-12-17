#!/usr/bin/env python3
"""Valida testforge.yml: versão, campos, caminhos e ausência de credenciais.

Uso:
    python3 config_check.py [RAIZ] [--config CAMINHO] [--out ARQUIVO]

Saída JSON com status "ausente", "valida" ou "invalida". Sai com código 1
quando a configuração é inválida: operações de escrita não devem prosseguir.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tf_common import YamlError, emit, find_config, load_yaml  # noqa: E402

MODES = {"audit", "assist", "autonomous"}
LANGUAGES = {"java", "python", "javascript", "typescript"}
FRAMEWORKS = {
    "java": {"auto", "none", "spring-boot", "quarkus", "micronaut", "jakarta-ee"},
    "python": {"auto", "none", "fastapi", "flask", "django"},
    "javascript": {"auto", "none", "react", "vue", "angular", "node"},
    "typescript": {"auto", "none", "react", "vue", "angular", "node"},
}
E2E_RUNNERS = {"playwright", "cypress", "http", "none"}
BROWSERS = {"chromium", "firefox", "webkit", "chrome", "msedge"}
REPORT_FORMATS = {"markdown", "json"}
POLICY_KEYS = {
    "allow_duplicate_removal": False,
    "allow_production_edits": False,
    "require_isolated_environment": True,
}
TOP_KEYS = {"version", "mode", "modules", "e2e", "policy", "reports", "commands"}
SECRET_KEY_RE = re.compile(r"(pass(word)?|senha|secret|token|api[_-]?key|credential|private[_-]?key)", re.I)
SECRET_VALUE_RE = re.compile(
    r"(://[^/\s:@]+:[^@\s]+@|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|xox[baprs]-|-----BEGIN [A-Z ]*PRIVATE KEY)"
)

DEFAULTS = {
    "version": 1,
    "mode": "assist",
    "modules": "descobertos automaticamente",
    "policy": POLICY_KEYS,
    "reports": {"directory": "reports/testforge", "formats": ["markdown", "json"]},
}


def _scan_secrets(node, path, problems):
    if isinstance(node, dict):
        for k, v in node.items():
            here = f"{path}.{k}" if path else str(k)
            if isinstance(v, (str, int)) and SECRET_KEY_RE.search(str(k)) and not str(k).endswith("_env"):
                problems.append(f"{here}: parece conter credencial; use o nome de uma variável de ambiente (ex.: {k}_env)")
            _scan_secrets(v, here, problems)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _scan_secrets(v, f"{path}[{i}]", problems)
    elif isinstance(node, str) and SECRET_VALUE_RE.search(node):
        problems.append(f"{path}: valor com formato de credencial ou URL com senha")


def validate(data, root: Path) -> tuple[list[str], list[str], dict]:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(data, dict):
        return ["a configuração deve ser um mapa YAML"], warnings, {}

    for key in data:
        if key not in TOP_KEYS:
            warnings.append(f"campo desconhecido '{key}' será ignorado")

    if data.get("version") != 1:
        errors.append(f"version: esperado 1, encontrado {data.get('version')!r}")

    mode = data.get("mode", "assist")
    if mode not in MODES:
        errors.append(f"mode: '{mode}' inválido; use audit, assist ou autonomous")

    modules = data.get("modules")
    if modules is None:
        warnings.append("modules ausente: os módulos serão descobertos automaticamente")
        modules = []
    elif not isinstance(modules, list):
        errors.append("modules: deve ser uma lista")
        modules = []
    seen = set()
    for i, mod in enumerate(modules):
        where = f"modules[{i}]"
        if not isinstance(mod, dict):
            errors.append(f"{where}: deve ser um mapa com path, language e framework")
            continue
        p = mod.get("path")
        if not p or not isinstance(p, str):
            errors.append(f"{where}.path: obrigatório")
        else:
            if Path(p).is_absolute() or ".." in Path(p).parts:
                errors.append(f"{where}.path: use caminho relativo à raiz do projeto, sem '..'")
            elif not (root / p).is_dir():
                errors.append(f"{where}.path: diretório '{p}' não existe a partir de {root}")
            if p in seen:
                errors.append(f"{where}.path: módulo '{p}' repetido")
            seen.add(p)
        lang = mod.get("language")
        if lang not in LANGUAGES:
            errors.append(f"{where}.language: '{lang}' inválido; use {', '.join(sorted(LANGUAGES))}")
        fw = mod.get("framework", "auto")
        if lang in FRAMEWORKS and fw not in FRAMEWORKS[lang]:
            errors.append(f"{where}.framework: '{fw}' inválido para {lang}; use {', '.join(sorted(FRAMEWORKS[lang]))}")
        cmd = mod.get("test_command")
        if cmd is not None and not isinstance(cmd, str):
            errors.append(f"{where}.test_command: deve ser texto")

    e2e = data.get("e2e")
    if e2e is not None:
        if not isinstance(e2e, dict):
            errors.append("e2e: deve ser um mapa")
        else:
            runner = e2e.get("runner", "playwright")
            if runner not in E2E_RUNNERS:
                errors.append(f"e2e.runner: '{runner}' inválido; use {', '.join(sorted(E2E_RUNNERS))}")
            env = e2e.get("base_url_env")
            if env is not None and not re.fullmatch(r"[A-Z_][A-Z0-9_]*", str(env)):
                errors.append("e2e.base_url_env: informe o NOME de uma variável de ambiente (ex.: TEST_BASE_URL), não a URL")
            browsers = e2e.get("browsers", [])
            if not isinstance(browsers, list) or any(b not in BROWSERS for b in browsers):
                errors.append(f"e2e.browsers: lista com valores em {', '.join(sorted(BROWSERS))}")

    policy = data.get("policy") or {}
    if not isinstance(policy, dict):
        errors.append("policy: deve ser um mapa")
        policy = {}
    for key, value in policy.items():
        if key not in POLICY_KEYS:
            warnings.append(f"policy.{key}: campo desconhecido será ignorado")
        elif not isinstance(value, bool):
            errors.append(f"policy.{key}: deve ser true ou false")
    if policy.get("allow_production_edits") is True:
        warnings.append("policy.allow_production_edits=true: o TestForge ainda assim não altera código de produção sem pedido explícito")
    if policy.get("allow_duplicate_removal") is True and mode != "autonomous":
        warnings.append("policy.allow_duplicate_removal só tem efeito no modo autonomous")

    reports = data.get("reports") or {}
    if not isinstance(reports, dict):
        errors.append("reports: deve ser um mapa")
        reports = {}
    rdir = reports.get("directory", "reports/testforge")
    if not isinstance(rdir, str) or Path(rdir).is_absolute() or ".." in Path(rdir).parts:
        errors.append("reports.directory: caminho relativo à raiz, sem '..'")
    fmts = reports.get("formats", ["markdown", "json"])
    if not isinstance(fmts, list) or any(f not in REPORT_FORMATS for f in fmts):
        errors.append("reports.formats: lista com markdown e/ou json")

    _scan_secrets(data, "", errors)

    effective = {
        "version": data.get("version"),
        "mode": mode,
        "modules": modules,
        "e2e": e2e,
        "policy": {k: policy.get(k, d) if isinstance(policy.get(k, d), bool) else d for k, d in POLICY_KEYS.items()},
        "reports": {"directory": rdir, "formats": fmts},
    }
    return errors, warnings, effective


def check(root: Path, config: Path | None = None) -> dict:
    root = root.resolve()
    path = config or find_config(root)
    if path is None or not Path(path).is_file():
        return {
            "status": "ausente",
            "path": str(path) if path else None,
            "errors": [],
            "warnings": ["configuração ausente: usar descoberta automática com exclusões desativadas"],
            "effective": DEFAULTS,
        }
    try:
        data = load_yaml(Path(path))
    except YamlError as exc:
        return {"status": "invalida", "path": str(path), "errors": [f"YAML inválido: {exc}"], "warnings": [], "effective": None}
    errors, warnings, effective = validate(data, root)
    if errors:
        # Em caso de erro, nenhuma permissão extra é concedida.
        effective = dict(effective)
        effective["policy"] = dict(POLICY_KEYS)
    return {
        "status": "invalida" if errors else "valida",
        "path": str(path),
        "errors": errors,
        "warnings": warnings,
        "effective": effective,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--config")
    ap.add_argument("--out")
    args = ap.parse_args()
    result = check(Path(args.root), Path(args.config) if args.config else None)
    emit(result, args.out)
    return 1 if result["status"] == "invalida" else 0


if __name__ == "__main__":
    sys.exit(main())
