"""Punto de entrada de AI Screen Quiz Helper.

Ejecuta la aplicación de escritorio (PyQt6).

    python main.py

Demo educativa de IA local: captura de pantalla + OCR + Ollama.
Uso exclusivo para cuestionarios propios o controlados.
"""

from __future__ import annotations

import sys

from PyQt6.QtWidgets import QApplication

from app.main_window import MainWindow
from app.utils import setup_logging


def main() -> int:
    setup_logging()

    app = QApplication(sys.argv)
    app.setApplicationName("AI Screen Quiz Helper")

    window = MainWindow()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
