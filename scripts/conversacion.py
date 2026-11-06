#!/usr/bin/env python3
"""conversacion.py — historial de conversación (ADR-0014): Postgres (verdad) + Valkey (hot-path).

Patrón cache-aside + write-through selectivo:
  WRITE: mensaje → INSERT Postgres (ACID) → RPUSH Valkey (fire-and-forget) + LTRIM + EXPIRE
  READ:  LRANGE Valkey (hit) → miss → SELECT Postgres (fallthrough) → re-calienta Valkey

Aislamiento por rol: Postgres vía RLS/función SECURITY DEFINER; Valkey por namespace
conv:{area_id}:{thread_id} (gobernado por el PDP). Valkey es DERIVADO y reconstruible.

Uso:
  python3 scripts/conversacion.py init --admin            # aplica schema_conversacion.sql
  python3 scripts/conversacion.py add "msg" --sub X --thread T --area A --canal telegram
  python3 scripts/conversacion.py read --sub X --thread T
  python3 scripts/conversacion.py stats --admin
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import psycopg
import redis

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_SQL = Path(__file__).resolve().parent / "schema_conversacion.sql"

PGCONN = os.environ.get("MEMORIA_DATABASE_URL",
                        "postgresql://memoria_app:memoria_app@127.0.0.1:5432/irene")
ADMIN_CONN = os.environ.get("MEMORIA_ADMIN_DATABASE_URL",
                            "postgresql://postgres:postgres@127.0.0.1:5432/irene")
VALKEY_URL = os.environ.get("VALKEY_URL", "redis://127.0.0.1:6380/0")
VALKEY_PASSWORD = os.environ.get("VALKEY_PASSWORD")

CONTROL_FILE = Path(__file__).resolve().parent / "control_access.json"

_model = None


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding(model_name="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    return _model


def _load_control() -> dict:
    if not CONTROL_FILE.exists():
        return {"personas": {}}
    return json.loads(CONTROL_FILE.read_text())


def _permitidos(sub: str) -> dict:
    p = _load_control().get("personas", {}).get(sub)
    if p is None:
        return {"areas": [], "projects": []}
    return {"areas": p.get("areas", []), "projects": p.get("projects", [])}


def _conn(admin: bool = False):
    return psycopg.connect(ADMIN_CONN if admin else PGCONN, autocommit=True)


def _valkey():
    pw = VALKEY_PASSWORD
    if not pw:
        # leer de valkey/.env
        f = ROOT / "valkey" / ".env"
        if f.exists():
            for line in f.read_text().splitlines():
                if line.startswith("VALKEY_PASSWORD="):
                    pw = line.split("=", 1)[1]
                    break
    return redis.Redis.from_url(VALKEY_URL, password=pw, decode_responses=True)


def _vkey(area_id: str, thread_id: str) -> str:
    return f"conv:{area_id}:{thread_id}"


def init() -> None:
    with _conn(admin=True) as conn:
        conn.execute(SCHEMA_SQL.read_text())
        conn.execute("GRANT EXECUTE ON FUNCTION memoria.leer_conversacion(text, text, int) TO memoria_app")
        print("[ok] schema conversación + función leer_conversacion aplicados")


def _get_area(sub: str, area: str | None) -> str:
    """Resuelve el area_id de escritura desde el PDP (fail-closed)."""
    alc = _permitidos(sub)
    if "*" in alc["areas"]:
        return area or "general"
    if area is None:
        areas = alc["areas"]
        if not areas:
            print("ERROR: identidad sin área (fail-closed)", file=sys.stderr)
            sys.exit(2)
        return areas[0]
    if area not in alc["areas"]:
        print(f"ERROR: área {area} no autorizada para {sub}", file=sys.stderr)
        sys.exit(2)
    return area


def add(contenido: str, sub: str, thread_id: str, area: str | None, canal: str, rol: str = "user") -> None:
    area_id = _get_area(sub, area)
    proj = _permitidos(sub)["projects"]
    proj = proj[0] if proj and proj[0] != "*" else "johnny-engineering"
    emb = list(_get_model().embed([contenido]))[0].tolist()

    # 1) Postgres (verdad, ACID)
    with _conn(admin=True) as conn:
        conv_id = conn.execute(
            "SELECT id FROM memoria.conversaciones WHERE area_id=%s AND thread_id=%s",
            (area_id, thread_id),
        ).fetchone()
        if conv_id is None:
            conv_id = conn.execute(
                "INSERT INTO memoria.conversaciones (area_id, project_id, canal, thread_id) "
                "VALUES (%s, %s, %s, %s) RETURNING id",
                (area_id, proj, canal, thread_id),
            ).fetchone()
        conv_id = conv_id[0]
        conn.execute(
            "INSERT INTO memoria.mensajes (conversacion_id, rol, contenido, embedding) "
            "VALUES (%s, %s, %s, %s)",
            (conv_id, rol, contenido, emb),
        )

    # 2) Valkey (hot-path, fire-and-forget, nunca bloquea)
    try:
        v = _valkey()
        key = _vkey(area_id, thread_id)
        v.rpush(key, json.dumps({"rol": rol, "contenido": contenido, "ts": time.time()}))
        v.ltrim(key, -50, -1)   # last 50
        v.expire(key, 86400)    # 24h
    except Exception as e:
        print(f"[warn] valkey no disponible (mensaje ya seguro en Postgres): {e}")

    print(f"[ok] mensaje añadido a conversación {thread_id} (área {area_id})")


def read(sub: str, thread_id: str, area: str | None) -> None:
    # cache-aside con VALIDACIÓN de scope (fail-closed): el área debe estar permitida
    # ANTES de tocar Valkey, o se filtra por namespace sin verificar quién lee.
    area_id = _get_area(sub, area)  # valida contra el PDP; sale con error si no autorizada

    msgs = []
    try:
        v = _valkey()
        msgs = v.lrange(_vkey(area_id, thread_id), 0, -1)
        msgs = [json.loads(m) for m in msgs]
    except Exception:
        msgs = []

    if msgs:
        print(f"conversación {thread_id} (área {area_id}) desde VALKEY (hot): {len(msgs)} mensajes")
    else:
        # fallthrough a Postgres (fuente de verdad, con RLS/función SECURITY DEFINER)
        with _conn(admin=False) as conn:
            res = conn.execute(
                "SELECT rol, contenido, ts, canal, area_id FROM memoria.leer_conversacion(%s, %s, 50)",
                (sub, thread_id),
            ).fetchall()
        msgs = [{"rol": r[0], "contenido": r[1], "ts": str(r[2])} for r in res]
        print(f"conversación {thread_id} desde POSTGRES (fallthrough): {len(msgs)} mensajes")

    for m in msgs[-10:]:
        print(f"  · [{m.get('rol')}] {m.get('contenido', '')[:80]}")


def stats() -> None:
    with _conn(admin=True) as conn:
        n_conv = conn.execute("SELECT COUNT(*) FROM memoria.conversaciones").fetchone()[0]
        n_msg = conn.execute("SELECT COUNT(*) FROM memoria.mensajes").fetchone()[0]
    try:
        v = _valkey()
        vk = v.dbsize()
    except Exception:
        vk = "valkey no disponible"
    print(f"conversaciones: {n_conv} convs, {n_msg} mensajes (Postgres) | valkey keys: {vk}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "add", "read", "stats"])
    ap.add_argument("contenido", nargs="?", default="")
    ap.add_argument("--sub", default="yony")
    ap.add_argument("--thread", default="default")
    ap.add_argument("--area", type=str)
    ap.add_argument("--canal", default="telegram")
    ap.add_argument("--rol", default="user")
    ap.add_argument("--admin", action="store_true")
    args = ap.parse_args()

    if args.cmd == "init":
        init()
    elif args.cmd == "add":
        add(args.contenido, args.sub, args.thread, args.area, args.canal, args.rol)
    elif args.cmd == "read":
        read(args.sub, args.thread, args.area)
    elif args.cmd == "stats":
        stats()
    return 0


if __name__ == "__main__":
    sys.exit(main())
