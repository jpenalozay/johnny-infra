#!/usr/bin/env python3
"""docs_agent.py — agente de documentación, amarrado a DeepSeek.

Flujo (Spec-Driven, ver ADR-0004/0005 y 05-procesos):
  1. scan     — detecta cambios en el repo (git status/diff)
  2. analyze  — con DeepSeek, propone actualizaciones de docs o decisiones pendientes
  3. decide   — registra un evento de auditoría + alerta (Telegram + laptop) + cola pending/
  4. run      — entrada periódica: scan -> analyze -> (propone | decide | escribe draft)

NUNCA auto-commitea ni auto-edita la fuente de verdad: propone y pide aprobación.
Todas las acciones quedan en el event log (trace.db, tamper-evident).

Uso:
    python3 scripts/docs_agent.py scan
    python3 scripts/docs_agent.py analyze
    python3 scripts/docs_agent.py decide "pregunta"
    python3 scripts/docs_agent.py run
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from audit import append as audit_append
from notify import notify, read_env

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
AGENT = "docs-agent"

SYSTEM = (
    "Eres el agente de documentación de Johnny, una plataforma multi-agente self-hosted. "
    "Trabajas con docs-as-code (Markdown en git) y ADRs en formato MADR. "
    "Responde SIEMPRE en español, conciso. Nunca inventes hechos: si no sabes, dilo. "
    "Tu salida debe ser JSON válido con una de estas formas:\n"
    '{"action":"propose","files":[{"path":"...","change":"..."}],"summary":"..."}\n'
    '{"action":"decide","question":"...","summary":"..."}\n'
    '{"action":"nothing","summary":"..."}'
)


def deepseek(prompt: str, model: str | None = None) -> str:
    env = read_env()
    key = env.get("DEEPSEEK_API_KEY", "")
    if len(key) < 16:
        raise RuntimeError("falta DEEPSEEK_API_KEY en .env")
    base = (env.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").rstrip("/")
    model = model or env.get("DEEPSEEK_FAST_MODEL") or "deepseek-flash"
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.3,
        "max_tokens": 1500,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/chat/completions", data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            data = json.loads(r.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]
    except (urllib.error.URLError, urllib.error.HTTPError, KeyError, json.JSONDecodeError) as e:
        raise RuntimeError(f"DeepSeek falló: {e}") from e


def scan() -> list[str]:
    """Devuelve los archivos con cambios sin commitear (git status)."""
    if not (ROOT / ".git").exists():
        return []
    r = subprocess.run(
        ["git", "-C", str(ROOT), "status", "--porcelain"],
        capture_output=True, text=True,
    )
    changed = [line[3:] for line in r.stdout.splitlines() if line.strip()]
    return changed


def snapshot(files: list[str], limit: int = 8000) -> str:
    """Devuelve un resumen textual del estado de docs + cambios para DeepSeek."""
    parts = ["Estado de la documentación (Johnny):\n"]
    # estructura
    tree = sorted(str(p.relative_to(ROOT)) for p in DOCS.rglob("*.md"))
    parts.append("Archivos de docs:\n" + "\n".join(tree[:120]))
    # cambios
    if files:
        parts.append("\nCambios sin commitear:\n" + "\n".join(files[:80]))
    else:
        parts.append("\nSin cambios sin commitear.")
    text = "\n".join(parts)
    return text[:limit]


def parse_action(text: str) -> dict:
    """Extrae el JSON de la respuesta de DeepSeek (tolera prosa alrededor)."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        return {"action": "nothing", "summary": text[:200]}
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return {"action": "nothing", "summary": text[:200]}


def cmd_scan() -> None:
    files = scan()
    if not files:
        print("Sin cambios sin commitear.")
        return
    print(f"{len(files)} archivo(s) con cambios:")
    for f in files:
        print(f"  {f}")


def cmd_analyze() -> None:
    files = scan()
    prompt = snapshot(files)
    audit_append(AGENT, "analyze", "REPO", "johnny-infra", f"analizando {len(files)} cambios")
    print("Consultando DeepSeek…")
    try:
        raw = deepseek(prompt)
    except RuntimeError as e:
        print(f"ERROR: {e}")
        sys.exit(1)
    action = parse_action(raw)
    print(f"Acción propuesta: {action.get('action')}")
    print(f"Resumen: {action.get('summary')}")
    audit_append(AGENT, action.get("action", "nothing"), "DOCS", "johnny-infra",
                 action.get("summary", "")[:300])


def cmd_decide(question: str) -> None:
    audit_append(AGENT, "decide", "DECISION", "pending", question)
    msg = f"🤖 Johnny (docs-agent) necesita una decisión:\n\n{question}"
    result = notify(msg)
    print("Alerta enviada:")
    for k, v in result.items():
        print(f"  {k}: {v}")
    print(f"Pregunta: {question}")


def cmd_run() -> None:
    files = scan()
    audit_append(AGENT, "run", "REPO", "johnny-infra", f"scan: {len(files)} cambios")
    if not files:
        print("Sin cambios; nada que hacer.")
        return
    prompt = snapshot(files)
    try:
        raw = deepseek(prompt)
    except RuntimeError as e:
        msg = f"🤖 Johnny (docs-agent) error al analizar:\n\n{e}"
        notify(msg)
        audit_append(AGENT, "error", "REPO", "johnny-infra", str(e)[:300])
        print(f"ERROR: {e}")
        sys.exit(1)
    action = parse_action(raw)
    kind = action.get("action") or "nothing"
    summary = action.get("summary", "")
    audit_append(AGENT, kind, "DOCS", "johnny-infra", summary[:300])
    if kind == "decide":
        cmd_decide(action.get("question", summary))
    elif kind == "propose":
        msg = f"🤖 Johnny (docs-agent) propone cambios de docs:\n\n{summary}"
        notify(msg)
        for f in action.get("files", []):
            print(f"  propuesto: {f.get('path')}: {f.get('change', '')[:80]}")
        print("Propuesta enviada a revisión humana (no auto-aplicada).")
    else:
        print(f"Sin acción: {summary}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print("uso: docs_agent.py scan | analyze | decide \"q\" | run")
        sys.exit(2)
    if args[0] == "scan":
        cmd_scan()
    elif args[0] == "analyze":
        cmd_analyze()
    elif args[0] == "decide":
        if len(args) < 2:
            print("decide \"pregunta\"")
            sys.exit(2)
        cmd_decide(" ".join(args[1:]))
    elif args[0] == "run":
        cmd_run()
    else:
        print(f"comando desconocido: {args[0]}")
        sys.exit(2)
