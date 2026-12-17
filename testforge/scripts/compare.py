#!/usr/bin/env python3
"""Compara duas execuções de run.py (antes × depois).

Uso:
    python3 compare.py ANTES.json DEPOIS.json [--out ARQUIVO]

Distingue falhas preexistentes, regressões novas, testes corrigidos,
adicionados e removidos. Uma execução bloqueada nunca é tratada como aprovada:
se qualquer lado estiver bloqueado, o veredito é "inconclusivo".
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tf_common import emit, load_json  # noqa: E402

BAD = {"falhou", "erro"}


def compare(before: dict, after: dict) -> dict:
    b, a = before.get("tests") or {}, after.get("tests") or {}
    result = {
        "before": {"label": before.get("label"), "status": before.get("status"), "counts": before.get("counts"),
                   "duration_s": before.get("duration_s"), "revision": (before.get("git") or {}).get("revision")},
        "after": {"label": after.get("label"), "status": after.get("status"), "counts": after.get("counts"),
                  "duration_s": after.get("duration_s"), "revision": (after.get("git") or {}).get("revision")},
        "falhas_preexistentes": sorted(n for n in a if a[n] in BAD and b.get(n) in BAD),
        "regressoes_novas": sorted(n for n in a if a[n] in BAD and b.get(n) not in BAD and n in b),
        "falhas_em_testes_novos": sorted(n for n in a if a[n] in BAD and n not in b),
        "corrigidos": sorted(n for n in a if b.get(n) in BAD and a[n] == "aprovado"),
        "adicionados": sorted(set(a) - set(b)),
        "removidos": sorted(set(b) - set(a)),
        "passaram_a_ser_ignorados": sorted(n for n in a if a[n] == "ignorado" and b.get(n) not in (None, "ignorado")),
    }
    if "bloqueado" in (before.get("status"), after.get("status")):
        verdict = "inconclusivo"
        reason = "execução bloqueada: " + (after.get("blocked_reason") or before.get("blocked_reason") or "")
    elif not b or not a:
        verdict = "inconclusivo"
        reason = "sem resultados por teste (JUnit XML ausente); comparar apenas contagens"
    elif result["regressoes_novas"]:
        verdict = "regressao"
        reason = f"{len(result['regressoes_novas'])} teste(s) passaram a falhar"
    elif result["removidos"]:
        verdict = "revisar"
        reason = f"{len(result['removidos'])} teste(s) removidos: confirmar que cada cenário continua representado"
    elif result["falhas_em_testes_novos"]:
        verdict = "revisar"
        reason = "testes novos falhando: defeito da aplicação ou problema do teste?"
    else:
        verdict = "sem_regressao"
        reason = "nenhum teste existente passou a falhar"
    result["verdict"] = verdict
    result["reason"] = reason
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("before")
    ap.add_argument("after")
    ap.add_argument("--out")
    args = ap.parse_args()
    r = compare(load_json(args.before), load_json(args.after))
    emit(r, args.out)
    return 0 if r["verdict"] == "sem_regressao" else 1


if __name__ == "__main__":
    sys.exit(main())
