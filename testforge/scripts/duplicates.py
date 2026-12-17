#!/usr/bin/env python3
"""Candidatos a duplicidade por estrutura normalizada (AST em Python, tokens em Java).

Uso:
    python3 duplicates.py MODULO [--root RAIZ] [--module-name NOME] [--out ARQUIVO]

Classificações (sempre candidatas: a decisão exige a revisão semântica de
references/audit.md):
- candidata_exata: mesmo corpo normalizado, fixtures/parâmetros, decoradores,
  contexto de classe e diretório. Indica duplicidade provável.
- parametrizacao: mesma estrutura, constantes diferentes. Cada entrada é um
  cenário distinto: consolidar via parametrização preservando todos os valores.
- equivalencia_incerta: mesmo corpo, mas contexto diferente (fixtures,
  decoradores, setUp, diretório/conftest). Manter e descrever a dúvida.
Similaridade textual ou cobertura idêntica não comprovam equivalência.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from testscan import TestCase, collect  # noqa: E402
from tf_common import emit, now_iso, rel  # noqa: E402

NOTE = "Similaridade estrutural não comprova equivalência: revisar intenção, camada, perfil, dados, fixtures, ação, resultado e efeitos persistidos (references/audit.md)."


def _member(c: TestCase) -> dict:
    return {"test": c.id, "file": c.file, "line": c.line, "name": c.name}


def _context_diff(a: TestCase, b: TestCase) -> list[str]:
    diffs = []
    if a.params != b.params:
        diffs.append(f"fixtures/parâmetros: {list(a.params)} × {list(b.params)}")
    if a.decorators != b.decorators:
        diffs.append(f"decoradores/anotações: {list(a.decorators)} × {list(b.decorators)}")
    if a.context != b.context:
        diffs.append("contexto da classe/módulo (setUp, @BeforeEach, campos, pytestmark ou base) difere")
    if a.scope != b.scope:
        diffs.append(f"diretórios diferentes ({a.scope} × {b.scope}): conftest/fixtures autouse podem divergir")
    return diffs


def find_duplicates(cases: list[TestCase], module_name: str | None = None) -> dict:
    groups = []
    by_exact: dict[tuple, list[TestCase]] = defaultdict(list)
    by_body: dict[tuple, list[TestCase]] = defaultdict(list)
    by_abstract: dict[tuple, list[TestCase]] = defaultdict(list)
    for c in cases:
        by_exact[c.key_exact].append(c)
        by_body[c.key_body].append(c)
        by_abstract[c.key_abstract].append(c)

    for members in by_exact.values():
        if len(members) > 1:
            trivial = all(m.statements <= 1 for m in members)
            groups.append({
                "classification": "candidata_exata",
                "tests": [_member(m) for m in members],
                "differences": ["apenas o nome do teste e de variáveis locais"],
                "recommendation": "Confirmar equivalência semântica; escolher o caso mais claro e propor a remoção dos demais.",
                "trivial_body": trivial,
            })

    for members in by_body.values():
        contexts = {m.key_exact for m in members}
        if len(contexts) > 1:
            first = members[0]
            other = next(m for m in members if m.key_exact != first.key_exact)
            groups.append({
                "classification": "equivalencia_incerta",
                "tests": [_member(m) for m in members],
                "differences": _context_diff(first, other),
                "recommendation": "Manter os casos. O mesmo corpo roda em contextos distintos (perfil, transação, dados); descrever a dúvida no relatório.",
            })

    for members in by_abstract.values():
        bodies = {m.body for m in members}
        if len(bodies) > 1:
            distinct = {}
            for m in members:
                distinct.setdefault(m.body, m)
            reps = list(distinct.values())
            diffs = []
            base = reps[0].constants
            for r in reps[1:]:
                pairs = [f"{x!r} → {y!r}" for x, y in zip(base, r.constants) if x != y]
                diffs.append(f"{reps[0].name} × {r.name}: {', '.join(pairs) or 'constantes em posições diferentes'}")
            groups.append({
                "classification": "parametrizacao",
                "tests": [_member(m) for m in members],
                "differences": diffs,
                "recommendation": "Compartilhar a implementação via parametrização, preservando cada entrada com identificação própria. Valores de fronteira não são duplicidade.",
            })

    order = {"candidata_exata": 0, "equivalencia_incerta": 1, "parametrizacao": 2}
    groups.sort(key=lambda g: (order[g["classification"]], g["tests"][0]["file"], g["tests"][0]["line"]))
    for n, g in enumerate(groups, 1):
        g["id"] = f"DUP-{n:03d}"
        g["module"] = module_name
        g["note"] = NOTE
    return {
        "generated_at": now_iso(),
        "module": module_name,
        "tests_analyzed": len(cases),
        "by_language": {lang: sum(1 for c in cases if c.language == lang) for lang in sorted({c.language for c in cases})},
        "groups": groups,
        "summary": {k: sum(1 for g in groups if g["classification"] == k) for k in order},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("module", help="diretório do módulo")
    ap.add_argument("--root", help="raiz do projeto para caminhos relativos (padrão: o próprio módulo)")
    ap.add_argument("--module-name")
    ap.add_argument("--out")
    args = ap.parse_args()
    module = Path(args.module).resolve()
    root = Path(args.root).resolve() if args.root else module
    data = collect(module, root)
    emit(find_duplicates(data["cases"], args.module_name or rel(module, root)), args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
