---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + revisión de LLM independiente
---

# ADR-0006: Agente de documentación + canal de alertas

## Contexto

El flujo Spec-Driven (ADR-0004) necesita un agente que: detecte cambios, proponga
actualizaciones de docs, registre todo en auditoría, y **alerte** al usuario cuando
haya que decidir — por Telegram y/o por la laptop (Johnny).

## Decisión

1. **Agente**: `scripts/docs_agent.py`, amarrado a **DeepSeek** (clave del `.env` de Hermes).
   - Comandos: `scan` (git status), `analyze` (DeepSeek propone/decide), `decide` (alerta),
     `run` (entrada periódica: scan → analyze → proponer o pedir decisión).
   - **Nunca auto-edita ni auto-commitea**: propone y pide aprobación humana.
2. **Auditoría**: `scripts/audit.py` — event log append-only en SQLite (`trace.db`, WAL),
   con **hash encadenado** (tamper-evident). `verify` chequea integridad.
3. **Alertas**: `scripts/notify.py`:
   - **Telegram**: Bot API directa (token de `.env`), chat configurable (default 957410731).
   - **Laptop (Johnny)**: `notify-send`/`zenity` con DISPLAY/XAUTHORITY explícitos; si no hay
     herramienta, cae a cola durable `pending/`.
4. **Disparo**: `johnny-docs-agent.timer` (systemd user), cada 15 min. Se integra al ciclo
   `on`/`off` (la X de Yony lo detiene, `on` lo reactiva), como el resto del stack.

## Consecuencias

- Positivas: flujo continuo de documentación + decisión asistida por alertas, con auditoría inmutable.
- Negativas: la alerta de laptop requiere `libnotify-bin` (notify-send), que hoy no está instalado
  (necesita `sudo apt install libnotify-bin`); hasta entonces cae a `pending/`.

## Referencias

- Relacionado: ADR-0004 (método), ADR-0005 (SQLite/trazabilidad).
