"""Capa de interfaz (PyQt6): ventana principal, tema y widgets reutilizables."""

from __future__ import annotations

from .main_window import MainWindow, app_icon
from .theme import stylesheet

__all__ = ["MainWindow", "app_icon", "stylesheet"]
