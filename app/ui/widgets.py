"""Widgets reutilizables de la interfaz.

Piezas pequeñas y sin lógica de negocio para que la ventana principal se lea
como una composición y no como un muro de ``QVBoxLayout``.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class Card(QFrame):
    """Panel con borde redondeado y título opcional."""

    def __init__(self, title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 14, 16, 14)
        self._layout.setSpacing(10)

        if title:
            label = QLabel(title.upper())
            label.setObjectName("CardTitle")
            self._layout.addWidget(label)

    def body(self) -> QVBoxLayout:
        """Layout donde añadir el contenido de la tarjeta."""
        return self._layout

    def add(self, widget: QWidget, stretch: int = 0) -> QWidget:
        self._layout.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout) -> None:
        self._layout.addLayout(layout)

    def add_form(self) -> QFormLayout:
        """Añade y devuelve un formulario etiqueta/valor dentro de la tarjeta."""
        form = QFormLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(9)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._layout.addLayout(form)
        return form


class StatusPill(QLabel):
    """Etiqueta de estado con color según la situación."""

    def __init__(self, text: str = "Detenido") -> None:
        super().__init__(text)
        self.setObjectName("StatusPill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_state("idle", text)

    def set_state(self, state: str, text: str | None = None) -> None:
        """``state`` es uno de: idle, running, busy, error."""
        if text is not None:
            self.setText(text)
        self.setProperty("state", state)
        # Forzar el repintado con el nuevo selector de estilo.
        self.style().unpolish(self)
        self.style().polish(self)


class StatTile(QWidget):
    """Contador compacto: valor grande + etiqueta pequeña."""

    def __init__(self, label: str, value: str = "0") -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._value = QLabel(value)
        self._value.setObjectName("StatValue")
        self._label = QLabel(label)
        self._label.setObjectName("StatLabel")

        layout.addWidget(self._value)
        layout.addWidget(self._label)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def set_value(self, value: object) -> None:
        self._value.setText(str(value))


class FieldRow(QWidget):
    """Etiqueta + widget + descripción, para formularios de ajustes."""

    def __init__(self, widget: QWidget, hint: str = "") -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addWidget(widget)
        if hint:
            label = QLabel(hint)
            label.setObjectName("Hint")
            label.setWordWrap(True)
            layout.addWidget(label)


def hline() -> QFrame:
    """Separador horizontal fino."""
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(1)
    return line


def row(*widgets: QWidget, spacing: int = 8, stretch_last: bool = False) -> QHBoxLayout:
    """Fila horizontal con los widgets dados."""
    layout = QHBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for index, widget in enumerate(widgets):
        last = index == len(widgets) - 1
        layout.addWidget(widget, 1 if (stretch_last and last) else 0)
    return layout
