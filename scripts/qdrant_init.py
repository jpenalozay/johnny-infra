#!/usr/bin/env python3
"""qdrant_init.py — crea la colección de memoria transversal local (ADR-0008).

- Qdrant local-only (127.0.0.1:6333) con API key.
- Colección "memoria_transversal" con embeddings locales (fastembed ONNX, sin torch).
- Payload de aislamiento: project_id + session_id + area_ids[] (pertenencia múltiple).
- Modelo por defecto: multilingual (soporta español) — 384-dim.

Uso:
    /home/jlpy/johnny/qdrant-venv/bin/python scripts/qdrant_init.py            # crea colección
    ... qdrant_init.py --upsert                                          # carga ejemplos
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, VectorParams, Filter, FieldCondition, MatchValue

API_KEY = os.environ.get("QDRANT__SERVICE__API_KEY") or os.environ.get("QDRANT_API_KEY") or "cambia-esta-clave"
# Si existe qdrant/.env, usar su clave (var exacta que Qdrant lee)
_ENV_FILE = Path(__file__).resolve().parent.parent / "qdrant" / ".env"
if _ENV_FILE.exists() and "QDRANT__SERVICE__API_KEY" not in os.environ:
    for line in _ENV_FILE.read_text().splitlines():
        if line.startswith("QDRANT__SERVICE__API_KEY="):
            API_KEY = line.split("=", 1)[1]
            break
URL = "http://127.0.0.1:6333"
COLLECTION = "memoria_transversal"
DIM = 384  # dimensión del modelo paraphrase-multilingual-MiniLM-L12-v2 (fastembed)
MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def client() -> QdrantClient:
    return QdrantClient(url=URL, api_key=API_KEY)


def create_collection(c: QdrantClient) -> None:
    existing = {col.name for col in c.get_collections().collections}
    if COLLECTION in existing:
        print(f"[ok] colección '{COLLECTION}' ya existe")
        return
    c.create_collection(
        collection_name=COLLECTION,
        vectors_config=VectorParams(size=DIM, distance=Distance.COSINE),
    )
    print(f"[ok] colección '{COLLECTION}' creada (dim={DIM}, cosine)")


def upsert_ejemplos(c: QdrantClient) -> None:
    """Carga ejemplos de prueba con payload de aislamiento multitenant."""
    from fastembed import TextEmbedding

    model = TextEmbedding(model_name=MODEL)
    textos = [
        "Decisión: SQLite como fuente de verdad de ingeniería, no Postgres compartido",
        "Irene usa Postgres+pgvector en producción para su negocio",
        "Qdrant local es memoria transversal separada del plano de negocio",
        "Documentación living: la BD es la fuente y el markdown es proyección",
    ]
    payloads = [
        {"project_id": "johnny-engineering", "session_id": "auditoria-2026-11-05", "area_ids": ["gobernanza", "datos"]},
        {"project_id": "irene", "session_id": "arq-irene", "area_ids": ["negocio", "vectorial"]},
        {"project_id": "johnny-engineering", "session_id": "arq-qdrant", "area_ids": ["memoria", "vectorial"]},
        {"project_id": "johnny-engineering", "session_id": "docs", "area_ids": ["gobernanza", "docs"]},
    ]
    embeds = list(model.embed(textos))
    ids = list(range(1, len(textos) + 1))
    c.upsert(
        collection_name=COLLECTION,
        points=[{"id": i, "vector": v.tolist(), "payload": p}
                for i, v, p in zip(ids, embeds, payloads)],
    )
    print(f"[ok] {len(textos)} puntos cargados (embeddings locales, sin torch)")


def buscar(c: QdrantClient, consulta: str, project_id: str | None = None) -> None:
    """Búsqueda semántica con filtro de proyecto (sin leakage entre tenants)."""
    from fastembed import TextEmbedding

    model = TextEmbedding(model_name=MODEL)
    vec = list(model.embed([consulta]))[0].tolist()
    qfilter = None
    if project_id:
        qfilter = Filter(must=[FieldCondition(key="project_id", match=MatchValue(value=project_id))])
    res = c.query_points(
        collection_name=COLLECTION,
        query=vec,
        limit=3,
        query_filter=qfilter,
    ).points
    print(f"consulta: '{consulta}'  (filtro project_id={project_id or 'ninguno'})")
    for p in res:
        print(f"  · {p.payload.get('project_id')} / {p.payload.get('area_ids')}  score={p.score:.4f}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--upsert", action="store_true", help="cargar ejemplos")
    ap.add_argument("--search", type=str, help="consulta de prueba")
    ap.add_argument("--project", type=str, help="filtrar búsqueda por project_id")
    args = ap.parse_args()

    c = client()
    create_collection(c)
    if args.upsert:
        upsert_ejemplos(c)
    if args.search:
        buscar(c, args.search, args.project)
    return 0


if __name__ == "__main__":
    sys.exit(main())
