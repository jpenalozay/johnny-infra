#!/usr/bin/env python3
"""qdrant_init.py — memoria transversal local en Qdrant (ADR-0008).

Principios de acceso y particionado:
- Payload PARTICIONADO por `project_id` (tenant) + `area_ids[]` (pertenencia múltiple)
  + `tipo` (solicitud/requisito/adr/documento) + `estado`.
- Índices de payload en `project_id` y `tipo` para filtros rápidos (particionamiento lógico).
- Acceso RESTRINGIDO: toda consulta DEBE traer `project_id` (o `area_ids`); sin scope → no
  se sirve (sin leakage). La API key además restringe el plano de control.

Uso:
  /home/jlpy/johnny/qdrant-venv/bin/python scripts/qdrant_init.py create          # crea colección + índices
  ... qdrant_init.py ingest                                                    # carga state.db completo
  ... qdrant_init.py search "texto" --project johnny-engineering [--area gobernanza]
  ... qdrant_init.py stats
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    Filter,
    FieldCondition,
    MatchValue,
    MatchAny,
    PayloadSchemaType,
)

ROOT = Path(__file__).resolve().parent.parent
STATE_DB = ROOT / "state.db"

# --- clave (lee env o qdrant/.env) ---
API_KEY = os.environ.get("QDRANT__SERVICE__API_KEY") or os.environ.get("QDRANT_API_KEY")
_ENV_FILE = ROOT / "qdrant" / ".env"
if not API_KEY and _ENV_FILE.exists():
    for line in _ENV_FILE.read_text().splitlines():
        if line.startswith("QDRANT__SERVICE__API_KEY="):
            API_KEY = line.split("=", 1)[1]
            break
API_KEY = API_KEY or "cambia-esta-clave"

URL = "http://127.0.0.1:6333"
COLLECTION = "memoria_transversal"
DIM = 384
MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# Proyectos/áreas canónicas (crecerá con nuevos proyectos)
PROJECTS = ("johnny-engineering", "irene", "jch", "creinfor")


def client() -> QdrantClient:
    return QdrantClient(url=URL, api_key=API_KEY)


def _embed(texts: list[str]):
    from fastembed import TextEmbedding
    model = TextEmbedding(model_name=MODEL)
    return list(model.embed(texts))


def create_collection(c: QdrantClient) -> None:
    existing = {col.name for col in c.get_collections().collections}
    if COLLECTION in existing:
        print(f"[ok] colección '{COLLECTION}' ya existe")
    else:
        c.create_collection(
            collection_name=COLLECTION,
            vectors_config=VectorParams(size=DIM, distance=Distance.COSINE),
        )
        print(f"[ok] colección '{COLLECTION}' creada (dim={DIM}, cosine)")

    # Particionamiento lógico: índices de payload para filtros rápidos
    for field in ("project_id", "tipo"):
        c.create_payload_index(
            collection_name=COLLECTION,
            field_name=field,
            field_schema=PayloadSchemaType.KEYWORD,
        )
    print("[ok] índices de payload: project_id, tipo (keyword)")


def _rows(c: QdrantClient):
    """Recolecta documentos indexables de state.db con payload particionado."""
    import sqlite3
    con = sqlite3.connect(STATE_DB)
    con.row_factory = sqlite3.Row
    rows = []

    for r in con.execute("SELECT id, resumen, origen, estado FROM solicitudes"):
        rows.append({
            "id": f"SOL-{r['id']}",
            "texto": f"Solicitud {r['id']}: {r['resumen']} (origen {r['origen'] or '?'})",
            "payload": {"project_id": "johnny-engineering", "area_ids": ["solicitudes"],
                        "tipo": "solicitud", "estado": r["estado"], "ref": r["id"]},
        })

    for r in con.execute("SELECT id, dominio, estado, descripcion FROM requisitos"):
        rows.append({
            "id": f"REQ-{r['id']}",
            "texto": f"Requisito {r['id']} [{r['dominio']}]: {r['descripcion']}",
            "payload": {"project_id": "johnny-engineering",
                        "area_ids": ["requisitos", r["dominio"].lower()],
                        "tipo": "requisito", "estado": r["estado"], "ref": r["id"]},
        })

    for r in con.execute("SELECT id, titulo, status FROM adrs"):
        rows.append({
            "id": f"ADR-{r['id']}",
            "texto": f"ADR {r['id']}: {r['titulo']}",
            "payload": {"project_id": "johnny-engineering", "area_ids": ["adr", "decisiones"],
                        "tipo": "adr", "estado": r["status"], "ref": r["id"]},
        })

    for r in con.execute("SELECT id, tipo, seccion, contenido FROM documentos"):
        rows.append({
            "id": f"DOC-{r['id']}",
            "texto": f"[{r['tipo']}] {r['seccion'] or ''}: {r['contenido'][:800]}",
            "payload": {"project_id": "johnny-engineering", "area_ids": [r["tipo"], "docs"],
                        "tipo": "documento", "estado": None, "ref": r["tipo"]},
        })

    con.close()
    return rows


def ingest(c: QdrantClient) -> None:
    import uuid
    rows = _rows(c)
    textos = [r["texto"] for r in rows]
    embeds = _embed(textos)
    points = [{
        # Qdrant exige ID entero o UUID; UUID determinista (v5) del ref → estable entre re-ingestas
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, r["payload"]["ref"])),
        "vector": v.tolist(),
        "payload": r["payload"],
    } for r, v in zip(rows, embeds)]
    c.upsert(collection_name=COLLECTION, points=points)
    print(f"[ok] {len(points)} documentos de state.db indexados con payload particionado")


def _require_scope(project_id: str | None, area: str | None) -> Filter:
    """Acceso restringido: exige un scope (project_id o area) para no servir sin contexto."""
    if project_id is None and area is None:
        raise SystemExit("ERROR: acceso restringido — toda consulta debe indicar "
                         "--project o --area (sin scope no se sirve).")
    must = []
    if project_id:
        must.append(FieldCondition(key="project_id", match=MatchValue(value=project_id)))
    if area:
        must.append(FieldCondition(key="area_ids", match=MatchAny(any=[area])))
    return Filter(must=must)


def search(c: QdrantClient, consulta: str, project_id: str | None, area: str | None) -> None:
    from fastembed import TextEmbedding
    model = TextEmbedding(model_name=MODEL)
    vec = list(model.embed([consulta]))[0].tolist()
    qfilter = _require_scope(project_id, area)
    res = c.query_points(collection_name=COLLECTION, query=vec, limit=5, query_filter=qfilter).points
    scope = f"project={project_id}" if project_id else f"area={area}"
    print(f"consulta: '{consulta}'  [scope={scope}]  → {len(res)} resultados")
    for p in res:
        ppl = p.payload
        print(f"  · {ppl.get('ref')} ({ppl.get('tipo')}/{ppl.get('estado') or '-'}) "
              f"areas={ppl.get('area_ids')}  score={p.score:.4f}")


def stats(c: QdrantClient) -> None:
    info = c.get_collection(COLLECTION)
    print(f"colección: {COLLECTION}")
    print(f"  puntos: {info.points_count}")
    print(f"  dims: {info.config.params.vectors.size}, distancia: {info.config.params.vectors.distance}")
    # conteo por tenant (particiones)
    for p in PROJECTS:
        n = c.count(collection_name=COLLECTION,
                    count_filter=Filter(must=[FieldCondition(key="project_id", match=MatchValue(value=p))])).count
        if n:
            print(f"  partición {p}: {n} puntos")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["create", "ingest", "search", "stats"])
    ap.add_argument("query", nargs="?", default="", help="texto a buscar (solo 'search')")
    ap.add_argument("--project", type=str, help="filtrar por project_id")
    ap.add_argument("--area", type=str, help="filtrar por area_id")
    args = ap.parse_args()

    c = client()
    if args.cmd == "create":
        create_collection(c)
    elif args.cmd == "ingest":
        create_collection(c)
        ingest(c)
    elif args.cmd == "search":
        search(c, args.query, args.project, args.area)
    elif args.cmd == "stats":
        stats(c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
