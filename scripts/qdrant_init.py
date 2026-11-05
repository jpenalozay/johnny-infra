#!/usr/bin/env python3
"""qdrant_init.py — memoria transversal local en Qdrant (ADR-0008/0009).

Principios de acceso y particionado:
- Payload PARTICIONADO por `project_id` (tenant) + `area_ids[]` (pertenencia múltiple)
  + `tipo` + `estado` + `ref` (identificador canónico del artefacto en state.db).
- Índices de payload `keyword` en project_id, tipo y area_ids para filtros rápidos.
- Acceso por SCOPE: toda consulta exige `--project` (y opcionalmente `--area` calificada).
  Sin `--project` no se sirve. NOTA HONESTA: esta regla es DISCIPLINAR (nivel CLI), no
  enforcement del servidor. La frontera de seguridad real es la API key + bind loopback
  (monousuario); Qdrant no tiene auth por-tenant sin colecciones separadas (ADR-0009).

Uso:
  ... qdrant_init.py create                       # crea colección + índices
  ... qdrant_init.py ingest [--project X]         # carga state.db (por defecto johnny-engineering)
  ... qdrant_init.py search "texto" --project X [--area gobernanza]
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

# Proyectos conocidos (para stats). state.db es la BD de ingeniería de johnny-engineering;
# otros proyectos tendrán su propia fuente e ingest con --project.
PROJECTS = ("johnny-engineering", "irene", "jch", "creinfor")

# Caché del modelo de embeddings dentro del proceso (evita recargar ONNX por llamada)
_MODEL = None


def _get_model():
    global _MODEL
    if _MODEL is None:
        from fastembed import TextEmbedding
        _MODEL = TextEmbedding(model_name=MODEL)
    return _MODEL


def client() -> QdrantClient:
    return QdrantClient(url=URL, api_key=API_KEY)


def _embed(texts: list[str]):
    return list(_get_model().embed(texts))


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

    # Particionamiento lógico: índices de payload para filtros rápidos (incl. area_ids)
    for field in ("project_id", "tipo", "area_ids"):
        c.create_payload_index(
            collection_name=COLLECTION,
            field_name=field,
            field_schema=PayloadSchemaType.KEYWORD,
        )
    print("[ok] índices de payload: project_id, tipo, area_ids (keyword)")


def _rows(c: QdrantClient, project_id: str):
    """Recolecta documentos indexables de state.db con payload particionado."""
    import sqlite3
    con = sqlite3.connect(STATE_DB)
    con.row_factory = sqlite3.Row
    rows = []

    for r in con.execute("SELECT id, resumen, origen, estado FROM solicitudes"):
        rows.append({
            "texto": f"Solicitud {r['id']}: {r['resumen']} (origen {r['origen'] or '?'})",
            "payload": {"project_id": project_id, "area_ids": ["solicitudes"],
                        "tipo": "solicitud", "estado": r["estado"], "ref": r["id"]},
        })

    for r in con.execute("SELECT id, dominio, estado, descripcion FROM requisitos"):
        rows.append({
            "texto": f"Requisito {r['id']} [{r['dominio']}]: {r['descripcion']}",
            "payload": {"project_id": project_id,
                        "area_ids": ["requisitos", r["dominio"].lower()],
                        "tipo": "requisito", "estado": r["estado"], "ref": r["id"]},
        })

    for r in con.execute("SELECT id, titulo, status FROM adrs"):
        rows.append({
            "texto": f"ADR {r['id']}: {r['titulo']}",
            "payload": {"project_id": project_id, "area_ids": ["adr", "decisiones"],
                        "tipo": "adr", "estado": r["status"], "ref": r["id"]},
        })

    for r in con.execute("SELECT id, tipo, seccion, contenido FROM documentos"):
        # ref canónico: doc-<id>. area_ids SOLO por su tipo específico (sin tag global 'docs',
        # que convertiría 'docs' en lectura global — hallazgo décimo hombre P1).
        rows.append({
            "texto": f"[{r['tipo']}] {r['seccion'] or ''}: {r['contenido'][:800]}",
            "payload": {"project_id": project_id, "area_ids": [r["tipo"]],
                        "tipo": "documento", "estado": None, "ref": f"doc-{r['id']}"},
        })

    con.close()
    return rows


def ingest(c: QdrantClient, project_id: str) -> None:
    import uuid
    rows = _rows(c, project_id)
    textos = [r["texto"] for r in rows]
    embeds = _embed(textos)
    points = [{
        # Qdrant exige ID entero o UUID; UUID v5 determinista del ref → estable entre re-ingestas
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, r["payload"]["ref"])),
        "vector": v.tolist(),
        "payload": r["payload"],
    } for r, v in zip(rows, embeds)]
    c.upsert(collection_name=COLLECTION, points=points)
    print(f"[ok] {len(points)} documentos de state.db indexados (project={project_id})")


def _require_scope(project_id: str | None, area: str | None) -> Filter:
    """Scope disciplinar: exige --project; --area debe ir calificada por --project.

    (No es enforcement de servidor — ver docstring. Evita el cruce de tenants: el área
    solo filtra DENTRO del proyecto ya acotado.)
    """
    if project_id is None:
        print("ERROR: acceso por scope — toda consulta exige --project "
              "(--area es opcional y debe ir acompañada de --project).", file=sys.stderr)
        sys.exit(2)
    must = [FieldCondition(key="project_id", match=MatchValue(value=project_id))]
    if area:
        must.append(FieldCondition(key="area_ids", match=MatchAny(any=[area])))
    return Filter(must=must)


def search(c: QdrantClient, consulta: str, project_id: str | None, area: str | None,
           score_threshold: float = 0.30) -> None:
    vec = _embed([consulta])[0].tolist()
    qfilter = _require_scope(project_id, area)
    res = c.query_points(
        collection_name=COLLECTION,
        query=vec,
        limit=5,
        query_filter=qfilter,
        score_threshold=score_threshold,
    ).points
    scope = f"project={project_id}" + (f" / area={area}" if area else "")
    print(f"consulta: '{consulta}'  [scope={scope}]  → {len(res)} resultados (score≥{score_threshold})")
    for p in res:
        ppl = p.payload
        print(f"  · {ppl.get('ref')} ({ppl.get('tipo')}/{ppl.get('estado') or '-'}) "
              f"areas={ppl.get('area_ids')}  score={p.score:.4f}")


def stats(c: QdrantClient) -> None:
    info = c.get_collection(COLLECTION)
    print(f"colección: {COLLECTION}")
    print(f"  puntos: {info.points_count}")
    print(f"  dims: {info.config.params.vectors.size}, distancia: {info.config.params.vectors.distance}")
    for p in PROJECTS:
        n = c.count(collection_name=COLLECTION,
                    count_filter=Filter(must=[FieldCondition(key="project_id", match=MatchValue(value=p))])).count
        if n:
            print(f"  partición {p}: {n} puntos")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["create", "ingest", "search", "stats"])
    ap.add_argument("query", nargs="?", default="", help="texto a buscar (solo 'search')")
    ap.add_argument("--project", type=str, help="project_id (obligatorio para search/ingest)")
    ap.add_argument("--area", type=str, help="area_id (debe ir con --project)")
    ap.add_argument("--score", type=float, default=0.30, help="umbral de score (search)")
    args = ap.parse_args()

    c = client()
    if args.cmd == "create":
        create_collection(c)
    elif args.cmd == "ingest":
        create_collection(c)
        ingest(c, args.project or "johnny-engineering")
    elif args.cmd == "search":
        search(c, args.query, args.project, args.area, args.score)
    elif args.cmd == "stats":
        stats(c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
