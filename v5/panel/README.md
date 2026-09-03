# Panel comercial — Canal IA

Frontend separado (Next.js/React) que consume la API `/analitica/*` de
`v5/api` (ver `v5/api/eventos/lecturas.py`). No tiene backend propio: cada
página del navegador habla directo con la API usando el token de
`/admin/config` (`CONFIG_ADMIN_TOKEN`).

Responde la pregunta central del canal: no cuántas conversaciones tuvo la
IA, sino cuánto negocio generó, qué venta recuperó, qué venta incrementó y
de dónde vino cada peso.

## Desarrollo local

```bash
npm install
npm run dev
```

Abre `http://localhost:3000`. En la barra superior, pega:
- **URL de la API**: dónde corre `v5/api` (ej. `http://localhost:8080` en
  local, o la URL de Cloud Run en producción).
- **Token**: el mismo `CONFIG_ADMIN_TOKEN` que usa `/admin/config` — a
  propósito el mismo, no el `API_TOKEN` que comparten n8n/Odoo/el panel de
  pagos.

Ambos quedan en `localStorage` del navegador, nunca en el código ni en un
`.env` — es una credencial, y este panel no tiene servidor propio que la
guarde.

## Habilitar CORS en la API

La API rechaza peticiones cross-origin por defecto. Para que el navegador
pueda leerla desde este panel, configura en `v5/api`:

```
PANEL_ANALITICA_ORIGEN=http://localhost:3000   # o el dominio real del panel desplegado
```

## Páginas

- `/` — Dashboard: KPIs (ventas del canal, ticket promedio, cierre
  conversación→venta, venta incremental), tendencia de ventas por día
  (`/analitica/serie-diaria`), embudo comercial con % de conversión por
  etapa, atribución (donut) y venta cruzada con referencias más sugeridas.
  Gráficas en SVG propio, sin librerías.
- `/conversaciones` — listado con filtro por fecha; cada fila abre el
  detalle completo (línea de tiempo de eventos + atribución).
- `/clientes` — búsqueda por ID de cliente → historial, productos
  habituales.

## Build de producción

```bash
npm run build && npm run start
```
