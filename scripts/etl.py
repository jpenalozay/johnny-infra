#!/usr/bin/env python3
"""etl.py — migra el corpus docs-as-code actual a state.db (fuente de verdad).

F1 del plan de aterrizaje (ADR-0007). Parsea los .md actuales y los carga en
el esquema normalizado. Verificación de fidelidad: cuenta lo cargado vs lo parseado.

Uso: python3 scripts/etl.py
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import mapeo  # noqa: E402  (dato puro: estados/diseños/tests por requisito)

ROOT = Path(__file__).resolve().parent.parent
# ETL lee de la SNAPSHOT congelada (corpus original), NO de docs/ que es la
# proyección que generate.py reescribe. Rompe la circularidad input=output.
DOCS = ROOT / "snapshots" / "v0.1-docs-as-code" / "docs"
DB = ROOT / "state.db"

REQ_RE = re.compile(r"\*\*(REQ-[A-Z]+-\d+)\*\*")
SOL_RE = re.compile(r"\b(SOL-\d+)\b")
ADMITTED = {"draft", "approved", "satisfied", "deprecated"}
DOMAINS = ["SEC", "MEM", "INT", "FEAT", "NF", "GOV"]


def conn():
    c = sqlite3.connect(DB)
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c


def load_schema(c):
    c.executescript((ROOT / "scripts" / "state_schema.sql").read_text(encoding="utf-8"))
    c.execute("INSERT OR REPLACE INTO schema_version(version) VALUES(1)")


def load_solicitudes(c) -> int:
    """Parsea solicitudes.md (tabla SOL). Devuelve conteo."""
    p = DOCS / "00-solicitudes" / "solicitudes.md"
    if not p.exists():
        return 0
    n = 0
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("| SOL-"):
            continue
        cells = [x.strip() for x in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        sid, origen, resumen, reqs = cells[0], cells[1], cells[2], cells[3]
        c.execute(
            "INSERT OR REPLACE INTO solicitudes(id,resumen,origen,estado) VALUES(?,?,?,'convertido')",
            (sid, resumen, origen),
        )
        n += 1
    return n


def load_requisitos(c) -> tuple[int, list]:
    """Parsea requisitos.md (líneas REQ). Devuelve (conteo, lista de (id, sol))."""
    p = DOCS / "01-requisitos" / "requisitos.md"
    if not p.exists():
        return 0, []
    n = 0
    rows = []
    for line in p.read_text(encoding="utf-8").splitlines():
        m = REQ_RE.search(line)
        if not m:
            continue
        rid = m.group(1)
        dom = rid.split("-")[1] if "-" in rid else ""
        prio = next((x for x in ("Must", "Should", "Could") if f"({x})" in line), None)
        # el estado real es el que va TRAS la prioridad, al final de la línea
        st = re.search(r"\((Must|Should|Could)\)\s*`(draft|approved|satisfied|deprecated)`\s*$", line)
        estado = st.group(2) if st else "draft"
        sol = SOL_RE.search(line)
        desc = re.sub(r"^\s*-\s*\*\*REQ-[A-Z]+-\d+\*\*\s*[—–-]\s*", "", line)
        desc = re.sub(r"\s*\.\s*Origen SOL-\d+.*$", "", desc)
        desc = re.sub(r"\s*\((Must|Should|Could)\)\s*`[^`]*`\s*$", "", desc).strip()
        desc = mapeo.descripcion_para(rid, desc)  # corrige NF truncados en la snapshot
        c.execute(
            "INSERT OR REPLACE INTO requisitos(id,dominio,prioridad,estado,descripcion,origen_sol_id,adr_id) "
            "VALUES(?,?,?,?,?,?,?)",
            (rid, dom, prio, estado, desc, sol.group(1) if sol else None, None),
        )
        rows.append((rid, sol.group(1) if sol else None))
        n += 1
    return n, rows


def _adr_paths() -> list[Path]:
    """Rutas de ADR: snapshot congelada (0000-0008) + docs/adr/ (0009-0014, creados tras la snapshot).

    Deduplica por ID de ADR; la snapshot gana (contenido original). Los ADR 0009-0014
    viven solo en docs/adr/ porque se escribieron en modo docs-as-code tras congelar la snapshot.
    """
    seen: dict[str, Path] = {}
    for d in (DOCS / "adr", ROOT / "docs" / "adr"):
        if not d.exists():
            continue
        for p in sorted(d.glob("*.md")):
            text = p.read_text(encoding="utf-8")
            m = re.search(r"\b(ADR-\d{4})\b", text)
            key = m.group(1) if m else p.stem
            seen.setdefault(key, p)
    return list(seen.values())


def load_adrs(c) -> int:
    """Parsea adr/*.md (frontmatter + contenido). Devuelve conteo."""
    n = 0
    for p in _adr_paths():
        text = p.read_text(encoding="utf-8")
        m = re.search(r"\b(ADR-\d{4})\b", text)
        if not m:
            continue
        adr = m.group(1)
        fm = re.search(r"^status:\s*(\w+)", text, re.M)
        dt = re.search(r"^date:\s*(\S+)", text, re.M)
        dc = re.search(r"^deciders:\s*(.+)$", text, re.M)
        # contenido = todo tras el frontmatter (primer --- al segundo ---)
        parts = text.split("---")
        contenido = "---".join(parts[2:]).strip() if len(parts) >= 3 else text
        titulo = contenido.split("\n", 1)[0].lstrip("# ").strip() if contenido else ""
        c.execute(
            "INSERT OR REPLACE INTO adrs(id,titulo,contenido,status,date,deciders,content_hash) "
            "VALUES(?,?,?,?,?,?,?)",
            (adr, titulo, contenido, fm.group(1) if fm else "accepted",
             dt.group(1) if dt else None, dc.group(1).strip() if dc else None,
             hashlib.sha256(contenido.encode()).hexdigest()),
        )
        n += 1
    return n


def load_documentos(c) -> int:
    """Carga la prosa larga como bloques (tipo + contenido), desde la SNAPSHOT congelada.

    (No desde docs/ proyectado: rompería la circularidad input=output y reabsorbería
    degradaciones de la proyección como si fueran fuente.)
    """
    # (ruta relativa a DOCS/snapshot, tipo)
    mapping = [
        ("03-diseno/diseno.md", "diseno"),
        ("02-arquitectura/arquitectura.md", "arquitectura"),
        ("07-gobernanza/gobernanza.md", "gobernanza"),
        ("05-procesos/procesos.md", "procesos"),
        ("06-operaciones/operaciones.md", "operaciones"),
        ("04-desarrollo/desarrollo.md", "desarrollo"),
        ("README.md", "readme"),
        ("llms.txt", "llms"),
    ]
    n = 0
    for rel, tipo in mapping:
        p = DOCS / rel
        if not p.exists():
            continue
        c.execute(
            "INSERT INTO documentos(tipo,seccion,contenido,orden) VALUES(?,'completo',?,0)",
            (tipo, p.read_text(encoding="utf-8")),
        )
        n += 1
    return n


def load_trazabilidad(c) -> int:
    """Puebla requisito_adr con el mapeo canónico dominio→ADR (de las decisiones ADR-0001..0008).

    Los cuerpos de los ADR no citan REQ-ids; la relación correcta es semántica:
    cada dominio de requisito es decidido por un ADR concreto.
    """
    # dominio de requisito -> ADR que lo decide (mapeo canónico, mantenido aquí)
    DOMINIO_ADR = {
        "SEC": "ADR-0001",   # control de acceso: stack
        "MEM": "ADR-0001",   # memoria: stack
        "INT": "ADR-0001",   # no-envío-a-nube: stack + ADR-0006
        "FEAT": "ADR-0004",  # flujo de feature: método de trabajo
        "GOV": "ADR-0004",   # gobernanza/décimo hombre: método
        "NF": "ADR-0001",    # no funcionales: stack
    }
    n = 0
    reqs = c.execute("SELECT id, dominio FROM requisitos").fetchall()
    for rid, dominio in reqs:
        adr = DOMINIO_ADR.get(dominio)
        if not adr:
            continue
        if c.execute("SELECT 1 FROM adrs WHERE id=?", (adr,)).fetchone():
            c.execute(
                "INSERT OR IGNORE INTO requisito_adr(requisito_id, adr_id) VALUES(?,?)",
                (rid, adr),
            )
            c.execute(
                "UPDATE requisitos SET adr_id=COALESCE(adr_id, ?) WHERE id=?",
                (adr, rid),
            )
            n += 1
    return n


def apply_mapeo(c) -> dict:
    """Aplica el mapeo canónico (mapeo.py): estado + diseño + test + descripción NF.

    Refleja la implementación REAL (qué artefactos existen y qué tests la verifican),
    no un estado declarado a mano. Idempotente (INSERT OR IGNORE).
    """
    reqs = c.execute("SELECT id FROM requisitos").fetchall()
    n_diseno = n_test = n_estado = 0
    for (rid,) in reqs:
        estado = mapeo.estado_para(rid)
        # solo actualiza el estado si el mapeo declara algo distinto de draft
        if estado != "draft":
            cur = c.execute("SELECT estado FROM requisitos WHERE id=?", (rid,)).fetchone()
            if cur and cur[0] != estado:
                c.execute("UPDATE requisitos SET estado=? WHERE id=?", (estado, rid))
                n_estado += 1
        for comp in mapeo.disenos_para(rid):
            r = c.execute("SELECT 1 FROM requisito_diseno WHERE requisito_id=? AND componente=?",
                          (rid, comp)).fetchone()
            if not r:
                c.execute("INSERT INTO requisito_diseno(requisito_id, componente) VALUES(?,?)",
                          (rid, comp))
                n_diseno += 1
        for tr in mapeo.tests_para(rid):
            r = c.execute("SELECT 1 FROM requisito_test WHERE requisito_id=? AND test_ref=?",
                          (rid, tr)).fetchone()
            if not r:
                c.execute("INSERT INTO requisito_test(requisito_id, test_ref) VALUES(?,?)",
                          (rid, tr))
                n_test += 1
    return {"estado": n_estado, "diseno": n_diseno, "test": n_test}


def main() -> int:
    # Guard contra la deriva auditoría↔estado: el ETL es migración ÚNICA.
    # Re-ejecutarlo resetea state.db y borra enlaces que trace.db conserva.
    # Solo con --force se permite reconstruir desde la snapshot.
    if DB.exists() and "--force" not in sys.argv:
        print("ERROR: state.db ya existe. El ETL es migración única (F1); "
              "re-ejecutarlo resetea enlaces y rompe la trazabilidad. "
              "Usa --force SOLO para reconstruir desde la snapshot congelada.")
        return 2
    if "--force" in sys.argv:
        for suf in ("", "-wal", "-shm"):
            p = Path(str(DB) + suf)
            if p.exists():
                p.unlink()
        print("state.db reconstruido desde snapshot (--force).")
    c = conn()
    load_schema(c)
    n_sol = load_solicitudes(c)
    n_req, _ = load_requisitos(c)
    n_adr = load_adrs(c)
    n_doc = load_documentos(c)
    n_traz = load_trazabilidad(c)
    mapeo_res = apply_mapeo(c)
    c.commit()

    # verificación
    c2 = conn()
    counts = {
        "solicitudes": c2.execute("SELECT COUNT(*) FROM solicitudes").fetchone()[0],
        "requisitos": c2.execute("SELECT COUNT(*) FROM requisitos").fetchone()[0],
        "adrs": c2.execute("SELECT COUNT(*) FROM adrs").fetchone()[0],
        "documentos": c2.execute("SELECT COUNT(*) FROM documentos").fetchone()[0],
        "requisito_adr": c2.execute("SELECT COUNT(*) FROM requisito_adr").fetchone()[0],
        "requisito_diseno": c2.execute("SELECT COUNT(*) FROM requisito_diseno").fetchone()[0],
        "requisito_test": c2.execute("SELECT COUNT(*) FROM requisito_test").fetchone()[0],
    }
    print(f"ETL: parseados SOL={n_sol} REQ={n_req} ADR={n_adr} DOC={n_doc} TRAZ={n_traz} "
          f"MAPEO={mapeo_res}")
    print(f"BD:   cargados  {counts}")
    print(f"Fidelidad: {'OK' if (n_req, n_adr) == (counts['requisitos'], counts['adrs']) else 'DESCUADRE'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
