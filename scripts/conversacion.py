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
import re
import sys
import time
import unicodedata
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

# Proyecto por defecto para topics de Telegram auto-bindeados (ADR-0016).
TELEGRAM_PROJECT = "telegram"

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


def _vkey(chat_id, project_id: str, area_id: str, thread_id: str) -> str:
    """Clave Valkey namespaced por chat: dos grupos con el mismo thread_id no colisionan."""
    return f"conv:{chat_id}:{project_id}:{area_id}:{thread_id}"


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
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.leer_conversacion(bigint, text, text, text, int) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.add_mensaje(bigint, text, text, text, text, text, text, vector) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.add_turn_mensaje(bigint, text, text, text, text, text, vector, text, vector) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.set_resumen(bigint, text, text, timestamptz, text, text) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.resolve_topic_binding(bigint, bigint) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.bind_topic(bigint, bigint, text, text, text) TO " + role)
            conn.execute("GRANT EXECUTE ON FUNCTION memoria.bind_topic_if_absent(bigint, bigint, text, text, text) TO " + role)
        print("[ok] schema conversación + leer_conversacion/add_mensaje/set_resumen + bindings (session_user) aplicados")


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


def _resolve_proj(sub: str, project_id: str | None) -> str:
    """project_id explícito gana; si no, se deriva del scope de la identidad (ADR-0016)."""
    if project_id is not None:
        return project_id
    projs = _permitidos(sub)["projects"]
    return projs[0] if projs and projs[0] != "*" else "johnny-engineering"


def add(contenido: str, sub: str, thread_id: str, area: str | None, canal: str,
        rol: str = "user", chat_id: int = 0, project_id: str | None = None) -> None:
    area_id = _get_area(sub, area)
    proj = _resolve_proj(sub, project_id)
    emb = list(_get_model().embed([contenido]))[0].tolist()

    # escritura SECURITY DEFINER con validación de scope (session_user); no usa admin
    with _conn(sub) as conn:
        conn.execute(
            "SELECT memoria.add_mensaje(%s, %s, %s, %s, %s, %s, %s, %s::vector)",
            (chat_id, area_id, proj, thread_id, canal, rol, contenido, emb),
        )

    try:
        v = _valkey()
        key = _vkey(chat_id, proj, area_id, thread_id)
        ts = str(time.time())
        v.rpush(key, json.dumps({"rol": rol, "contenido": contenido, "ts": ts,
                                 "mac": _signar(rol, contenido, ts)}))
        v.ltrim(key, -50, -1)
        v.expire(key, WORKING_TTL)
    except Exception as e:
        print(f"[warn] valkey no disponible (mensaje seguro en Postgres): {e}")

    print(f"[ok] mensaje añadido a conversación {thread_id} (chat {chat_id}, área {area_id})")


