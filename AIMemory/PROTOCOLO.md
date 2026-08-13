# Protocolo de memoria

Solo hace falta leer esto si vas a **escribir** en `AIMemory/`.

## Por qué existe

El trabajo salta entre agentes (Claude Code, OpenCode, Grok CLI) y entre
sesiones. Sin esto, cada sesión nueva vuelve a preguntar lo mismo y se gasta
contexto reconstruyendo lo que ya se sabía.

La regla que lo hace funcionar: **lo que se lee siempre es corto; lo largo se lee
solo cuando el problema lo pide.**

## Qué lee cada agente al empezar

1. `AGENTS.md` (raíz) — qué es el proyecto, comandos, reglas duras
2. `AIMemory/ESTADO.md` — dónde va la cosa hoy

Eso es todo. Nada más se carga por defecto.

## Qué escribir y cuándo

### `ESTADO.md` — se reescribe

Es una foto del presente, no un historial. Al terminar trabajo real, actualízalo
para que refleje la realidad de ahora. Borra lo que ya no aplica.

Máximo ~50 líneas. Si crece más, algo que debería estar en la documentación
profunda se coló acá.

Secciones: dónde va · qué funciona · qué falta · trampas conocidas · siguiente paso.

### `work.log` — solo se añade al final

Una línea por hito real. Nunca se edita lo anterior.

```
FECHA · AGENTE · QUÉ PASÓ
```

**Sí:** decisiones, cambios de arquitectura, bugs resueltos, despliegues.
**No:** cada commit, cada archivo tocado, cada test que corriste.

Cuando pase de ~50 líneas, mueve las viejas a `archive/work-AAAA-MM.log`.

### `handoff-*.md` — opcional

Solo si dejas trabajo a medias y hay contexto que no cabe en `ESTADO.md`:
qué estabas haciendo, qué probaste, qué no funcionó, por dónde seguir.
Bórralo cuando el trabajo se retome.

## Al cerrar sesión

Si hiciste trabajo real:

1. Actualiza `ESTADO.md`
2. Añade una línea a `work.log`
3. Commitea junto con el código

Si solo leíste o exploraste: **no escribas nada.** Ruido en la memoria es peor
que memoria vacía.

## Al abrir sesión en otro agente

Basta con:

```
Lee AGENTS.md y AIMemory/ESTADO.md, y sigue desde ahí.
```

No hace falta pegar código ni explicar el proyecto.
