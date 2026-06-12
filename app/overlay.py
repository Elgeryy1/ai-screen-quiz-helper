"""Overlay flotante con PyQt6: muestra la LETRA de la respuesta correcta.

En lugar de un punto sobre la opción (que dependía de acertar la posición por
OCR y a veces fallaba), se muestra un badge pequeño fijo en la esquina INFERIOR
IZQUIERDA con la letra (A/B/C/D). Así no hay problemas de posicionamiento.

La ventana es transparente, sin bordes, siempre encima y no bloquea los clics.
"""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from .utils import get_logger

log = get_logger("overlay")

# Tamaño del badge y margen respecto a la esquina (píxeles lógicos).
BADGE_W = 52
BADGE_H = 52
MARGIN = 18
SHOW_MS = 2000  # tiempo que el badge permanece visible antes de ocultarse


class AnswerBadge(QWidget):
    """Badge que muestra la letra de la respuesta en la esquina superior derecha."""

    def __init__(self) -> None:
        super().__init__()
        self._letter = ""
        self._build_window()
        # Temporizador para autoocultar el badge tras SHOW_MS.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide_badge)

    def _build_window(self) -> None:
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.resize(BADGE_W, BADGE_H)
        self.hide()

    # -- API pública --------------------------------------------------------

    def show_letter(self, letter: str) -> None:
        """Muestra la letra indicada en la esquina superior derecha."""
        self._letter = (letter or "").strip().upper()[:2] or "?"
        self._move_bottom_left()
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()
        self._timer.start(SHOW_MS)  # se ocultará solo a los 2 s
        log.debug("Badge mostrando '%s' durante %d ms", self._letter, SHOW_MS)

    def hide_badge(self) -> None:
        """Oculta el badge."""
        if self.isVisible():
            self.hide()

    # -- Internos -----------------------------------------------------------

    def _move_bottom_left(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        x = geo.x() + MARGIN
        y = geo.y() + geo.height() - self.height() - MARGIN
        self.move(int(x), int(y))

    def paintEvent(self, event) -> None:  # noqa: N802 (firma de Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)
        # Fondo verde (respuesta correcta) con borde.
        painter.setBrush(QColor(0, 160, 0, 225))
        painter.setPen(QPen(QColor(0, 80, 0, 255), 2))
        painter.drawRoundedRect(rect, 12, 12)

        # Solo la letra.
        painter.setPen(QColor(255, 255, 255, 255))
        painter.setFont(QFont("Arial", 28, QFont.Weight.Bold))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._letter or "?")
        painter.end()
