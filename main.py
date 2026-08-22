"""Punto de entrada de AI Screen Quiz Helper.

    python main.py [--reset-config] [--log-level DEBUG] [--config RUTA]

Demo educativa de IA local: captura de pantalla + OCR (Tesseract) + LLM local
(Ollama). Uso exclusivo para cuestionarios propios o controlados.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from app import __app_name__, __version__
from app.config import AppConfig, default_config_path
from app.ui import MainWindow, app_icon, stylesheet
from app.utils import setup_logging


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="ai-screen-quiz-helper", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Ruta alternativa del fichero de configuración.",
    )
    parser.add_argument(
        "--reset-config",
        action="store_true",
        help="Arranca con los ajustes por defecto (no borra el fichero).",
    )
    parser.add_argument(
        "--log-level",
        default=None,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Nivel de detalle del registro.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    config = AppConfig() if args.reset_config else AppConfig.load(args.config)
    if args.log_level:
        config.log_level = args.log_level

    log = setup_logging(config.log_level)
    log.info("%s v%s — configuración: %s", __app_name__, __version__,
             args.config or default_config_path())

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv[:1])
    app.setApplicationName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("ai-screen-quiz-helper")
    app.setWindowIcon(app_icon())
    app.setStyleSheet(stylesheet(config.ui.theme))
    # La app puede seguir viva en la bandeja aunque se cierre la ventana.
    app.setQuitOnLastWindowClosed(True)

    window = MainWindow(config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
