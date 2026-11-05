#!/usr/bin/env python3
"""notify.py — alertas por Telegram (Bot API) y por la laptop (Johnny).

Lee el token de Telegram y las claves del .env de Hermes SIN imprimirlas.
La laptop se alerta con notify-send (con DISPLAY/XAUTHORITY explícitos) o, si no
hay herramienta de escritorio, se deja un archivo en pending/ como cola durable.

Uso:
    python3 scripts/notify.py "mensaje" [--telegram] [--laptop] [--pending]
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path.home()
ENV = HOME / "johnny" / "hermes-home" / ".env"
ROOT = Path(__file__).resolve().parent.parent
PENDING = ROOT / "pending"

DISPLAY = os.environ.get("DISPLAY", ":1")
XAUTHORITY = os.environ.get("XAUTHORITY", "/run/user/1000/gdm/Xauthority")
DEFAULT_CHAT = os.environ.get("JOHNNY_ALERT_CHAT", "957410731")


def read_env() -> dict[str, str]:
    values: dict[str, str] = {}
    if not ENV.exists():
        return values
    for raw in ENV.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def send_telegram(text: str, chat_id: str | None = None) -> tuple[bool, str]:
    env = read_env()
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    if len(token) < 20:
        return False, "sin TELEGRAM_BOT_TOKEN en .env"
    chat = chat_id or DEFAULT_CHAT
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            body = r.read().decode("utf-8", "replace")
            ok = '"ok":true' in body
            return ok, ("enviado" if ok else body[:200])
    except (urllib.error.URLError, urllib.error.HTTPError) as e:
        return False, f"error Telegram: {e}"


def send_laptop(text: str) -> tuple[bool, str]:
    env = {**os.environ, "DISPLAY": DISPLAY, "XAUTHORITY": XAUTHORITY}
    for name, cmd in (
        ("notify-send", ["notify-send", "-u", "normal", "Johnny", text]),
        ("zenity", ["zenity", "--notification", "--text", text]),
    ):
        try:
            r = subprocess.run(cmd, env=env, timeout=6,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if r.returncode == 0:
                return True, name
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return False, "sin herramienta de escritorio (notify-send/zenity no instalados)"


def write_pending(text: str) -> Path:
    PENDING.mkdir(exist_ok=True)
    import time
    p = PENDING / f"alerta-{int(time.time())}.md"
    p.write_text(f"# Alerta pendiente\n\n{text}\n", encoding="utf-8")
    return p


def notify(text: str, telegram: bool = True, laptop: bool = True, pending: bool = True) -> dict:
    result: dict = {}
    if telegram:
        ok, msg = send_telegram(text)
        result["telegram"] = msg
    if laptop:
        ok, msg = send_laptop(text)
        result["laptop"] = msg
        if not ok and pending:
            p = write_pending(text)
            result["pending"] = str(p)
    elif pending:
        p = write_pending(text)
        result["pending"] = str(p)
    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("uso: notify.py \"mensaje\" [--telegram] [--laptop] [--pending]")
        sys.exit(2)
    text = sys.argv[1]
    flags = sys.argv[2:]
    t = "--telegram" in flags or not flags
    l = "--laptop" in flags or not flags
    p = "--pending" in flags
    r = notify(text, telegram=t, laptop=l, pending=p)
    for k, v in r.items():
        print(f"{k}: {v}")
