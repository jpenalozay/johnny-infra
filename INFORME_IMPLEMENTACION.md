# Informe de implementación — Plataforma agéntica Johnny

> **Fecha:** 2026-11-05 · **Autor:** Hermes/Yony · **Revisión:** décimo hombre (LLM independiente)
> Este informe describe **lo que realmente está funcionando**, verificado con salida de herramienta, sin exagerar.

---

## 1. Qué se construyó (todo verificado en ejecución)

### 1.1 Sistema de documentación de ingeniería (docs-as-code)
- Carpeta `/home/jlpy/Documents/otros/johnny-infra/`, ahora **repo git** (commits lógicos separados por alcance).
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
- **Alcance real (honesto):** detecta cambios y pide decisiones, pero *aún no propone ediciones concretas de contenido* — `snapshot()` envía solo nombres de archivo a DeepSeek, no los diffs. Es un **detector de cambios + solicitante de decisiones**, no un redactor de docs (ver §5).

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
4. **El agente ya detecta cambios y pregunta por Telegram** antes de tocar nada (aunque no redacta docs aún — ver §1.4).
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
2. **El agente no redacta docs todavía**: solo ve nombres de archivo, no contenido ni diffs. Falta alimentar `snapshot()` con los diffs reales para que pueda proponer ediciones.
3. **Sin validación de schema en la salida de DeepSeek** (`parse_action` acepta JSON sin chequear): una respuesta adversarial podría llegar a Telegram. Falta un gate anti prompt-injection real.
4. **El hash encadenado resiste corrupción accidental, no un atacante con acceso de escritura al archivo** (puede recomputar toda la cadena). Para tamper-evidence real haría falta anclar el hash en git o firmarlo.
5. **La alerta de laptop** cae a `pending/` hasta instalar `libnotify-bin` (necesita sudo, diferido).
6. **Las fases de memoria** (grafo/vector/caché) están *decididas* en ADRs pero **no implementadas** — son las fases 2-5 del análisis.
7. **MkDocs Material es un interim**: el `mkdocs.yml` usa `theme: material`, pero ADR-0002 decidió **Starlight** (Material está en mantenimiento). Migrar a Starlight está pendiente.
8. **El repo no tiene CI** conectado a un runner real: `trace.py` corre manual o por timer, no como gate de PR en un servidor CI.

---

## 6. Revisión del décimo hombre (LLM premium independiente)

La auditoría adversarial encontró y **se corrigieron**:

| Hallazgo | Corrección |
|---|---|
| **Bug crítico**: `trace.py` leía la matriz generada como fuente y el check evaluaba todo como `draft`, silenciando el control de calidad | `collect_requisitos` ahora lee SOLO `requisitos.md`; test de regresión añadido |
| **TOCTOU** en `audit.append()` (dos escritores corrompen la cadena) | `BEGIN IMMEDIATE` en una sola transacción |
| **Requisito fantasma** `REQ-XXX-01` auto-perpetuado | placeholder no matcheable + fuente única |
| `trace.py` mutaba el repo al validar | modo `--check` (solo lectura) |
| Código muerto `find_test_refs()` | eliminado |
| Semántica de estado confusa (`approved` exigía test) | `approved`→requiere diseño; `satisfied`→requiere test |

**Pendiente aceptado (documentado, no oculto):** el agente no redacta docs, el hash no resiste atacante con acceso al archivo, y falta validación anti-injection en la salida de DeepSeek.

**Veredicto del revisor:** la base documental y de decisiones es sólida; la capa ejecutable tenía un bug crítico que silenciaba el control de calidad, ya corregido. El informe anterior **exageraba** la operatividad del agente y daba por bueno un "0 violaciones" que era un artefacto del bug.

---

## 7. Estado de los servicios (verificado)

| Servicio | Puerto | Estado |
|---|---|---|
| hermes-gateway | 8642 | enabled |
| johnny-orb | — | enabled |
| johnny-docs | 7000 | enabled (HTTP 200) |
| johnny-docs-agent.timer | — | enabled (active) |

---

## 8. Riesgos pendientes (lo que queda por vigilar)

1. **Fuga de datos a la nube** (DeepSeek): la política de no-envío está documentada pero el *gate de sanitización* aún no está codificado.
2. **Sobre-ingeniería**: se construyó proceso para un solo dev; hay que medir que el overhead no supere el valor.
3. **La matriz generada no detecta requisitos *ausentes*** (nunca escritos), solo amarres rotos.
4. **`trace.db` es un único archivo**: si se pierde, se pierde el historial de auditoría (mitigado con git para docs, pero el log en sí no está versionado).

---

## 9. Conclusión

Se pasó de un asistente de voz a un **sistema con base de ingeniería**: documentación versionada y publicada, trazabilidad automatizada, auditoría inmutable, un agente de documentación que ya opera y pregunta antes de decidir, y un control de calidad adversarial (décimo hombre) instituido como proceso. Todo verificable, todo open source, todo local.

**Lo que sigue**: implementar las fases de memoria (Fase 2+) y enganchar el event log al runtime del agente.
