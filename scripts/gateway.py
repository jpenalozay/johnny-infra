#!/usr/bin/env python3
"""gateway.py — memoria-gateway (Fase 1, ADR-0010).

ÚNICO punto de entrada a Qdrant. Endpoints:
  POST /v1/search     {sub, query, area?, project?}  -> búsqueda con aislamiento
  GET  /v1/health     -> liveness

Aislamiento enforcing (no disciplinar):
- La identidad NO viaja en el request como área/proyecto libre; viaja un JWT firmado
  (o, en Fase 1 para testing, un header X-Gateway-Sub con un token HMAC).
- El PDP resuelve QUÉ areas/projects puede ver esa identidad.
- El scope-injector SOBREESCRIBE cualquier filtro del cliente con el alcance permitido:
  el usuario NO puede pedir otra área/proyecto que no le toque (fail-closed).

Seguridad de la frontera real (ADR-0009): Qdrant escucha loopback + API key; este gateway
es la única boca de acceso. El resto del acceso directo se asume cerrado por red/VPN.
"""
from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import jwt
import uvicorn
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue, MatchAny

import pdp  # PDP local (mismo directorio)

ROOT = Path(__file__).resolve().parent.parent
QDRANT_URL = "http://127.0.0.1:6333"
COLLECTION = "memoria_transversal"
MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# --- clave API Qdrant ---
QDRANT_API_KEY = os.environ.get("QDRANT__SERVICE__API_KEY") or os.environ.get("QDRANT_API_KEY")
_ENV = ROOT / "qdrant" / ".env"
if not QDRANT_API_KEY and _ENV.exists():
    for line in _ENV.read_text().splitlines():
        if line.startswith("QDRANT__SERVICE__API_KEY="):
            QDRANT_API_KEY = line.split("=", 1)[1]
            break

# --- secreto de firma JWT (fase 1: variable de entorno, sin hardcodear) ---
GATEWAY_SECRET = os.environ.get("GATEWAY_JWT_SECRET")
if not GATEWAY_SECRET:
    # fallback de desarrollo solo si no hay env; NO usar en producción real
    GATEWAY_SECRET = "dev-insecure-secret-cambiar-en-produccion"

app = FastAPI(title="memoria-gateway", version="0.1.0")

_model = None


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding(model_name=MODEL)
    return _model


def _qdrant() -> QdrantClient:
    return QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)


def _autenticar(sub: str, authorization: str | None) -> dict:
    """Devuelve el alcance permitido. En Fase 1 acepta sub directo SOLO si viaja un JWT válido.

    El JWT (Authorization: Bearer <jwt>) es la fuente de identidad; su 'sub' se usa contra el PDP.
    Si no hay JWT -> 401. Esto fuerza que la identidad esté firmada, no declarada por el cliente.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="falta token JWT (Authorization: Bearer)")
    token = authorization.split(" ", 1)[1]
    try:
        payload = jwt.decode(token, GATEWAY_SECRET, algorithms=["HS256"])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="token JWT inválido o expirado")
    # el 'sub' del token manda (no el del body); evita suplantación por parámetro
    sub_real = payload.get("sub")
    if not sub_real:
        raise HTTPException(status_code=401, detail="token sin sub")
    alcance = pdp.permitidos(sub_real)
    if not alcance["areas"] and not alcance["projects"]:
        raise HTTPException(status_code=403, detail="identidad sin permisos (fail-closed)")
    return {"sub": sub_real, "alcance": alcance}


class SearchReq(BaseModel):
    query: str
    area: str | None = None
    project: str | None = None


@app.get("/v1/health")
def health():
    return {"status": "ok", "service": "memoria-gateway"}


@app.post("/v1/search")
def search(req: SearchReq, authorization: str | None = Header(default=None)):
    ident = _autenticar("", authorization)
    alcance = ident["alcance"]

    # --- scope-injector: construir filtro INCLUSIVO desde el alcance permitido ---
    must = []
    projects = alcance["projects"]
    areas = alcance["areas"]

    # root (*) => sin restricción de filtro (todo)
    es_root = "*" in projects or "*" in areas
    if not es_root:
        # project solicitado por el cliente debe estar dentro de lo permitido (o ignorarlo)
        p_perm = [p for p in projects if p != "*"]
        if req.project:
            if req.project not in p_perm:
                raise HTTPException(status_code=403, detail="proyecto no autorizado")
            must.append(FieldCondition(key="project_id", match=MatchValue(value=req.project)))
        elif p_perm:
            # restringir a los proyectos permitidos (evita leakage entre tenants)
            must.append(FieldCondition(key="project_id", match=MatchAny(any=p_perm)))

        a_perm = [a for a in areas if a != "*"]
        if req.area:
            if req.area not in a_perm:
                raise HTTPException(status_code=403, detail="área no autorizada")
            must.append(FieldCondition(key="area_ids", match=MatchAny(any=[req.area])))
        elif a_perm:
            must.append(FieldCondition(key="area_ids", match=MatchAny(any=a_perm)))

    qfilter = Filter(must=must) if must else None

    vec = list(_get_model().embed([req.query]))[0].tolist()
    res = _qdrant().query_points(
        collection_name=COLLECTION, query=vec, limit=5,
        query_filter=qfilter, score_threshold=0.30,
    ).points

    return {
        "sub": ident["sub"],
        "resultados": [
            {
                "ref": p.payload.get("ref"),
                "project": p.payload.get("project_id"),
                "areas": p.payload.get("area_ids"),
                "tipo": p.payload.get("tipo"),
                "score": round(p.score, 4),
            }
            for p in res
        ],
    }


def emitir_token(sub: str, secret: str | None = None, ttl: int = 300) -> str:
    """Utilidad para generar JWT de prueba (usado por tests y CLI de emparejado)."""
    s = secret or GATEWAY_SECRET
    return jwt.encode(
        {"sub": sub, "iat": int(time.time()), "exp": int(time.time()) + ttl},
        s, algorithm="HS256",
    )


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=7600)
