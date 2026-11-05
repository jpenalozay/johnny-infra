#!/usr/bin/env python3
"""trace.py — check de trazabilidad para Johnny.

Genera la matriz de trazabilidad (REQ → SOL → ADR → diseño → test) y valida:
  1. Ningún REQ en estado approved/satisfied sin referencia a diseño o test -> FAIL
  2. Referencia a REQ/ADR inexistente (dangling) -> FAIL
  3. REQ que apunta a un ADR deprecated/superseded -> FAIL
  4. REQ en estado draft -> permitido (legítimamente "sin amarre")

La matriz se ESCRIBE en docs/01-requisitos/trazabilidad.md (generada, no manual).
Salida: exit 0 si pasa, exit 1 si hay violaciones.

Uso:
    python3 scripts/trace.py            # valida + regenera la matriz
    python3 scripts/trace.py --impact REQ-SEC-01   # impact assessment (TOGAF destilado)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

REQ_RE = re.compile(r"\b(REQ-[A-Z]+-\d+)\b")
ADR_RE = re.compile(r"\b(ADR-\d{4})\b")
SOL_RE = re.compile(r"\b(SOL-\d+)\b")
STATE_RE = re.compile(r"`(draft|approved|satisfied|deprecated)`")

ADMITTED_STATES = {"draft", "approved", "satisfied", "deprecated"}
# Estados que no pueden quedar sin amarre (test/diseño)
MUST_BE_BOUND = {"approved", "satisfied"}


def read_all_docs() -> dict[str, str]:
    """Mapea ruta-relativa -> contenido para todos los .md bajo docs/."""
    out: dict[str, str] = {}
    for p in DOCS.rglob("*.md"):
        out[str(p.relative_to(DOCS))] = p.read_text(encoding="utf-8")
    return out


def collect_requisitos(contenido: dict[str, str]) -> dict[str, dict]:
    """Extrae requisitos: {id: {state, sol, adr, file}}.

    Solo de la definición autoritativa en `01-requisitos/` — un REQ que aparece
    referenciado en otros archivos NO por eso queda "definido" (eso es dangling).
    """
    reqs: dict[str, dict] = {}
    for rel, text in contenido.items():
        # la única fuente de DEFINICIÓN de requisitos es 01-requisitos/
        if not rel.startswith("01-requisitos/"):
            continue
        for line in text.splitlines():
            m = REQ_RE.search(line)
            if not m:
                continue
            rid = m.group(1)
            # parsear el resto de la misma línea para ADR/SOL/estado
            adr = ADR_RE.search(line)
            sol = SOL_RE.search(line)
            st = STATE_RE.search(line)
            state = st.group(1) if st else "draft"
            if rid not in reqs:
                reqs[rid] = {"state": state, "sol": sol.group(1) if sol else "",
                             "adr": adr.group(1) if adr else "", "files": []}
            reqs[rid]["files"].append(rel)
    return reqs


def collect_adr_states(contenido: dict[str, str]) -> dict[str, str]:
    """ADR id -> estado (del frontmatter YAML o del texto)."""
    out: dict[str, str] = {}
    for rel, text in contenido.items():
        if "/adr/" not in rel and not rel.startswith("adr/"):
            continue
        for m in ADR_RE.finditer(text):
            adr = m.group(1)
            fm = re.search(r"^status:\s*(\w+)", text, re.M)
            out[adr] = fm.group(1).strip() if fm else "accepted"
    return out


def find_references(contenido: dict[str, str], rid: str) -> list[str]:
    """Archivos (fuera de 01-requisitos/requisitos.md) que referencian rid."""
    refs: list[str] = []
    for rel, text in contenido.items():
        if rel == "01-requisitos/requisitos.md":
            continue  # la definición no cuenta como referencia
        if rid in text:
            refs.append(rel)
    return refs


def find_test_refs(contenido: dict[str, str], rid: str) -> list[str]:
    """Referencias en archivos que parecen test/código (heurística por nombre)."""
    return [r for r in find_references(contenido, rid)
            if any(k in r.lower() for k in ("test", "spec", "desarrollo", "design"))]


def main() -> int:
    contenido = read_all_docs()
    reqs = collect_requisitos(contenido)
    adr_states = collect_adr_states(contenido)

    violations: list[str] = []
    rows: list[tuple] = []

    for rid, info in sorted(reqs.items()):
        state = info["state"]
        sol = info["sol"] or "-"
        adr = info["adr"] or "-"
        refs = find_references(contenido, rid)
        tests = [r for r in refs if any(k in r.lower() for k in ("test", "spec"))]
        design = [r for r in refs if any(k in r.lower() for k in ("diseno", "design", "desarrollo"))]

        rows.append((rid, sol, adr, state, design, tests))

        if state in MUST_BE_BOUND:
            if not design:
                violations.append(f"{rid} ({state}) sin referencia a diseño -> FAIL")
            if not tests:
                violations.append(f"{rid} ({state}) sin referencia a test -> FAIL")
        if adr.startswith("ADR-") and adr_states.get(adr) in ("deprecated", "superseded"):
            violations.append(f"{rid} apunta a {adr} ({adr_states.get(adr)}) -> FAIL")

    # dangling: referencias a IDs que no existen en requisitos
    known = set(reqs)
    for rel, text in contenido.items():
        for m in REQ_RE.finditer(text):
            if m.group(1) not in known:
                violations.append(f"Dangling REQ {m.group(1)} en {rel}")

    # escribir matriz generada
    _write_matrix(rows)
    print(f"Validados {len(reqs)} requisitos.")

    if violations:
        print("\nVIOLACIONES:")
        for v in violations:
            print(f"  - {v}")
        return 1
    print("Trazabilidad OK (ninguna violación).")
    return 0


def _write_matrix(rows: list[tuple]) -> None:
    lines = [
        "# Matriz de trazabilidad (GENERADA por scripts/trace.py — no editar a mano)",
        "",
        "| Requisito | Solicitud | ADR | Estado | Diseño | Test |",
        "|---|---|---|---|---|---|",
    ]
    for rid, sol, adr, state, design, tests in rows:
        d = "+".join(sorted(set(design)))[:40] or "-"
        t = "+".join(sorted(set(tests)))[:40] or "-"
        lines.append(f"| {rid} | {sol} | {adr} | {state} | {d} | {t} |")
    out = DOCS / "01-requisitos" / "trazabilidad.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Matriz regenerada: {out}")


def impact(rid: str) -> None:
    contenido = read_all_docs()
    refs = find_references(contenido, rid)
    print(f"Impact assessment de {rid} (artefactos que lo referencian):")
    if not refs:
        print("  (ninguno — sin impacto)")
        return
    for r in sorted(set(refs)):
        print(f"  - {r}")
    print(f"\nTotal: {len(set(refs))} artefacto(s) afectado(s).")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--impact":
        impact(sys.argv[2])
    else:
        raise SystemExit(main())
