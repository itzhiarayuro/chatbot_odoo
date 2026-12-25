---
id: okf/chatbot-odoo/indice
type: index
title: Chatbot Odoo — índice documental
status: active
---

# Chatbot Odoo — índice documental

Documentación viva del repositorio `/home/mekanalisis/dev/projects/chatbot_odoo`, preparada para Obsidian bajo el esquema OKF. La auditoría se realizó sobre el estado del código disponible el **2026-11-05**.

## Alcance y lectura rápida

El repositorio es un monorepo con dos generaciones. La implementación activa es `v5/`; `v4/` permanece como generación legada y servicio separado. El stack real de `v5` es:

| Capa | Tecnología real | Evidencia |
|---|---|---|
| API y dominio | Python 3.12, FastAPI, Uvicorn, Pydantic 2 | `v5/api/requirements.txt`, `v5/api/main.py`, `v5/api/modelos.py` |
| IA | APIs HTTP compatibles con OpenAI, `httpx`, Groq/NVIDIA/OpenRouter/Cerebras configurables | `v5/api/config.py`, `v5/api/ia/rotador.py` |
| Persistencia de negocio | Google Sheets; memoria para demo/tests | `v5/api/backends/` |
| Eventos y analítica | Firestore opcional; memoria como fallback | `v5/api/eventos/` |
| ERP | Odoo XML-RPC opcional | `v5/api/backends/odoo.py` |
| Pagos | Wompi por webhook firmado; comprobante manual como modo alternativo | `v5/api/pagos/wompi.py`, `v5/api/main.py` |
| Orquestación de canales | n8n; Telegram implementado, WhatsApp todavía incompleto | `v5/n8n/`, `v5/api/canales/` |
| Panel comercial | Next.js 16 + React 19 + TypeScript; consume `/analitica/*` | `v5/panel/package.json`, `v5/panel/README.md` |
| Panel operativo | HTML/JavaScript servido por FastAPI, sin build | `v5/api/panel.py` |
| Base de datos SQL | No existe en el código actual | No hay driver, migraciones ni ORM SQL |

No hay un backend Node para el chatbot: Node.js solo participa en el frontend separado del panel comercial, cuya toolchain se declara en `v5/panel/package.json`.

## Mapa documental

- [[wiki/01-Arquitectura]] — límites, despliegue, flujo de datos, persistencia y decisiones de arquitectura.
- [[wiki/02-Modulos]] — responsabilidades de los paquetes Python, panel, n8n y tests.
- [[wiki/03-Endpoints-y-Modelos]] — contrato HTTP, autenticación, payloads, entidades y estados.
- [[wiki/04-Problemas-Conocidos]] — riesgos, pendientes y contradicciones observables en el repositorio.

## Fuentes primarias consultadas

- `v5/README.md` — descripción funcional y switches.
- `v5/api/main.py` — aplicación FastAPI y endpoints.
- `v5/api/modelos.py` — modelos de dominio y estados.
- `v5/api/backends/` — contratos de persistencia.
- `v5/api/eventos/` — eventos, atribución y analítica.
- `v5/panel/README.md` y `v5/panel/package.json` — panel Next.js.
- `v5/DESPLIEGUE.md`, `v5/PENDIENTES.md` y `PLAN_V5.md` — operación, alcance y pendientes.
- `v5/docs/adr/` — decisiones arquitectónicas registradas.

## Convenciones OKF

Cada nota tiene frontmatter con `id`, `type`, `title` y `status`. Los IDs son estables y comienzan por `okf/`. Los enlaces internos usan rutas de wiki, por ejemplo `[[wiki/01-Arquitectura]]`, para que Obsidian pueda resolverlos desde la raíz del repositorio.

## Estado de la documentación

Esta wiki describe el código observable, no afirma que la infraestructura externa esté correctamente configurada. Cuando un comportamiento depende de Cloud Run, Cloud Scheduler, n8n, Google Cloud, Telegram, WhatsApp, Wompi u Odoo, se marca como dependiente de verificación operativa.
