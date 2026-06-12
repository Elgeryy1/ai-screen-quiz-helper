"""Captura de pantalla mediante mss.

Devuelve imágenes PIL junto con la geometría del monitor capturado, de modo
que el resto de la app pueda traducir coordenadas de la imagen a coordenadas
globales de pantalla (para colocar el overlay).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import mss
from PIL import Image

from .utils import get_logger

log = get_logger("screen_capture")


@dataclass
class CaptureResult:
    """Resultado de una captura: imagen + offset del monitor en pantalla."""

    image: Image.Image
    monitor_left: int
    monitor_top: int
    monitor_width: int
    monitor_height: int


class ScreenCapture:
    """Encapsula la captura de pantalla con mss.

    Por defecto captura el monitor primario (índice 1 en mss). El índice 0 es
    el "monitor virtual" que engloba todas las pantallas.
    """

    def __init__(self, monitor_index: int = 1) -> None:
        self.monitor_index = monitor_index

    def capture(self) -> Optional[CaptureResult]:
        """Captura una imagen del monitor configurado.

        Devuelve ``None`` si ocurre cualquier error (sin lanzar excepción),
        para que el worker pueda continuar con el siguiente ciclo.
        """
        try:
            # mss debe instanciarse en el mismo hilo donde se usa; por eso se
            # crea aquí en cada captura (el worker corre en un hilo aparte).
            with mss.mss() as sct:
                monitors = sct.monitors
                index = self.monitor_index
                if index < 0 or index >= len(monitors):
                    log.warning(
                        "Índice de monitor %s no válido; usando el primario.", index
                    )
                    index = 1 if len(monitors) > 1 else 0

                monitor = monitors[index]
                shot = sct.grab(monitor)
                image = Image.frombytes(
                    "RGB", shot.size, shot.bgra, "raw", "BGRX"
                )
                return CaptureResult(
                    image=image,
                    monitor_left=monitor["left"],
                    monitor_top=monitor["top"],
                    monitor_width=monitor["width"],
                    monitor_height=monitor["height"],
                )
        except Exception as exc:  # noqa: BLE001 - captura defensiva
            log.error("Error capturando pantalla: %s", exc)
            return None