def read(sub: str, thread_id: str, area: str | None, chat_id: int = 0,
         project_id: str | None = None) -> None:
    area_id = _get_area(sub, area)  # valida scope antes de tocar Valkey
    proj = _resolve_proj(sub, project_id)

    msgs = []
    try:
        v = _valkey()
        raw = v.lrange(_vkey(chat_id, proj, area_id, thread_id), 0, -1)
        for m in raw:
            d = json.loads(m)
            if not _validar_entrada(d):
                # entrada forjada/alterada en Valkey (poisoning): descartar TODO el hot cache
                # y caer a Postgres (única verdad), como dicta ADR-0014.
                msgs = []
                break
            d.pop("mac", None)
            msgs.append(d)
    except Exception as e:
        print(f"[warn] valkey no disponible en read (fallthrough a Postgres): {e}", file=sys.stderr)
        msgs = []

    if msgs:
        print(f"conversación {thread_id} (área {area_id}) desde VALKEY (hot): {len(msgs)} mensajes")
    else:
        with _conn(sub) as conn:
            res = conn.execute(
                "SELECT rol, contenido, ts, canal, area_id FROM memoria.leer_conversacion(%s, %s, %s, %s, 50)",
                (chat_id, proj, area_id, thread_id),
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
               resumidor=None, chat_id: int = 0, project_id: str | None = None) -> str | None:
    """Consolidación (SOTA Letta/Redis 'FIFO + recursive summary'): resume mensajes viejos.

    Devuelve el resumen, o None si no hay nada que consolidar. El resumidor es inyectable
    (por defecto usa DeepSeek; los tests pasan un lambda determinista).

    Race-safe: captura el ts del último mensaje resumido ANTES de resumir y pasa ese cutoff
    a set_resumen; un mensaje nuevo llegado durante el resumen (ts > cutoff) NO se marca.
    """
    area_id = _get_area(sub, area)
    proj = _resolve_proj(sub, project_id)
    with _conn(sub) as conn:
        res = conn.execute(
            "SELECT rol, contenido, ts FROM memoria.leer_conversacion(%s, %s, %s, %s, 1000)",
            (chat_id, proj, area_id, thread_id),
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
        conn.execute("SELECT memoria.set_resumen(%s, %s, %s, %s, %s, %s)",
                     (chat_id, thread_id, resumen, hasta_ts, proj, area_id))
    print(f"[ok] {len(viejos)} mensajes consolidados en resumen")
    return resumen


def extraer_hechos(sub: str, thread_id: str, area: str | None, extractor=None,
                   chat_id: int = 0, project_id: str | None = None) -> list:
    """Extracción automática sesión→hechos durables (SOTA Redis Agent Memory).

    El extractor devuelve una lista de {ref, contenido, tipo?}; inyectable para tests.
    """
    import memoria as memoria_mod
    area_id = _get_area(sub, area)
    proj = _resolve_proj(sub, project_id)
    with _conn(sub) as conn:
        res = conn.execute(
            "SELECT rol, contenido FROM memoria.leer_conversacion(%s, %s, %s, %s, 1000)",
            (chat_id, proj, area_id, thread_id),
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


# ─────────────────────────────────────────────────────────────────────────────
# Bindings de topics de Telegram (ADR-0016).
# ─────────────────────────────────────────────────────────────────────────────

def _slug_area(nombre: str | None) -> str:
    """Normaliza el nombre de un tema a un area_id estable y seguro (ascii, minúsculas, guiones)."""
    t = unicodedata.normalize("NFKD", nombre or "")
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    t = t.lower().strip()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    return t[:40] or "tema"


def _binding_raw(chat_id: int, thread_id: int, sub: str = "yony"):
    """Fila cruda del binding (project_id, area_id, enabled) o None si no hay fila.

    El actor `sub` es explícito (no hardcodeado): el gateway de Telegram pasa 'yony' (root).
    """
    with _conn(sub) as conn:
        return conn.execute(
            "SELECT project_id, area_id, enabled FROM memoria.resolve_topic_binding(%s, %s)",
            (chat_id, thread_id),
        ).fetchone()


def resolve_topic(chat_id: int, thread_id: int, sub: str = "yony"):
    """Devuelve (project_id, area_id) del binding, o None si no hay binding o está deshabilitado
    (fail-closed: NUNCA cae a un área global por defecto)."""
    r = _binding_raw(chat_id, thread_id, sub)
    if not r or not r[2]:  # sin fila o enabled=false → fail-closed
        return None
    return r[0], r[1]


def ensure_topic_binding(chat_id: int, thread_id: int, topic_name: str | None = None,
                         sub: str = "yony"):
    """Auto-binding determinista, atómico y auditable (ADR-0016).

    - Si el topic ya está bindeado y habilitado → devuelve su (project_id, area_id).
    - Si está bindeado pero DESHABILITADO → raise (fail-closed real: no persiste).
    - Si no existe → auto-binding atómico (INSERT ... ON CONFLICT DO NOTHING + re-lectura): el
      primer write gana el area_id y todos los concurrentes convergen al mismo (sin bifurcación).
      area_id = tg-<chat_id>-<thread_id> (único por topic: sin colisiones de slug).
    """
    r = _binding_raw(chat_id, thread_id, sub)
    if r is not None:
        if not r[2]:
            raise RuntimeError(f"topic {thread_id} (chat {chat_id}) deshabilitado (fail-closed)")
        return r[0], r[1]
    area_id = f"tg-{chat_id}-{thread_id}"
    project_id = TELEGRAM_PROJECT
    with _conn(sub) as conn:
        conn.execute(
            "SELECT memoria.bind_topic_if_absent(%s, %s, %s, %s, %s)",
            (chat_id, thread_id, topic_name, project_id, area_id),
        )
    r2 = _binding_raw(chat_id, thread_id, sub)
    if r2 is None or not r2[2]:
        raise RuntimeError(f"no se pudo bindear topic {thread_id} (fail-closed)")
    print(f"[ok] auto-binding: topic {thread_id} (chat {chat_id}) -> proyecto '{r2[0]}', área '{r2[1]}'")
    return r2[0], r2[1]


def add_telegram(chat_id: int, thread_id: int, contenido: str, rol: str = "user",
                 topic_name: str | None = None, sub: str = "yony") -> None:
    """Entrada de un mensaje de Telegram (grupo+tema): auto-bindea el topic y escribe aislado."""
    proj, area = ensure_topic_binding(chat_id, thread_id, topic_name, sub)
    add(contenido, sub, str(thread_id), area, "telegram", rol, chat_id=chat_id, project_id=proj)


def add_turn_telegram(chat_id: int, thread_id: int, user_msg: str, assistant_msg: str,
                      topic_name: str | None = None, sub: str = "yony") -> tuple[str, str]:
    """Persiste un TURNO completo (user + assistant) en una sola operación lógica.

    Resuelve el binding UNA vez y escribe ambos mensajes en la MISMA conexión, en orden
    (user → assistant): evita el turno incompleto/desordenado de dos invocaciones separadas.
    Devuelve (project_id, area_id) del binding.
    """
    user_msg = (user_msg or "").strip()
    assistant_msg = (assistant_msg or "").strip()
    if not user_msg and not assistant_msg:
        return ("", "")  # sin turno: no crear conversación vacía
    proj, area = ensure_topic_binding(chat_id, thread_id, topic_name, sub)
    tid = str(thread_id)
    # atómico: add_turn_mensaje inserta user + assistant en UNA transacción (rollback si falla uno)
    emb_user = list(_get_model().embed([user_msg]))[0].tolist() if user_msg else None
    emb_asst = list(_get_model().embed([assistant_msg]))[0].tolist() if assistant_msg else None
    with _conn(sub) as conn:
        conn.execute(
            "SELECT memoria.add_turn_mensaje(%s, %s, %s, %s, %s, %s, %s::vector, %s, %s::vector)",
            (chat_id, area, proj, tid, "telegram",
             user_msg or "", emb_user, assistant_msg or "", emb_asst),
        )
    # Valkey write-through (derivado, fire-and-forget; Postgres ya es la verdad)
    try:
        v = _valkey()
        key = _vkey(chat_id, proj, area, tid)
        for contenido, rol in ((user_msg, "user"), (assistant_msg, "assistant")):
            if not contenido:
                continue
            ts = str(time.time())
            v.rpush(key, json.dumps({"rol": rol, "contenido": contenido, "ts": ts,
                                     "mac": _signar(rol, contenido, ts)}))
        v.ltrim(key, -50, -1)
        v.expire(key, WORKING_TTL)
    except Exception as e:
        print(f"[warn] valkey no disponible (mensaje seguro en Postgres): {e}")
    print(f"[ok] turno persistido en tema {tid} (área {area})")
    return proj, area


def add_turn_voice(user_msg: str, assistant_msg: str, sub: str = "yony") -> tuple[str, str]:
    """Persiste un turno de VOZ (johnny-orb) en su área dedicada de la memoria unificada.

    Canal aparte de Telegram (ADR-0016 se extiende): chat_id=0, area 'voz-johnny-orb',
    thread 'voz', project 'johnny'. Atómico (add_turn_mensaje) + write-through a Valkey.
    Devuelve (project_id, area_id).
    """
    user_msg = (user_msg or "").strip()
    assistant_msg = (assistant_msg or "").strip()
    if not user_msg and not assistant_msg:
        return ("", "")
    project_id = "johnny"
    area_id = "voz-johnny-orb"
    tid = "voz"
    emb_user = list(_get_model().embed([user_msg]))[0].tolist() if user_msg else None
    emb_asst = list(_get_model().embed([assistant_msg]))[0].tolist() if assistant_msg else None
    with _conn(sub) as conn:
        conn.execute(
            "SELECT memoria.add_turn_mensaje(%s, %s, %s, %s, %s, %s, %s::vector, %s, %s::vector)",
            (0, area_id, project_id, tid, "voz",
             user_msg or "", emb_user, assistant_msg or "", emb_asst),
        )
    try:
        v = _valkey()
        key = _vkey(0, project_id, area_id, tid)
        for contenido, rol in ((user_msg, "user"), (assistant_msg, "assistant")):
            if not contenido:
                continue
            ts = str(time.time())
            v.rpush(key, json.dumps({"rol": rol, "contenido": contenido, "ts": ts,
                                     "mac": _signar(rol, contenido, ts)}))
        v.ltrim(key, -50, -1)
        v.expire(key, WORKING_TTL)
    except Exception as e:
        print(f"[warn] valkey no disponible (mensaje seguro en Postgres): {e}")
    print(f"[ok] turno de voz persistido (área {area_id})")
    return project_id, area_id


def cleanup_tests(real_chat_ids: list[int]) -> int:
    """Limpia bindings y conversaciones de chats de PRUEBA (uuid aleatorios), dejando los reales.

    Fail-closed: solo borra chats cuyo chat_id NO esté en real_chat_ids. Devuelve el nº de
    conversaciones + bindings eliminados. La memoria durable (entidades/chunks) no se toca:
    los hechos extraídos de tests viven bajo project/área de prueba, no se mezclan.
    """
    if not real_chat_ids:
        print("[warn] sin real_chat_ids; no se borra nada (fail-closed)", file=sys.stderr)
        return 0
    ph = ",".join(str(c) for c in real_chat_ids)
    with psycopg.connect(ADMIN_CONN, autocommit=True) as conn:
        # eliminar mensajes de conversaciones de chats de prueba, luego las conversaciones, luego bindings
        n_msg = conn.execute(
            f"DELETE FROM memoria.mensajes WHERE conversacion_id IN "
            f"(SELECT id FROM memoria.conversaciones WHERE chat_id NOT IN ({ph}))"
        ).rowcount
        n_conv = conn.execute(
            f"DELETE FROM memoria.conversaciones WHERE chat_id NOT IN ({ph})"
        ).rowcount
        n_bind = conn.execute(
            f"DELETE FROM memoria.telegram_topic_bindings WHERE chat_id NOT IN ({ph})"
        ).rowcount
    print(f"[ok] cleanup: {n_msg} mensajes, {n_conv} conversaciones, {n_bind} bindings de prueba eliminados")
    return n_conv + n_bind


def stats() -> None:
    with psycopg.connect(ADMIN_CONN, autocommit=True) as conn:
        n_conv = conn.execute("SELECT COUNT(*) FROM memoria.conversaciones").fetchone()[0]
        n_msg = conn.execute("SELECT COUNT(*) FROM memoria.mensajes").fetchone()[0]
        n_bind = conn.execute("SELECT COUNT(*) FROM memoria.telegram_topic_bindings").fetchone()[0]
    try:
        vk = _valkey().dbsize()
    except Exception:
        vk = "valkey no disponible"
    print(f"conversaciones: {n_conv} convs, {n_msg} mensajes | bindings: {n_bind} | valkey keys: {vk}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["init", "add", "read", "stats",
                                    "add-telegram", "add-turn-telegram", "add-turn-voice",
                                    "resolve-topic", "bind-topic", "cleanup-tests"])
    ap.add_argument("contenido", nargs="?", default="")
    ap.add_argument("--sub", default="yony")
    ap.add_argument("--thread", default="default")
    ap.add_argument("--area", type=str)
    ap.add_argument("--canal", default="telegram")
    ap.add_argument("--rol", default="user")
    ap.add_argument("--admin", action="store_true")
    ap.add_argument("--chat", type=int, default=0)
    ap.add_argument("--name", type=str, default=None)
    ap.add_argument("--project", type=str, default=None)
    ap.add_argument("--keep-chat", type=int, action="append", default=None,
                    help="chat_id real a conservar (repetible) en cleanup-tests")
    ap.add_argument("--assistant", type=str, default=None,
                    help="mensaje del assistant (para add-turn-telegram)")
    args = ap.parse_args()

    if args.cmd == "init":
        init()
    elif args.cmd == "add":
        add(args.contenido, args.sub, args.thread, args.area, args.canal, args.rol,
            chat_id=args.chat, project_id=args.project)
    elif args.cmd == "read":
        read(args.sub, args.thread, args.area, chat_id=args.chat, project_id=args.project)
    elif args.cmd == "add-telegram":
        add_telegram(args.chat, args.thread, args.contenido, args.rol, args.name, args.sub)
    elif args.cmd == "add-turn-telegram":
        add_turn_telegram(args.chat, args.thread, args.contenido, args.assistant or "", args.name, args.sub)
    elif args.cmd == "add-turn-voice":
        add_turn_voice(args.contenido, args.assistant or "", args.sub)
    elif args.cmd == "resolve-topic":
        r = resolve_topic(args.chat, args.thread, args.sub)
        print(r if r is not None else "SIN binding (fail-closed)")
    elif args.cmd == "bind-topic":
        ensure_topic_binding(args.chat, args.thread, args.name, args.sub)
    elif args.cmd == "cleanup-tests":
        cleanup_tests(args.keep_chat or [])
    elif args.cmd == "stats":
        stats()
    return 0


if __name__ == "__main__":
    sys.exit(main())
