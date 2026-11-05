# Operaciones (despliegue, servicios, respaldo)

> Cómo operar el stack Johnny en la laptop. Sin sudo (todo con systemd `--user`).

## Servicios (systemd user)

| Servicio | Qué es | Puerto |
|---|---|---|
| `hermes-gateway-36831130.service` | Gateway de Hermes (agente + API 8642) | 8642 |
| `johnny-orb.service` | El orbe (voz + cara + enrutador) | — |
| `johnny-docs.service` | Sitio estático de documentación | **7000** |
| `johnny-docs-agent.timer` | Agente de docs (spec-driven) cada 15 min | — |

Todos viven en `~/.config/systemd/user/`.

## Agente de documentación y alertas

- `scripts/docs_agent.py` (amarrado a DeepSeek): `scan` → `analyze` → propone o pide decisión.
- `scripts/audit.py`: event log append-only en `trace.db` (SQLite, tamper-evident). `verify` chequea.
- `scripts/notify.py`: alertas por **Telegram** (Bot API) + **laptop** (`notify-send`/`zenity`).
- Si el agente necesita decidir algo, te **pregunta por Telegram** y deja el evento en `trace.db` + cola `pending/`.
- ⚠️ La alerta de laptop requiere `libnotify-bin` (no instalado). Para activarla:
  `sudo apt install libnotify-bin`. Hasta entonces, las alertas de laptop caen a `pending/`.

## Patrón de encendido/apagado (el mismo para todo)

El estado es un **toggle persistente**, controlado por dos scripts en `/home/jlpy/johnny/orb/`:

- **`on`** → `systemctl --user enable --now <servicios>` — enciende y deja que vuelvan en el próximo inicio de sesión.
- **`off`** (la "X" de Yony) → `systemctl --user disable --now <servicios>` — apaga y deshabilita; **no vuelven solos**.

Ningún servicio arranca "por defecto" si fue apagado con `off`. Para apagar TODO de golpe:
presionar la X en Yony (o ejecutar `/home/jlpy/johnny/orb/off`).

## Documentación en línea

- URL (dentro de la tailnet, cifrada por WireGuard): `http://100.80.27.82:7000`
- El servicio sirve el **HTML estático buildado** en `docs/site/` (no los `.md` crudos).
- No requiere `tailscale serve` ni HTTPS (el cifrado ya lo da WireGuard).

### Rebuildear el sitio tras cambiar los `.md`

El sitio NO se actualiza solo: hay que **buildear** con MkDocs y reiniciar el servicio.

```bash
# 1. (una vez) crear venv persistente con mkdocs
uv venv --python 3.12 ~/johnny/mkdocs-venv
uv pip install --python ~/johnny/mkdocs-venv/bin/python mkdocs mkdocs-material

# 2. buildear
cd ~/Documents/otros/johnny-infra
~/johnny/mkdocs-venv/bin/mkdocs build

# 3. reiniciar el servicio para servir el nuevo build
systemctl --user restart johnny-docs.service
```

> Nota: el primer venv de mkdocs se creó en `/tmp` (efímero). Usar `~/johnny/mkdocs-venv` para que persista.

## Respaldos

- La documentación fuente (`docs/*.md`, `adr/`, `mkdocs.yml`) es la fuente de verdad → versionar en git.
- El `site/` buildado es derivado → no versionar (se regenera).
- Pendiente (ver `STACK_AGENTICO_ANALISIS.md` §9): respaldos de Neo4j/Postgres/SQLite cuando existan.

## Observabilidad / seguridad

- Los servicios escuchan en `0.0.0.0` pero la máquina está detrás de NAT + Tailscale → solo alcanzable por LAN y tailnet.
- No exponer puertos a internet (no abrir en el router). Usar Tailscale.
