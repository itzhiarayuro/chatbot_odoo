"""Circuit breaker de la Capa 2 — mismo criterio que api.ia.rotador.Salud,
pero contando remediaciones en vez de fallos de proveedor.

Vive en memoria del proceso (como `_degradados_seguidos` en main.py): con
`--max-instances 1` una sola instancia sirve todo el tráfico, así que no
hace falta persistirlo — un reinicio de Cloud Run resetea el contador, que
es exactamente lo que se quiere (empezar limpio, no arrastrar castigo de
antes del redeploy)."""

from __future__ import annotations

import time
from collections import deque


class CircuitoRemediacion:
    def __init__(self, max_por_hora: int = 5) -> None:
        self.max_por_hora = max_por_hora
        self._marcas: deque[float] = deque()
        self._abierto = False

    def _purgar(self) -> None:
        limite = time.monotonic() - 3600
        while self._marcas and self._marcas[0] < limite:
            self._marcas.popleft()

    def permitir(self) -> bool:
        """¿Se puede ejecutar una remediación más ahora mismo? Al llegar al
        tope se abre el circuito y NO se vuelve a cerrar solo — apagarlo es
        una decisión humana (VIGILANTE_MODO=observa), no automática, porque
        llegar al tope significa que algo se está cayendo en cadena y seguir
        actuando automáticamente puede empeorarlo."""
        if self._abierto:
            return False
        self._purgar()
        if len(self._marcas) >= self.max_por_hora:
            self._abierto = True
            return False
        return True

    def registrar(self) -> None:
        self._marcas.append(time.monotonic())

    @property
    def abierto(self) -> bool:
        return self._abierto
