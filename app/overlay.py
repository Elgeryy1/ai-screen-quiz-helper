"""Overlay flotante: badge con la respuesta y resaltado de la opción.

Dos ventanas sin bordes, siempre encima y transparentes a los clics:

* :class:`AnswerBadge` — badge en una esquina configurable con la letra del
  test (o el texto de una pregunta abierta).
* :class:`OptionHighlight` — rectángulo que rodea la opción correcta cuando el
  OCR ha conseguido localizarla en pantalla.

:class:`OverlayController` las coordina y aplica los ajustes de la config.
"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from .config import OverlaySettings
from .utils import get_logger

log = get_logger("overlay")

_ACCENT = QColor(34, 197, 94)          # verde "respuesta"
_ACCENT_DARK = QColor(21, 128, 61)
_SURFACE = QColor(17, 24, 39, 235)     # fondo del panel de texto
_TEXT = QColor(255, 255, 255)

_LETTER_MAX_CHARS = 2
_TEXT_PANEL_WIDTH = 420
_TEXT_PANEL_PADDING = 14


def physical_to_logical(x: float, y: float) -> QPoint:
    """Convierte píxeles físicos (los de mss) a píxeles lógicos de Qt.

    Exacto con un solo monitor y con varios monitores que compartan escalado;
    con escalados mixtos puede desviarse unos píxeles.
    """
    for screen in QGuiApplication.screens():
        geo = screen.geometry()
        dpr = screen.devicePixelRatio() or 1.0
        phys = QRect(
            int(geo.x() * dpr),
            int(geo.y() * dpr),
            int(geo.width() * dpr),
            int(geo.height() * dpr),
        )
        if phys.contains(int(x), int(y)):
            return QPoint(
                int(geo.x() + (x - phys.x()) / dpr),
                int(geo.y() + (y - phys.y()) / dpr),
            )
    primary = QGuiApplication.primaryScreen()
    dpr = primary.devicePixelRatio() if primary else 1.0
    return QPoint(int(x / dpr), int(y / dpr))


class _ClickThroughWindow(QWidget):
    """Ventana base: sin bordes, siempre encima y transparente al ratón."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.hide()

    def show_on_top(self) -> None:
        if not self.isVisible():
            self.show()
        self.raise_()


class AnswerBadge(_ClickThroughWindow):
    """Badge con la respuesta, anclado a una esquina de la pantalla."""

    def __init__(self, settings: OverlaySettings | None = None) -> None:
        super().__init__()
        self.settings = settings or OverlaySettings()
        self._content = ""
        self._is_letter = True
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def apply_settings(self, settings: OverlaySettings) -> None:
        self.settings = settings
        self.setWindowOpacity(max(0.1, min(1.0, settings.opacity)))
        if self.isVisible():
            self._reposition()

    # -- API ----------------------------------------------------------------

    def show_content(self, content: str) -> None:
        """Muestra una letra (A/B/C/D) o un texto de respuesta abierta."""
        content = (content or "").strip()
        if not content:
            self.hide()
            return
        self._is_letter = len(content) <= _LETTER_MAX_CHARS
        self._content = content.upper() if self._is_letter else content
        self._resize_for_content()
        self._reposition()
        self.setWindowOpacity(max(0.1, min(1.0, self.settings.opacity)))
        self.show_on_top()
        self.update()
        self._timer.start(max(500, int(self.settings.duration_ms)))

    # -- Internos -----------------------------------------------------------

    def _font(self) -> QFont:
        if self._is_letter:
            return QFont("Segoe UI", max(14, int(self.settings.size * 0.5)), QFont.Weight.Bold)
        return QFont("Segoe UI", 12, QFont.Weight.DemiBold)

    def _resize_for_content(self) -> None:
        if self._is_letter:
            size = max(32, int(self.settings.size))
            self.resize(size, size)
            return
        metrics = QFontMetrics(self._font())
        inner = _TEXT_PANEL_WIDTH - 2 * _TEXT_PANEL_PADDING
        rect = metrics.boundingRect(
            QRect(0, 0, inner, 10_000),
            int(Qt.TextFlag.TextWordWrap),
            self._content,
        )
        self.resize(_TEXT_PANEL_WIDTH, rect.height() + 2 * _TEXT_PANEL_PADDING)

    def _reposition(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        margin = max(0, int(self.settings.margin))
        position = (self.settings.position or "bottom-left").lower()

        x = geo.x() + margin
        y = geo.y() + margin
        if position.endswith("right"):
            x = geo.x() + geo.width() - self.width() - margin
        if position.startswith("bottom"):
            y = geo.y() + geo.height() - self.height() - margin
        self.move(int(x), int(y))

    def paintEvent(self, event) -> None:  # noqa: N802 (firma de Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)

        if self._is_letter:
            painter.setBrush(_ACCENT)
            painter.setPen(QPen(_ACCENT_DARK, 2))
            painter.drawRoundedRect(rect, 14, 14)
            painter.setPen(_TEXT)
            painter.setFont(self._font())
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._content)
        else:
            painter.setBrush(_SURFACE)
            painter.setPen(QPen(_ACCENT, 2))
            painter.drawRoundedRect(rect, 12, 12)
            painter.setPen(_TEXT)
            painter.setFont(self._font())
            painter.drawText(
                rect.adjusted(
                    _TEXT_PANEL_PADDING,
                    _TEXT_PANEL_PADDING,
                    -_TEXT_PANEL_PADDING,
                    -_TEXT_PANEL_PADDING,
                ),
                int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft),
                self._content,
            )
        painter.end()


