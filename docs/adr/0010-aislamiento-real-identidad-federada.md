---
status: accepted
date: 2026-11-05
deciders: José Luis Peñaloza (Yony), Hermes + dos revisiones de LLM independiente
---

# ADR-0010: Aislamiento real + identidad federada multicanál (destino multi-usuario)

## Contexto

La memoria transversal (ADR-0008/0009) hoy es monousuario: Qdrant local con "scope disciplinar"
a nivel de CLI, sin aislamiento real por-tenant/persona. La visión de la plataforma es multi-área
y multi-persona (empleados por área), con acceso por múltiples canales: Telegram, WhatsApp, app
propia y CLI. Qdrant **no tiene** RLS por-tenant nativo, y los canales de mensajería **no prueban
identidad**. Se requiere diseñar el aislamiento real y la identidad unificada.

## Decisión

### A. Aislamiento real (frontera externa al motor, en dos fases)

1. **Fase 1 — `memoria-gateway` (ahora):** proxy propio (FastAPI + JWT) como **único** punto de
   entrada a Qdrant. Valida el token, consulta un **PDP** (policy decision point) que resuelve los
   `area_ids[]`/`project_ids[]` permitidos, e **inyecta filtros de alcance inamovibles** en cada
   query. Fail-closed: sin permiso → deny. Ningún cliente habla directo con Qdrant.
2. **Fase 2 — pgvector/RLS (al crecer multi-usuario):** migrar la frontera a **Postgres + pgvector
   con `FORCE ROW LEVEL SECURITY`** en una instancia **dedicada** (jamás la de Irene), dejando
   Qdrant como índice de similitud pura. Solo el enforcement del motor da garantía máxima.
3. **Particionado por dominio alto** (no por persona — explotaría RAM de HNSW): colecciones por
   dominio (`memoria_irene`, `memoria_jch`, `memoria_marketing`); corte fino persona/área en el gateway.

### B. Esquema de permisos (RBAC sobre ABAC)

- `persona` — `area` (pertenencia MÚLTIPLE, `area_ids[]` desde el día uno), `rol`, `permiso`,
  `agente` (TBAC con TTL), `politica_abac` (contexto: hora/dispositivo).
- **Regla de oro:** `area_ids`/`project_ids` se escriben **al insertar**, nunca se derivan al leer.
  El payload guarda identificadores; la decisión vive en el PDP.

### C. Identidad federada multicanál (Authentik)

1. **Authentik** como única fuente de verdad de identidad (sobre Keycloak: más ligero, flows por
   canal, proxy outpost integrado). OIDC/OAuth2 como protocolo único.
2. **Estructura:** `USER` (principal, uuid estable) → `GROUP` (área/rol, multi-membership) →
   `CHANNEL_LINK` (1:N: canal, external_id, fingerprint, estado verified/pendiente/revocado).
3. **Los canales NO son identidad** — son transportes cuyo `external_id` se vincula tras una prueba
   de posesión (OTP fuera-de-banda) desde el canal FUERTE (app/CLI ya logueado):
   - Telegram = `chat_id` + `user_id` + `bot_id` (spoofable, fortaleza BAJA).
   - WhatsApp = número E.164 + `wa_id` (spoofable por SIM-swap, fortaleza BAJA-MEDIA).
   - App = OIDC + PKCE + 2FA (fortaleza ALTA — canal de origen del pairing).
   - CLI = OAuth2 Device Flow (RFC 8628) o SSH key (fortaleza ALTA).
4. **El mismo principal, por cualquier canal, ve lo mismo** (RBAC/ABAC consistente): el PEP/PDP es
   idéntico para todos. Fail-closed: canal no verificado = identidad anónima sin acceso.

## Consecuencias

- Positivas: aislamiento real (no disciplinar), identidad única federada, RBAC consistente en 4
  canales, todo open source/self-hosted/$0.
- Negativas: más componentes (gateway + IdP + control-db + PDP + conectores); el IdP es un punto
  único de confianza a blindar; los vínculos de mensajería son revocables y exigen re-verificación
  ante cambios.

## Referencias

- Extiende ADR-0009 (supera su límite honesto). Estado del arte: RLS de Postgres (pgvector),
  OIDC/OAuth2, Authentik, RFC 8628 (device flow).
- Revisión adversarial doble (aislamiento + identidad) — 2026-11-05.
