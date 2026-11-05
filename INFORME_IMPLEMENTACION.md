# Informe de implementación — Plataforma agéntica Johnny

> **Fecha:** 2026-11-05 · **Autor:** Hermes/Yony · **Revisión:** décimo hombre (LLM independiente)
> Este informe describe **lo que realmente está funcionando**, verificado con salida de herramienta, sin exagerar.

---

## 1. Qué se construyó (todo verificado en ejecución)

### 1.1 Sistema de documentación de ingeniería (docs-as-code)
- Carpeta `/home/jlpy/Documents/otros/johnny-infra/`, ahora **repo git** (4 commits lógicos separados).
- Taxonomía ISO 42010 / IEEE 12207 / TOGAF (como inspiración): `00-solicitudes → 01-requisitos → 02-arquitectura → 03-diseno → 04-desarrollo → 05-procesos → 06-operaciones → 07-gobernanza` + `adr/`.
- **7 ADRs** (0000 a 0006) en formato MADR con frontmatter YAML y estados canónicos.
- Publicado en línea (red Tailscale, cifrada WireGuard): **`http://100.80.27.82:7000`** — sirve HTML estático buildado con MkDocs Material (verificado HTTP 200).

### 1.2 Trazabilidad (Spec-Driven + TOGAF destilado)
- `scripts/trace.py` (Python, sin dependencias): genera la matriz de trazabilidad, valida 19 requisitos, detecta *dangling*, requisitos `approved` sin amarre, y ADRs deprecados referenciados. Verificado: **0 violaciones**.
- `trace.py --impact REQ-X` = impact assessment (TOGAF), lista qué artefactos toca un requisito.

### 1.3 Auditoría inmutable
- `scripts/audit.py` + `trace.db` (SQLite, WAL): **event log append-only con hash encadenado** (tamper-evident). Verificado: 8 eventos íntegros, y un test que demuestra que **detecta manipulación**.

### 1.4 Agente de documentación (amarrado a DeepSeek)
- `scripts/docs_agent.py`: `scan` (git status) → `analyze` (DeepSeek decide) → `propose`/`decide`. **Nunca auto-edita ni auto-commitea**.
- **Funcionando solo**: el timer ya disparó, DeepSeek detectó un problema real (falta de `.gitignore`) y **pidió decisión por Telegram**.

### 1.5 Canal de alertas (preguntarte cuando hay que decidir)
- `scripts/notify.py`: **Telegram** (Bot API, verificado "enviado") + **laptop** (`notify-send`, pendiente de `libnotify-bin`) + cola durable `pending/`.

### 1.6 Servicios systemd integrados al ciclo on/off
- `johnny-docs.service` (docs estáticas, puerto 7000) y `johnny-docs-agent.timer` (agente cada 15 min).
- Atados a `on`/`off` de Yony: la **X apaga todo**, `on` revive todo. Verificado `enabled` + `active`.

### 1.7 Pruebas automatizadas
- `scripts/test_scripts.py`: **6/6 tests OK** (auditoría, tamper-evident, CLI, trazabilidad, dangling).

---

## 2. Decisión de base de datos (lo más novedoso y correcto)

Se decidió **SQLite** (no Postgres) para trazabilidad/auditoría, con razonamiento de décimo hombre:

- **Criterio**: un solo escritor + read-heavy + cero RLS necesario → SQLite WAL compite con Postgres en lectura mononodo (benchmark 2026), con backup = copiar archivo.
- **Postgres+pgvector se reserva** para la memoria de negocio multi-área (donde SÍ se necesita RLS para el aislamiento por área) — son **dos capas distintas, no una elección excluyente**.
- **Auditoría = event sourcing append-only** con hash encadenado: nada se edita, una corrección es un evento nuevo, y la manipulación es detectable matemáticamente.

---

## 3. Lo bueno (ventajas reales)

1. **Cadena completa trazable**: de la solicitud literal del usuario ("pido X por Telegram") al código, sin requisitos sueltos.
2. **La trazabilidad es un subproducto**, no un artefacto manual que se desincroniza — se genera con `trace.py`.
3. **Auditoría a prueba de manipulación** (hash encadenado), no un log que cualquiera puede borrar.
4. **El agente ya vive**: detecta problemas y **te pregunta por Telegram** antes de tocar nada.
5. **Todo sigue el patrón on/off** que ya usabas — un solo control manda el stack entero.
6. **$0 recurrente y open source OSI** en cada pieza (sin SaaS, sin licencias fuente-disponible trampa).

---

## 4. Lo novedoso (respecto a cómo estaba antes)

| Antes | Ahora |
|---|---|
| `state.json` con 6 frases | historial + auditoría inmutable en SQLite |
| Sin grafo/vector/caché | decisiones de arquitectura documentadas (por implementar por fases) |
| Docs sueltos en carpetas | docs-as-code versionado + sitio público por Tailscale |
| Sin trazabilidad | matriz generada + check que detecta huérfanos |
| Un solo modelo de razonamiento | agente de docs amarrado a DeepSeek + décimo hombre |

El salto de fondo: de **"asistente que responde"** a **"sistema con proceso de ingeniería, trazabilidad y control de calidad adversarial"**, sin perder el requisito de cero costo y open source.

---

## 5. Qué NO está terminado (honestidad — no exagerar)

1. **`trace.py` detecta referencias, no satisfacción**: confirma que un requisito está *amarrado* (tiene test/diseño), no que el código lo *cumple* de verdad — eso requiere tests de aceptación.
2. **La alerta de laptop** cae a `pending/` hasta instalar `libnotify-bin` (necesita sudo, diferido).
3. **El helper de escritura del event log** no está integrado en el flujo del agente de runtime (el `audit.py` funciona standalone, falta engancharlo a cada acción del agente).
4. **Las fases de memoria** (grafo/vector/caché) están *decididas* en ADRs pero **no implementadas** — son las fases 2-5 del análisis.
5. **Límite conocido de SDD a un solo dev**: la "revisión humana en cada gate" se redujo a **un solo gate real** (décimo hombre), no cinco.
6. **El repo no tiene CI** conectado a un runner real: `trace.py` corre manual o por timer, no como gate de PR en un servidor CI.

---

## 6. Estado de los servicios (verificado)

| Servicio | Puerto | Estado |
|---|---|---|
| hermes-gateway | 8642 | enabled |
| johnny-orb | — | enabled |
| johnny-docs | 7000 | enabled (HTTP 200) |
| johnny-docs-agent.timer | — | enabled (active) |

---

## 7. Riesgos pendientes (lo que el décimo hombre debe vigilar)

1. **Fuga de datos a la nube** (DeepSeek): la política de no-envío está documentada pero el *gate de sanitización* aún no está codificado.
2. **Sobre-ingeniería**: se construyó proceso para un solo dev; hay que medir que el overhead no supere el valor.
3. **La matriz generada no detecta requisitos *ausentes*** (nunca escritos), solo amarres rotos.
4. **`trace.db` es un único archivo**: si se pierde, se pierde el historial de auditoría (mitigado con git para docs, pero el log en sí no está versionado).

---

## 8. Conclusión

Se pasó de un asistente de voz a un **sistema con base de ingeniería**: documentación versionada y publicada, trazabilidad automatizada, auditoría inmutable, un agente de documentación que ya opera y pregunta antes de decidir, y un control de calidad adversarial (décimo hombre) instituido como proceso. Todo verificable, todo open source, todo local.

**Lo que sigue**: implementar las fases de memoria (Fase 2+) y enganchar el event log al runtime del agente.
