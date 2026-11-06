#!/usr/bin/env python3
"""conversacion.py — historial de conversación (ADR-0014): Postgres (verdad) + Valkey (hot).

AUTORIZACIÓN: la identidad se resuelve desde session_user (rol de BD), NO de un parámetro.
El patrón cache-aside + write-through se mantiene; el read-path valida el scope antes de
tocar Valkey y el fallthrough usa la función SECURITY DEFINER leer_conversacion().

Uso:
  python3 scripts/conversacion.py init --admin
  python3 scripts/conversacion.py add "msg" --sub X --thread T --area A --canal telegram
  python3 scripts/conversacion.py read --sub X --thread T
  python3 scripts/conversacion.py stats --admin
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path

import psycopg
import redis

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_SQL = Path(__file__).resolve().parent / "schema_conversacion.sql"

ADMIN_CONN = os.environ.get("MEMORIA_ADMIN_DATABASE_URL",
                            "postgresql://postgres:postgres@127.0.0.1:5432/irene")
VALKEY_URL = os.environ.get("VALKEY_URL", "redis://127.0.0.1:6380/0")
VALKEY_PASSWORD = os.environ.get("VALKEY_PASSWORD")
# TTL del hot cache de conversación (configurable; ADR-0014 usa 24h por defecto)
WORKING_TTL = int(os.environ.get("WORKING_TTL", "86400"))
HOST, PORT, DBNAME = "127.0.0.1", "5432", "irene"

CONTROL_FILE = Path(__file__).resolve().parent / "control_access.json"
ROLE_PW_FILE = Path(__file__).resolve().parent / "role_passwords.json"

_model = None


def _role_passwords() -> dict:
    if ROLE_PW_FILE.exists():
        return json.loads(ROLE_PW_FILE.read_text())
    return {}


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


def _db_role(sub: str) -> str:
    return "memoria_" + sub.replace("-", "_")


def _conn(sub: str):
    role = _db_role(sub)
    pw = _role_passwords().get(role)
    if not pw:
        raise RuntimeError(f"rol {role} sin contraseña (ejecuta memoria.py init --admin primero)")
    return psycopg.connect(f"postgresql://{role}:{pw}@{HOST}:{PORT}/{DBNAME}", autocommit=True)


def _valkey():
    pw = VALKEY_PASSWORD
    if not pw:
        f = ROOT / "valkey" / ".env"
        if f.exists():
            for line in f.read_text().splitlines():
                if line.startswith("VALKEY_PASSWORD="):
                    pw = line.split("=", 1)[1]
                    break
    return redis.Redis.from_url(VALKEY_URL, password=pw, decode_responses=True)


def _vkey(project_id: str, area_id: str, thread_id: str) -> str:
    return f"conv:{project_id}:{area_id}:{thread_id}"


def _mac_secret() -> bytes:
    """Secreto HMAC para firmar entradas de Valkey. Reusa VALKEY_PASSWORD (ya secreto)."""
    pw = VALKEY_PASSWORD
    if not pw:
        f = ROOT / "valkey" / ".env"
        if f.exists():
            for line in f.read_text().splitlines():
                if line.startswith("VALKEY_PASSWORD="):
                    pw = line.split("=", 1)[1]
                    break
    if not pw:
        pw = "dev-mac-insecure"  # Valkey sin requirepass no debería ocurrir; el test lo cubre
    return pw.encode()


def _signar(rol: str, contenido: str, ts: str) -> str:
    """HMAC-SHA256 de una entrada. Detecta cualquier mensaje forjado en Valkey (poisoning)."""
    return hmac.new(_mac_secret(), f"{rol}|{contenido}|{ts}".encode(), hashlib.sha256).hexdigest()


def _validar_entrada(d: dict) -> bool:
    """True si la entrada tiene MAC válido (compare_digest, timing-safe)."""
    mac = d.get("mac", "")
    if not mac:
        return False
    return hmac.compare_digest(mac, _signar(d.get("rol", ""), d.get("contenido", ""), d.get("ts", "")))


def init() -> None:
    with psycopg.connect(ADMIN_CONN, autocommit=True) as conn:
        conn.execute(SCHEMA_SQL.read_text())
        for sub in _load_control()["personas"]:
            role = _db_role(sub)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.leer_conversacion(text, int) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.add_mensaje(text, text, text, text, text, text, vector) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.set_resumen(text, text, timestamptz, text, text) TO " + role)
        print("[ok] schema conversación + leer_conversacion/add_mensaje (session_user) aplicados")


def _get_area(sub: str, area: str | None) -> str:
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

    # escritura SECURITY DEFINER con validación de scope (session_user); no usa admin
    with _conn(sub) as conn:
        conn.execute(
            "SELECT memoria.add_mensaje(%s, %s, %s, %s, %s, %s, %s::vector)",
            (area_id, proj, thread_id, canal, rol, contenido, emb),
        )

    try:
        v = _valkey()
        key = _vkey(proj, area_id, thread_id)
        ts = str(time.time())
        v.rpush(key, json.dumps({"rol": rol, "contenido": contenido, "ts": ts,
                                 "mac": _signar(rol, contenido, ts)}))
        v.ltrim(key, -50, -1)
        v.expire(key, WORKING_TTL)
    except Exception as e:
        print(f"[warn] valkey no disponible (mensaje seguro en Postgres): {e}")

    print(f"[ok] mensaje añadido a conversación {thread_id} (área {area_id})")


def read(sub: str, thread_id: str, area: str | None) -> None:
    area_id = _get_area(sub, area)  # valida scope antes de tocar Valkey
    proj = _permitidos(sub)["projects"]
    proj = proj[0] if proj and proj[0] != "*" else "johnny-engineering"

    msgs = []
    try:
        v = _valkey()
        raw = v.lrange(_vkey(proj, area_id, thread_id), 0, -1)
        for m in raw:
            d = json.loads(m)
            if not _validar_entrada(d):
                # entrada forjada/alterada en Valkey (poisoning): descartar TODO el hot cache
                # y caer a Postgres (única verdad), como dicta ADR-0014.
                msgs = []
                break
            d.pop("mac", None)
            msgs.append(d)
    except Exception:
        msgs = []

    if msgs:
        print(f"conversación {thread_id} (área {area_id}) desde VALKEY (hot): {len(msgs)} mensajes")
    else:
        with _conn(sub) as conn:
            res = conn.execute(
                "SELECT rol, contenido, ts, canal, area_id FROM memoria.leer_conversacion(%s, 50)",
                (thread_id,),
            ).fetchall()
        msgs = [{"rol": r[0], "contenido": r[1], "ts": str(r[2])} for r in res]
        print(f"conversación {thread_id} desde POSTGRES (fallthrough): {len(msgs)} mensajes")

    for m in msgs[-10:]:
        print(f"  · [{m.get('rol')}] {m.get('contenido', '')[:80]}")


def _resumen_llm(texto: str) -> str:
    """Resumen vía DeepSeek (resumidor por defecto; inyectable en tests)."""
    from docs_agent import deepseek
    return deepseek("Resume en español, conciso, los hechos y decisiones de esta conversación:\n"
                    + texto[:4000])


def consolidar(sub: str, thread_id: str, area: str | None, max_recientes: int = 20,
               resumidor=None) -> str | None:
    """Consolidación (SOTA Letta/Redis 'FIFO + recursive summary'): resume mensajes viejos.

    Devuelve el resumen, o None si no hay nada que consolidar. El resumidor es inyectable
    (por defecto usa DeepSeek; los tests pasan un lambda determinista).

    Race-safe: captura el ts del último mensaje resumido ANTES de resumir y pasa ese cutoff
    a set_resumen; un mensaje nuevo llegado durante el resumen (ts > cutoff) NO se marca.
    """
    area_id = _get_area(sub, area)
    proj = _permitidos(sub)["projects"]
    proj = proj[0] if proj and proj[0] != "*" else "johnny-engineering"
    with _conn(sub) as conn:
        res = conn.execute(
            "SELECT rol, contenido, ts FROM memoria.leer_conversacion(%s, 1000)", (thread_id,)
        ).fetchall()
    msgs = [{"rol": r[0], "contenido": r[1], "ts": r[2]} for r in res]
    if len(msgs) <= max_recientes:
        print(f"[ok] nada que consolidar ({len(msgs)} mensajes <= {max_recientes})")
        return None
    viejos = msgs[:-max_recientes]
    hasta_ts = viejos[-1]["ts"]  # cutoff: el ts del último mensaje efectivamente resumido
    texto = "\n".join(f"[{m['rol']}] {m['contenido']}" for m in viejos)
    resumen = resumidor(texto) if resumidor else _resumen_llm(texto)
    with _conn(sub) as conn:
        conn.execute("SELECT memoria.set_resumen(%s, %s, %s, %s, %s)",
                     (thread_id, resumen, hasta_ts, proj, area_id))
    print(f"[ok] {len(viejos)} mensajes consolidados en resumen")
    return resumen


def extraer_hechos(sub: str, thread_id: str, area: str | None, extractor=None) -> list:
    """Extracción automática sesión→hechos durables (SOTA Redis Agent Memory).

    El extractor devuelve una lista de {ref, contenido, tipo?}; inyectable para tests.
    """
    import memoria as memoria_mod
    area_id = _get_area(sub, area)
    proj = _permitidos(sub)["projects"]
    proj = proj[0] if proj and proj[0] != "*" else "johnny-engineering"
    with _conn(sub) as conn:
        res = conn.execute(
            "SELECT rol, contenido FROM memoria.leer_conversacion(%s, 1000)", (thread_id,)
        ).fetchall()
    texto = "\n".join(f"[{r[0]}] {r[1]}" for r in res)
    hechos = extractor(texto) if extractor else []
    conflictos = []
    for h in hechos:
        conf = memoria_mod.extraer_hecho(
            sub, h["ref"], h.get("tipo", "hecho"), area_id, proj, h["contenido"]
        )
        if conf:
            conflictos.append((h["ref"], conf))
    print(f"[ok] {len(hechos)} hechos extraídos a memoria (conflictos: {len(conflictos)})")
    return hechos


def stats() -> None:
    with psycopg.connect(ADMIN_CONN, autocommit=True) as conn:
        n_conv = conn.execute("SELECT COUNT(*) FROM memoria.conversaciones").fetchone()[0]
        n_msg = conn.execute("SELECT COUNT(*) FROM memoria.mensajes").fetchone()[0]
    try:
        vk = _valkey().dbsize()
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
