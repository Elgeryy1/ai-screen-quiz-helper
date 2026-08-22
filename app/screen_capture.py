"""Captura de pantalla mediante mss.

Devuelve imágenes PIL junto con la geometría del monitor capturado, de modo
que el resto de la app pueda traducir coordenadas de la imagen a coordenadas
globales de pantalla (para colocar el overlay sobre la opción correcta).

Soporta selección de monitor y captura de una región concreta, y expone un
hash perceptual barato para detectar si la pantalla ha cambiado sin pagar el
coste del OCR.
"""

from __future__ import annotations

from dataclasses import dataclass

import mss
from PIL import Image

from .config import CaptureSettings
from .utils import get_logger

log = get_logger("capture")

# Tamaño de la miniatura usada para comparar fotogramas (barato y estable).
_SIGNATURE_SIZE = (32, 32)


@dataclass(frozen=True)
class MonitorInfo:
    """Un monitor detectado por mss."""

    index: int
    left: int
    top: int
    width: int
    height: int
    primary: bool = False

    @property
    def label(self) -> str:
        tag = " (principal)" if self.primary else ""
        return f"Monitor {self.index}: {self.width}x{self.height}{tag}"


@dataclass
class CaptureResult:
    """Una captura: imagen + geometría del área capturada en la pantalla."""

    image: Image.Image
    left: int
    top: int
    width: int
    height: int

    def image_to_screen(self, x: float, y: float) -> tuple[float, float]:
        """Convierte coordenadas de la imagen a coordenadas de pantalla.

        Tiene en cuenta que la imagen puede estar escalada respecto al área
        real capturada (DPI, reescalado del preprocesado).
        """
        sx = self.width / max(1, self.image.width)
        sy = self.height / max(1, self.image.height)
        return (self.left + x * sx, self.top + y * sy)

    def signature(self) -> bytes:
        """Firma barata del contenido, para comparar fotogramas consecutivos."""
        thumb = self.image.convert("L").resize(_SIGNATURE_SIZE, Image.Resampling.BOX)
        return thumb.tobytes()


def frame_difference(a: bytes | None, b: bytes | None) -> float:
    """Diferencia media normalizada (0.0 - 1.0) entre dos firmas."""
    if not a or not b or len(a) != len(b):
        return 1.0
    total = sum(abs(x - y) for x, y in zip(a, b, strict=False))
    return total / (len(a) * 255.0)


class ScreenCapture:
    """Encapsula la captura de pantalla con mss.

    El índice 0 de mss es el "monitor virtual" (todas las pantallas); el 1 es
    el primario. La instancia de ``mss`` se crea en cada captura porque debe
    usarse en el mismo hilo en el que se creó.
    """

    def __init__(self, settings: CaptureSettings | None = None) -> None:
        self.settings = settings or CaptureSettings()

    # -- Información --------------------------------------------------------

    @staticmethod
    def list_monitors() -> list[MonitorInfo]:
        """Enumera los monitores disponibles (sin el virtual del índice 0)."""
        try:
            with mss.mss() as sct:
                monitors = sct.monitors
        except Exception as exc:  # noqa: BLE001 - entorno sin pantalla
            log.warning("No se pudieron enumerar los monitores: %s", exc)
            return []

        infos: list[MonitorInfo] = []
        for index, mon in enumerate(monitors):
            if index == 0:
                continue
            infos.append(
                MonitorInfo(
                    index=index,
                    left=int(mon["left"]),
                    top=int(mon["top"]),
                    width=int(mon["width"]),
                    height=int(mon["height"]),
                    primary=index == 1,
                )
            )
        return infos

    # -- Captura ------------------------------------------------------------

    def capture(self) -> CaptureResult | None:
        """Captura el monitor (o la región) configurados.

        Devuelve ``None`` ante cualquier error, sin lanzar, para que el worker
        continúe con el siguiente ciclo.
        """
        try:
            with mss.mss() as sct:
                monitor = self._resolve_area(sct.monitors)
                shot = sct.grab(monitor)
                image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                return CaptureResult(
                    image=image,
                    left=int(monitor["left"]),
                    top=int(monitor["top"]),
                    width=int(monitor["width"]),
                    height=int(monitor["height"]),
                )
        except Exception as exc:  # noqa: BLE001 - captura defensiva
            log.error("Error capturando pantalla: %s", exc)
            return None

    # -- Internos -----------------------------------------------------------

    def _resolve_area(self, monitors: list[dict]) -> dict:
        """Calcula el diccionario de área que espera mss."""
        index = self.settings.monitor_index
        if index < 0 or index >= len(monitors):
            log.warning("Índice de monitor %s no válido; usando el primario.", index)
            index = 1 if len(monitors) > 1 else 0
        monitor = monitors[index]

        region = self.settings.region_tuple()
        if region is None:
            return dict(monitor)

        left, top, width, height = region
        # La región se interpreta relativa al monitor y se recorta a sus límites.
        abs_left = monitor["left"] + max(0, left)
        abs_top = monitor["top"] + max(0, top)
        max_w = monitor["left"] + monitor["width"] - abs_left
        max_h = monitor["top"] + monitor["height"] - abs_top
        return {
            "left": abs_left,
            "top": abs_top,
            "width": max(1, min(width, max_w)),
            "height": max(1, min(height, max_h)),
        }
