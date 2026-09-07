"""Umbrales de detección.

El plan original proponía un `reglas.yaml`. Se simplificó a esto a propósito:
PyYAML no estaba en `api/requirements.txt` (se habría roto la imagen de
Cloud Run en silencio, sin que ningún test lo note — el venv local sí lo
tiene y esconde el problema), y un archivo de configuración nuevo es
infraestructura que hoy nadie va a tocar sin haber corrido primero
`--simular` contra tráfico real. Cuando la calibración de la Fase 4 pida
ajustar un umbral con frecuencia, ESE es el momento de justificar el yaml —
no antes. Mientras tanto, un umbral se cambia acá, en una línea, con el
mismo criterio que cualquier otra constante del repo.
"""

from __future__ import annotations

# Segundos sin RESPUESTA_ENVIADA tras el último MENSAJE_RECIBIDO antes de
# abrir un incidente. Holgado a propósito: con Config.ia_presupuesto_total_s
# (40s por defecto) de por medio, un turno sano nunca se acerca a esto.
UMBRAL_MENSAJE_SIN_RESPUESTA_S = 120.0

# Cuántos incidentes de severidad alta se agrupan en un solo aviso al
# vendedor antes de esperar a que pase VENTANA_ANTIRREBOTE_S para el
# siguiente. Evita inundarlo si algo se cae en cadena.
VENTANA_ANTIRREBOTE_S = 300.0

# Cuánto atrás se leen eventos en cada tick. Más que el umbral de arriba
# (para no perderse un incidente que lleva más de UMBRAL_MENSAJE_SIN_RESPUESTA_S
# abierto) y acotado (para que la consulta a Firestore no crezca sin límite).
VENTANA_LECTURA_MINUTOS = 30