class OptionHighlight(_ClickThroughWindow):
    """Rectángulo que rodea la opción correcta detectada por el OCR."""

    _PADDING = 6

    def __init__(self, settings: OverlaySettings | None = None) -> None:
        super().__init__()
        self.settings = settings or OverlaySettings()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def apply_settings(self, settings: OverlaySettings) -> None:
        self.settings = settings

    def show_rect(self, left: int, top: int, width: int, height: int) -> None:
        """Coloca el rectángulo (coordenadas físicas globales)."""
        origin = physical_to_logical(left, top)
        end = physical_to_logical(left + width, top + height)
        w = max(12, end.x() - origin.x()) + 2 * self._PADDING
        h = max(10, end.y() - origin.y()) + 2 * self._PADDING
        self.setGeometry(origin.x() - self._PADDING, origin.y() - self._PADDING, w, h)
        self.setWindowOpacity(max(0.1, min(1.0, self.settings.opacity)))
        self.show_on_top()
        self.update()
        self._timer.start(max(500, int(self.settings.duration_ms)))

    def paintEvent(self, event) -> None:  # noqa: N802 (firma de Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)
        painter.setBrush(QColor(34, 197, 94, 40))
        painter.setPen(QPen(_ACCENT, 3))
        painter.drawRoundedRect(rect, 8, 8)
        painter.end()


class OverlayController:
    """Coordina el badge y el resaltado con una única API."""

    def __init__(self, settings: OverlaySettings | None = None) -> None:
        self.settings = settings or OverlaySettings()
        self.badge = AnswerBadge(self.settings)
        self.highlight = OptionHighlight(self.settings)

    def apply_settings(self, settings: OverlaySettings) -> None:
        self.settings = settings
        self.badge.apply_settings(settings)
        self.highlight.apply_settings(settings)

    def show_answer(self, content: str, highlight=None) -> None:
        """Muestra la respuesta y, si se conoce, resalta la opción."""
        self.badge.show_content(content)
        if highlight is not None:
            try:
                self.highlight.show_rect(
                    highlight.left, highlight.top, highlight.width, highlight.height
                )
            except Exception as exc:  # noqa: BLE001 - nunca romper por el overlay
                log.debug("No se pudo resaltar la opción: %s", exc)
        else:
            self.highlight.hide()

    def hide(self) -> None:
        self.badge.hide()
        self.highlight.hide()

    def close(self) -> None:
        self.badge.close()
        self.highlight.close()
