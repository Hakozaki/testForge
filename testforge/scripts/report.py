#!/usr/bin/env python3
"""Consolida as saídas dos scripts em relatório Markdown (revisão) e JSON (automação).

Uso:
    python3 report.py --out-dir reports/testforge/AAAAMMDD-HHMM [--mode audit|assist|autonomous]
        [--scope "texto"] [--discover inv.json] [--run baseline.json --run depois.json]
        [--compare cmp.json] [--quality q.json ...] [--duplicates d.json ...]
        [--boundaries b.json ...] [--coverage c.json ...] [--mutations m.json ...]
        [--changed-file caminho ...] [--blocked "texto" ...] [--pending "texto" ...]

Contrato (seção 9): cada achado traz id, module, test, scenario, severity,
evidence, risk, action, status e validation. Métricas ausentes aparecem como
"não medida". Execução bloqueada nunca conta como aprovada.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tf_common import SEVERITY_ORDER, emit, load_json, now_iso  # noqa: E402

VERSION = "0.1"
DUP_SEVERITY = {"candidata_exata": "média", "parametrizacao": "baixa", "equivalencia_incerta": "info"}
DUP_RISK = {
    "candidata_exata": "Manutenção duplicada e falsa sensação de cobertura adicional.",
    "parametrizacao": "Casos espalhados dificultam ver quais entradas estão protegidas.",
    "equivalencia_incerta": "Remover um dos casos pode eliminar a proteção de um contexto (perfil, transação, dados).",
}


def _load_many(paths):
    return [load_json(p) for p in (paths or [])]


def build(args) -> dict:
    inv = load_json(args.discover) if args.discover else None
    runs = _load_many(args.run)
    findings = []

    for q in _load_many(args.quality):
        for f in q.get("findings", []):
            findings.append({**f, "kind": "qualidade", "scenario": f.get("scenario")})
    for d in _load_many(args.duplicates):
        for g in d.get("groups", []):
            findings.append({
                "kind": "duplicidade", "classification": g["classification"], "module": g.get("module") or d.get("module"),
                "test": ", ".join(t["test"] for t in g["tests"]), "file": g["tests"][0]["file"], "line": g["tests"][0]["line"],
                "scenario": None, "severity": DUP_SEVERITY[g["classification"]],
                "evidence": f"{g['classification']}: " + "; ".join(g["differences"]),
                "risk": DUP_RISK[g["classification"]], "action": g["recommendation"],
                "status": "proposto", "validation": "revisão semântica pendente (references/audit.md)",
            })
    mut_by_loc = {}
    for m in _load_many(args.mutations):
        for x in m.get("mutants", []):
            mut_by_loc[(x["file"], x["line"])] = x
            if x["status"] == "sobreviveu":
                findings.append({
                    "kind": "mutacao", "module": m.get("module"), "test": None, "file": x["file"], "line": x["line"],
                    "scenario": None, "severity": "alta",
                    "evidence": f"Mutação `{x['mutation']}` em `{x.get('expression')}` sobreviveu: a suíte continuou verde.",
                    "risk": "A fronteira pode ser alterada sem que nenhum teste perceba.",
                    "action": "Verificar se a mutação é equivalente; se não for, adicionar o caso de fronteira.",
                    "status": "proposto", "validation": "executada: mutação sobreviveu",
                })
    for b in _load_many(args.boundaries):
        for g in b.get("gaps", []):
            mut = mut_by_loc.get((g["file"], g["line"]))
            validation = g["validation"]
            if mut:
                validation = {"morta": "mutação de fronteira morta: provável falso positivo",
                              "sobreviveu": "confirmada por mutação sobrevivente",
                              "bloqueada": "sonda de mutação bloqueada"}[mut["status"]]
            findings.append({
                "kind": "fronteira", "module": g.get("module") or b.get("module"), "test": None, "file": g["file"],
                "line": g["line"], "scenario": None,
                "severity": "baixa" if mut and mut["status"] == "morta" else g["severity"],
                "evidence": g["evidence"], "risk": g["risk"], "action": g["action"],
                "status": "proposto", "validation": validation,
            })

    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f.get("module") or "", f.get("file") or "", f.get("line") or 0))
    prefix = {"qualidade": "QA", "duplicidade": "DUP", "fronteira": "BND", "mutacao": "MUT"}
    counters: dict[str, int] = {}
    for f in findings:
        p = prefix[f["kind"]]
        counters[p] = counters.get(p, 0) + 1
        f["id"] = f"{p}-{counters[p]:03d}"

    coverage = _load_many(args.coverage)
    modules = [m["path"] for m in inv["modules"]] if inv else sorted({f.get("module") for f in findings if f.get("module")})
    metrics = {}
    for mod in modules:
        cov = next((c for c in coverage if c.get("module") == mod), None)
        mut = [m for m in _load_many(args.mutations) if m.get("module") == mod]
        mut_sum = mut[0].get("summary") if mut and mut[0].get("status") == "concluido" else None
        metrics[mod] = {
            "line_coverage": cov["line_rate"] if cov and cov.get("status") == "medida" else "não medida",
            "branch_coverage": cov["branch_rate"] if cov and cov.get("status") == "medida" else "não medida",
            "mutations": mut_sum or "não medida",
        }

    blocked = list(args.blocked or [])
    for r in runs:
        if r.get("status") == "bloqueado":
            blocked.append(f"{r.get('label')}: `{r.get('command')}` em {r.get('cwd')} — {r.get('blocked_reason')}")
    for m in _load_many(args.mutations):
        if m.get("status") == "bloqueado":
            blocked.append(f"sonda de mutação em {m.get('module')}: {m.get('reason')}")
    comparisons = _load_many(args.compare)
    git = (inv or {}).get("git") or (runs[0].get("git") if runs else {}) or {}
    return {
        "testforge_version": VERSION,
        "generated_at": now_iso(),
        "mode": args.mode,
        "scope": args.scope,
        "root": (inv or {}).get("root"),
        "revision": git.get("revision"),
        "local_changes": len(git.get("local_changes", [])) if git.get("available") else None,
        "modules": modules,
        "executions": [{k: r.get(k) for k in ("label", "cwd", "command", "layer", "status", "counts", "duration_s", "blocked_reason")}
                       | {"instaveis": (r.get("repeat") or {}).get("instaveis")} for r in runs],
        "comparisons": comparisons,
        "files_changed": args.changed_file or [],
        "blocked": blocked,
        "metrics": metrics,
        "findings": findings,
        "summary": {
            "by_severity": {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITY_ORDER},
            "by_kind": {k: sum(1 for f in findings if f["kind"] == k) for k in prefix},
        },
        "pending": args.pending or [],
    }


def _counts(c):
    if not c:
        return "—"
    return f"{c['coletados']} coletados · {c['aprovados']} aprovados · {c['falhos']} falhos · {c['erros']} erros · {c['ignorados']} ignorados"


def to_markdown(r: dict) -> str:
    L = ["# Relatório TestForge", "",
         f"- **Modo:** {r['mode']}  ",
         f"- **Escopo:** {r['scope'] or '—'}  ",
         f"- **Revisão:** `{r['revision'] or 'não identificada'}`"
         + (f" (alterações locais: {r['local_changes']})" if r.get("local_changes") is not None else "") + "  ",
         f"- **Gerado em:** {r['generated_at']}", ""]
    s = r["summary"]
    L += ["## Resumo", "", "| Severidade | Achados |", "|---|---|"]
    L += [f"| {k} | {v} |" for k, v in s["by_severity"].items() if v] or ["| — | 0 |"]
    L += ["", "| Tipo | Achados |", "|---|---|"] + [f"| {k} | {v} |" for k, v in s["by_kind"].items()]

    if r["executions"]:
        L += ["", "## Execuções", "", "| Rótulo | Comando | Status | Resultado | Duração |", "|---|---|---|---|---|"]
        for e in r["executions"]:
            status = e["status"] + (f" ({e['blocked_reason']})" if e.get("blocked_reason") else "")
            L.append(f"| {e['label']} | `{e['command']}` | {status} | {_counts(e['counts'])} | {e['duration_s']}s |")
            if e.get("instaveis"):
                L.append(f"| | instáveis: {', '.join(e['instaveis'])} | | | |")
    for c in r["comparisons"]:
        L += ["", f"### Comparação {c['before']['label']} → {c['after']['label']}: **{c['verdict']}**", "", c["reason"], ""]
        for key, title in (("regressoes_novas", "Regressões novas"), ("falhas_preexistentes", "Falhas preexistentes"),
                           ("falhas_em_testes_novos", "Falhas em testes novos"), ("corrigidos", "Corrigidos"),
                           ("adicionados", "Adicionados"), ("removidos", "Removidos")):
            if c.get(key):
                L.append(f"- **{title}:** " + ", ".join(f"`{x}`" for x in c[key][:30]))

    L += ["", "## Métricas", "", "| Módulo | Linhas | Branches | Mutações |", "|---|---|---|---|"]
    for mod, m in r["metrics"].items():
        mut = m["mutations"] if isinstance(m["mutations"], str) else ", ".join(f"{k}: {v}" for k, v in m["mutations"].items())
        fmt = lambda v: f"{v}%" if isinstance(v, (int, float)) else v  # noqa: E731
        L.append(f"| `{mod}` | {fmt(m['line_coverage'])} | {fmt(m['branch_coverage'])} | {mut} |")

    L += ["", "## Achados", ""]
    if not r["findings"]:
        L.append("Nenhum achado.")
    for f in r["findings"]:
        loc = f"`{f['file']}:{f['line']}`" if f.get("file") else ""
        L += [f"### {f['id']} · {f['severity']} · {f['kind']}" + (f" · {f.get('signal') or f.get('classification')}" if f.get("signal") or f.get("classification") else ""),
              "",
              f"- **Módulo:** {f.get('module') or '—'} · **Local:** {loc}" + (f" · **Cenário:** {f['scenario']}" if f.get("scenario") else ""),
              *( [f"- **Teste:** `{f['test']}`"] if f.get("test") else [] ),
              f"- **Evidência:** {f['evidence']}",
              f"- **Risco:** {f['risk']}",
              f"- **Ação:** {f['action']}",
              f"- **Status:** {f['status']} · **Validação:** {f['validation']}", ""]

    if r["files_changed"]:
        L += ["## Arquivos alterados", ""] + [f"- `{x}`" for x in r["files_changed"]] + [""]
    L += ["## Bloqueios", ""] + ([f"- {b}" for b in r["blocked"]] or ["Nenhum."]) + [""]
    L += ["## Verificações pendentes", ""] + ([f"- {p}" for p in r["pending"]] or ["Nenhuma registrada."]) + [""]
    return "\n".join(L)


def write(report: dict, out_dir: Path, formats=("markdown", "json")) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    if "json" in formats:
        emit(report, str(out_dir / "report.json"))
        written.append(str(out_dir / "report.json"))
    if "markdown" in formats:
        (out_dir / "report.md").write_text(to_markdown(report), encoding="utf-8")
        written.append(str(out_dir / "report.md"))
    return written


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--mode", default="assist", choices=["audit", "assist", "autonomous"])
    ap.add_argument("--scope")
    ap.add_argument("--discover")
    for name in ("run", "compare", "quality", "duplicates", "boundaries", "coverage", "mutations", "changed-file", "blocked", "pending"):
        ap.add_argument(f"--{name}", action="append")
    ap.add_argument("--formats", default="markdown,json")
    args = ap.parse_args()
    report = build(args)
    for p in write(report, Path(args.out_dir), args.formats.split(",")):
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
