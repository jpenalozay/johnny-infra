#!/usr/bin/env python3
"""generate.py — genera los .md desde state.db (proyección, living documentation).

F2 del plan (ADR-0007). Lee la BD (fuente de verdad) y produce los .md en un
directorio de salida. Los .md generados son build-artifacts: no se editan a mano.

Uso: python3 scripts/generate.py [outdir]   (default: generated/)
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
DB = ROOT / "state.db"

PRIO_ORDER = {"Must": 0, "Should": 1, "Could": 2}


def conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def gen_requisitos(c) -> str:
    rows = c.execute("SELECT * FROM requisitos ORDER BY id").fetchall()
    # agrupar por dominio en orden canónico
    order = ["SEC", "MEM", "INT", "FEAT", "NF", "GOV"]
    by_dom: dict[str, list] = {d: [] for d in order}
    for r in rows:
        by_dom.setdefault(r["dominio"], []).append(r)
    lines = ["# Requisitos", "",
             "> **Ciclo de vida:** `draft → approved → satisfied → deprecated`.",
             "> `draft` = propuesto · `approved` = diseñado · `satisfied` = probado · `deprecated` = no aplica.",
             "> Origen: `00-solicitudes/`. Este archivo es GENERADO desde `state.db` — no editar a mano.",
             "", "## Requisitos funcionales"]
    titles = {"SEC": "control de acceso", "MEM": "memoria", "INT": "no-envío-a-nube",
              "FEAT": "flujo de feature", "NF": "no funcionales", "GOV": "gobernanza"}
    for dom in order:
        rs = by_dom.get(dom, [])
        if not rs:
            continue
        if dom == "NF":
            lines.append("## Requisitos no funcionales")
        elif dom == "GOV":
            lines.append("### Dominio: gobernanza (GOV)")
        else:
            lines.append(f"### Dominio: {titles[dom]} ({dom})")
        for r in sorted(rs, key=lambda x: (PRIO_ORDER.get(x["prioridad"], 9), x["id"])):
            origen = f". Origen {r['origen_sol_id']}" if r["origen_sol_id"] else ""
            prio = f"({r['prioridad']})" if r["prioridad"] else ""
            lines.append(f"- **{r['id']}** — {r['descripcion']}{origen}. {prio} `{r['estado']}`")
        lines.append("")
    lines.append("> Generado por scripts/generate.py desde state.db (fuente de verdad).")
    return "\n".join(lines)


def gen_solicitudes(c) -> str:
    rows = c.execute("SELECT * FROM solicitudes ORDER BY id").fetchall()
    lines = ["# 00 — Solicitudes (mapeo del origen)", "",
             "> GENERADO desde state.db — no editar a mano.", "",
             "| ID | Origen | Resumen | → Requisitos |", "|---|---|---|---|"]
    for r in rows:
        reqs = [x["id"] for x in c.execute(
            "SELECT id FROM requisitos WHERE origen_sol_id=? ORDER BY id", (r["id"],))]
        lines.append(f"| {r['id']} | {r['origen'] or '-'} | {r['resumen']} | {', '.join(reqs) or '-'} |")
    lines.append("")
    lines.append("> Generado por scripts/generate.py desde state.db.")
    return "\n".join(lines)


def gen_adrs(c) -> dict[str, str]:
    import re as _re
    out = {}
    rows = c.execute("SELECT * FROM adrs ORDER BY id").fetchall()
    for r in rows:
        fm = [f"status: {r['status'] or 'accepted'}", f"date: {r['date'] or ''}",
              f"deciders: {r['deciders'] or ''}"]
        body = f"---\n" + "\n".join(fm) + "\n---\n\n" + (r["contenido"] or "") + "\n"
        # nombre canónico = '<id>-<slug>.md' con id sin 'ADR-' y título sin prefijo 'ADR-XXXX:'
        tid = r["id"].replace("ADR-", "")
        tslug = slug(_re.sub(r"^ADR-\d{4}:?\s*", "", r["titulo"] or ""))
        out[f"adr/{tid}-{tslug}.md"] = body
    return out


def gen_documentos(c) -> dict[str, str]:
    # destino clave: ruta relativa al OUTDIR (no al repo) — evita escribir fuera de outdir
    mapping = {
        "diseno": "03-diseno/diseno.md",
        "arquitectura": "02-arquitectura/arquitectura.md",
        "gobernanza": "07-gobernanza/gobernanza.md",
        "procesos": "05-procesos/procesos.md",
        "operaciones": "06-operaciones/operaciones.md",
        "desarrollo": "04-desarrollo/desarrollo.md",
        "readme": "README.md",
        "llms": "llms.txt",
    }
    out = {}
    rows = c.execute("SELECT tipo, contenido FROM documentos ORDER BY id").fetchall()
    for r in rows:
        dest = mapping.get(r["tipo"])
        if dest:
            out[dest] = r["contenido"]
    return out


def slug(t: str) -> str:
    import unicodedata
    # normaliza acentos (conversación → conversacion), colapsa guiones, ASCII seguro
    t = unicodedata.normalize("NFKD", t)
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = t.lower().replace(" ", "-")
    keep = "".join(ch for ch in t if ch.isalnum() or ch == "-")
    keep = "-".join(seg for seg in keep.split("-") if seg)
    return keep[:40]


def _generar_a(tmp: Path, c) -> None:
    """Escribe TODA la proyección a tmp (sin borrar el destino real todavía)."""
    (tmp / "01-requisitos").mkdir(parents=True, exist_ok=True)
    (tmp / "00-solicitudes").mkdir(parents=True, exist_ok=True)
    (tmp / "adr").mkdir(parents=True, exist_ok=True)
    for sub in ("02-arquitectura", "03-diseno", "04-desarrollo", "05-procesos",
                "06-operaciones", "07-gobernanza"):
        (tmp / sub).mkdir(parents=True, exist_ok=True)

    (tmp / "01-requisitos" / "requisitos.md").write_text(gen_requisitos(c), encoding="utf-8")
    (tmp / "00-solicitudes" / "solicitudes.md").write_text(gen_solicitudes(c), encoding="utf-8")
    for rel, body in gen_adrs(c).items():
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp / rel).write_text(body, encoding="utf-8")
    for rel, body in gen_documentos(c).items():
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp / rel).write_text(body, encoding="utf-8")


def main() -> int:
    # Generación ATÓMICA: escribe TODO a un directorio temporal y solo al final lo mueve al
    # destino. Nunca borra docs/adr/*.md antes de tener la proyección completa (evita pérdida
    # silenciosa si state.db está incompleto o la escritura falla a mitad).
    import shutil
    outdir = Path(sys.argv[1]) if len(sys.argv) > 1 else DOCS
    tmp = outdir.parent / (outdir.name + ".tmp-gen")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    c = conn()

    _generar_a(tmp, c)

    # verificación de round-trip ANTES del swap (fail-fast sin tocar el destino)
    c2 = conn()
    n_req_db = c2.execute("SELECT COUNT(*) FROM requisitos").fetchone()[0]
    gen_text = (tmp / "01-requisitos" / "requisitos.md").read_text(encoding="utf-8")
    n_req_gen = gen_text.count("**REQ-")
    c2.close()
    if n_req_db != n_req_gen:
        print(f"ABORTADO: round-trip DESCUADRE (BD={n_req_db}, generado={n_req_gen}); docs/ intacto.")
        shutil.rmtree(tmp, ignore_errors=True)
        return 1

    # nombres de ADRs generados (calculados ANTES del swap, cuando tmp aún los tiene)
    adr_nuevos = {p.name for p in (tmp / "adr").glob("*.md")}
    # swap: mover tmp → outdir de forma atómica (os.replace por archivo, sin borrado previo)
    outdir.mkdir(parents=True, exist_ok=True)
    for p in tmp.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(tmp)
        dest = outdir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(p, dest)
    # limpiar ADRs OBSOLETOS solo en adr/ (que generate.py regenera por completo). NO se tocan
    # directorios con archivos manuales (08-pendientes/backlog.md, 01-requisitos/trazabilidad.md,
    # templates/) que generate.py no genera.
    for p in (outdir / "adr").glob("*.md"):
        if p.name not in adr_nuevos:
            p.unlink()
    shutil.rmtree(tmp, ignore_errors=True)

    print(f"Generado en {outdir}/")
    print(f"Round-trip: REQ en BD={n_req_db}, REQ en .md generado={n_req_gen} -> OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
