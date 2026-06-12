"""Ventana principal de AI Screen Quiz Helper (PyQt6).

Reúne la GUI, el overlay, el notificador y el worker en segundo plano.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Optional

from PyQt6.QtCore import QThread, Qt
from PyQt6.QtGui import QGuiApplication, QKeySequence, QShortcut, QTextCursor
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .hotkey import GlobalHotkey
from .notifier import Notifier
from .ocr_engine import OcrEngine, TesseractNotFoundError
from .ollama_client import DEFAULT_MODEL, OllamaClient
from .overlay import AnswerBadge
from .screen_capture import ScreenCapture
from .theory import TheoryIndex
from .utils import clean_text, get_logger
from .worker import AnalysisWorker

log = get_logger("main_window")


class MainWindow(QMainWindow):
    """Ventana principal con todos los controles solicitados."""

    def __init__(self) -> None:
        super().__init__()

        # --- Componentes de dominio ---
        self.ollama = OllamaClient()
        self.ocr = OcrEngine()
        self.capture = ScreenCapture()
        self.overlay = AnswerBadge()
        self.notifier = Notifier(app_id=__app_name__)
        self.theory = self._load_theory()

        # --- Estado del worker/hilo ---
        self.worker: Optional[AnalysisWorker] = None
        self.thread: Optional[QThread] = None
        self.hotkey: Optional[GlobalHotkey] = None
        self._last_open_answer = ""  # anti-bucle del portapapeles

        self._build_ui()
        self.append_log(f"{__app_name__} v{__version__} listo.")
        self.append_log(
            "Aviso: uso educativo / cuestionarios propios o controlados."
        )
        if self.theory.available:
            self.append_log(
                f"Teoría cargada: {self.theory.num_chunks} pasajes de "
                f"{len(self.theory.sources)} documento(s) de la raíz del proyecto."
            )
        else:
            self.append_log(
                "Sin teoría: no se encontraron PDFs/textos en la raíz del proyecto."
            )
        self._setup_emergency_hotkey()

    def _load_theory(self) -> TheoryIndex:
        """Carga la teoría desde la carpeta del proyecto y su raíz."""
        here = os.path.abspath(__file__)
        project_dir = os.path.dirname(os.path.dirname(here))  # ai-screen-quiz-helper
        root_dir = os.path.dirname(project_dir)               # raíz del proyecto
        try:
            return TheoryIndex([project_dir, root_dir])
        except Exception as exc:  # noqa: BLE001
            log.warning("No se pudo cargar la teoría: %s", exc)
            return TheoryIndex([])

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        self.setWindowTitle(__app_name__)
        self.resize(680, 760)

        central = QWidget()
        root = QVBoxLayout(central)

        root.addWidget(self._build_config_group())
        root.addWidget(self._build_controls_group())
        root.addWidget(self._build_status_group())
        root.addWidget(self._build_history_group(), stretch=1)
        root.addWidget(self._build_log_group(), stretch=1)

        self.setCentralWidget(central)

    def _build_config_group(self) -> QGroupBox:
        box = QGroupBox("Configuración")
        layout = QVBoxLayout(box)

        # Modelo Ollama
        model_row = QHBoxLayout()
        model_row.addWidget(QLabel("Modelo Ollama:"))
        self.model_input = QLineEdit(DEFAULT_MODEL)
        self.model_input.setPlaceholderText("p. ej. gemma4:latest")
        model_row.addWidget(self.model_input, stretch=1)
        layout.addLayout(model_row)

        # Intervalo
        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Intervalo (segundos):"))
        self.interval_input = QSpinBox()
        self.interval_input.setRange(1, 3600)
        self.interval_input.setValue(5)
        interval_row.addWidget(self.interval_input)
        interval_row.addStretch(1)
        layout.addLayout(interval_row)

        # Búsqueda web (internet) para dar contexto real a la IA.
        self.web_search_check = QCheckBox(
            "Usar búsqueda web (internet) en preguntas abiertas"
        )
        self.web_search_check.setChecked(True)
        layout.addWidget(self.web_search_check)

        # Teoría de la asignatura (PDFs en la raíz del proyecto).
        self.theory_check = QCheckBox(
            "Usar teoría de la asignatura (PDFs del proyecto)"
        )
        self.theory_check.setChecked(self.theory.available)
        self.theory_check.setEnabled(self.theory.available)
        layout.addWidget(self.theory_check)

        return box

    def _build_history_group(self) -> QGroupBox:
        box = QGroupBox("Preguntas respondidas (no se repiten)")
        layout = QVBoxLayout(box)
        self.history_list = QListWidget()
        layout.addWidget(self.history_list)
        return box

    def _build_controls_group(self) -> QGroupBox:
        box = QGroupBox("Control")
        layout = QHBoxLayout(box)

        self.start_btn = QPushButton("Start")
        self.start_btn.clicked.connect(self.on_start)
        layout.addWidget(self.start_btn)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.on_stop)
        layout.addWidget(self.stop_btn)

        layout.addStretch(1)

        self.test_ollama_btn = QPushButton("Probar Ollama")
        self.test_ollama_btn.clicked.connect(self.on_test_ollama)
        layout.addWidget(self.test_ollama_btn)

        self.test_ocr_btn = QPushButton("Probar OCR")
        self.test_ocr_btn.clicked.connect(self.on_test_ocr)
        layout.addWidget(self.test_ocr_btn)

        return box

    def _build_status_group(self) -> QGroupBox:
        box = QGroupBox("Estado")
        layout = QVBoxLayout(box)
        self.status_label = QLabel("Detenido")
        self.status_label.setStyleSheet("font-weight: bold;")
        layout.addWidget(self.status_label)

        self.result_label = QLabel("Último resultado: —")
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)

        hint = QLabel("⚠ Cierre de emergencia: Ctrl + F12")
        hint.setStyleSheet("color: #b00000; font-weight: bold;")
        layout.addWidget(hint)
        return box

    def _build_log_group(self) -> QGroupBox:
        box = QGroupBox("Logs")
        layout = QVBoxLayout(box)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(1000)  # evita crecer sin límite
        layout.addWidget(self.log_view)
        return box

    # -------------------------------------------------------------- Logs/UI
    def append_log(self, message: str) -> None:
        """Añade una línea de log con marca de tiempo a la vista de logs."""
        stamp = time.strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{stamp}] {message}")
        self.log_view.moveCursor(QTextCursor.MoveOperation.End)

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def on_result(self, result: dict) -> None:
        tipo = result.get("tipo", "NADA")
        resp = result.get("respuesta", "")
        conf = result.get("confianza", 0.0)
        expl = result.get("explicacion", "")
        self.result_label.setText(
            f"Último resultado: {tipo} | respuesta: {resp} | "
            f"confianza: {conf:.2f}\n{expl}"
        )

    # ----------------------------------------------------------- Start/Stop
    def on_start(self) -> None:
        if self.thread is not None:
            return  # ya está corriendo

        # Configura el cliente de IA con los valores actuales de la GUI.
        self.ollama.set_model(self.model_input.text())
        interval = float(self.interval_input.value())
        use_web = self.web_search_check.isChecked()
        use_theory = self.theory_check.isChecked()

        # Reinicia el anti-spam de notificaciones y el historial de la sesión.
        self.notifier.reset()
        self.history_list.clear()
        self._last_open_answer = ""

        # Crea worker + hilo.
        self.worker = AnalysisWorker(
            ollama_client=self.ollama,
            ocr_engine=self.ocr,
            screen_capture=self.capture,
            interval_seconds=interval,
            use_web_search=use_web,
            theory_index=self.theory,
            use_theory=use_theory,
        )
        self.thread = QThread(self)
        self.worker.moveToThread(self.thread)

        # Conexiones de señales (todas llegan al hilo GUI en cola).
        self.thread.started.connect(self.worker.run)
        self.worker.log_message.connect(self.append_log)
        self.worker.status_changed.connect(self.set_status)
        self.worker.result_ready.connect(self.on_result)
        self.worker.show_letter.connect(self.overlay.show_letter)
        self.worker.hide_dot.connect(self.overlay.hide_badge)
        self.worker.open_question.connect(self.on_open_question)
        self.worker.copy_answer.connect(self.on_copy_answer)
        self.worker.question_answered.connect(self.on_question_answered)
        self.worker.fatal_error.connect(self.on_fatal_error)
        self.worker.finished.connect(self._on_worker_finished)

        self.thread.start()

        self._set_running_ui(True)
        web = "ON" if use_web else "OFF"
        teo = "ON" if use_theory else "OFF"
        self.append_log(f"Start: modelo='{self.ollama.config.model}', "
                        f"intervalo={int(interval)}s, web={web}, teoría={teo}.")

    def on_stop(self) -> None:
        if self.worker is None:
            return
        self.append_log("Solicitando stop...")
        self.stop_btn.setEnabled(False)
        self.worker.request_stop()
        self.overlay.hide_badge()

    def _on_worker_finished(self) -> None:
        """Limpia el hilo cuando el worker termina."""
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait(3000)
        self.thread = None
        self.worker = None
        self.overlay.hide_badge()
        self._set_running_ui(False)
        self.set_status("Detenido")

    def _set_running_ui(self, running: bool) -> None:
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.model_input.setEnabled(not running)
        self.interval_input.setEnabled(not running)
        self.web_search_check.setEnabled(not running)
        self.theory_check.setEnabled(not running and self.theory.available)

    # ----------------------------------------------------------- Señales
    def on_open_question(self, answer: str, source_hash: str) -> None:
        if answer:
            QGuiApplication.clipboard().setText(answer)
            self._last_open_answer = answer
            self.append_log(
                "Respuesta (abierta) copiada al portapapeles. Pega con Ctrl+V."
            )
        shown = self.notifier.notify_open_question(answer, source_hash)
        if shown:
            self.append_log("Notificación de pregunta abierta mostrada.")

    def on_copy_answer(self, answer: str) -> None:
        """Mantiene la respuesta abierta en el portapapeles (sin notificar)."""
        if answer and QGuiApplication.clipboard().text() != answer:
            QGuiApplication.clipboard().setText(answer)

    def on_question_answered(self, item: dict) -> None:
        """Añade una pregunta respondida al panel de historial."""
        tipo = item.get("tipo", "")
        pregunta = item.get("pregunta", "") or "(sin enunciado)"
        respuesta = item.get("respuesta", "")
        self.history_list.addItem(f"[{tipo}] {pregunta}  →  {respuesta}")

    def on_fatal_error(self, message: str) -> None:
        self.append_log(f"ERROR: {message}")
        QMessageBox.critical(self, "Error", message)

    # ----------------------------------------------------- Cierre emergencia
    def _setup_emergency_hotkey(self) -> None:
        """Registra Ctrl+F12 GLOBAL (sin foco) + atajo local de respaldo."""
        self.hotkey = GlobalHotkey(self.emergency_close, hwnd=int(self.winId()))
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self.hotkey)

        if self.hotkey.register():
            self.append_log(
                f"Cierre de emergencia: {self.hotkey.description} (global, sin foco)."
            )
        else:
            self.append_log(
                f"Cierre de emergencia {self.hotkey.description}: solo con la app "
                "enfocada (no se pudo registrar global)."
            )
        # Respaldo dentro de la app (cuando tiene el foco).
        shortcut = QShortcut(QKeySequence("Ctrl+F12"), self)
        shortcut.activated.connect(self.emergency_close)

    def emergency_close(self) -> None:
        """Cierre de emergencia: oculta el overlay y termina al instante."""
        try:
            self.overlay.hide_badge()
            self.overlay.close()
        except Exception:  # noqa: BLE001
            pass
        if self.worker is not None:
            self.worker.request_stop()
        log.info("CIERRE DE EMERGENCIA (Ctrl+F12).")
        for handler in logging.getLogger().handlers:
            try:
                handler.flush()
            except Exception:  # noqa: BLE001
                pass
        # Salida inmediata, sin esperar a hilos (es un cierre de pánico).
        os._exit(0)

    # ------------------------------------------------------- Botones de test
    def on_test_ollama(self) -> None:
        self.ollama.set_model(self.model_input.text())
        self.test_ollama_btn.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.append_log("Probando conexión con Ollama...")
        try:
            ok, message = self.ollama.test_connection()
        finally:
            QApplication.restoreOverrideCursor()
            self.test_ollama_btn.setEnabled(True)

        self.append_log(("OK: " if ok else "FALLO: ") + message)
        icon = QMessageBox.Icon.Information if ok else QMessageBox.Icon.Warning
        QMessageBox(icon, "Prueba de Ollama", message, parent=self).exec()

    def on_test_ocr(self) -> None:
        self.test_ocr_btn.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.append_log("Ejecutando OCR de prueba sobre la pantalla...")
        QApplication.processEvents()
        try:
            cap = self.capture.capture()
            if cap is None:
                raise RuntimeError("No se pudo capturar la pantalla.")
            result = self.ocr.run(cap.image)
            preview = clean_text(result.text)[:300]
            msg = (
                f"OCR OK. Palabras detectadas: {len(result.words)}.\n\n"
                f"Texto (recorte):\n{preview or '(vacío)'}"
            )
            self.append_log(
                f"OCR de prueba: {len(result.words)} palabras detectadas."
            )
            QMessageBox.information(self, "Prueba de OCR", msg)
        except TesseractNotFoundError as exc:
            self.append_log(f"FALLO OCR: {exc}")
            QMessageBox.critical(self, "Prueba de OCR", str(exc))
        except Exception as exc:  # noqa: BLE001
            self.append_log(f"FALLO OCR: {exc}")
            QMessageBox.critical(self, "Prueba de OCR", f"Error en OCR: {exc}")
        finally:
            QApplication.restoreOverrideCursor()
            self.test_ocr_btn.setEnabled(True)

    # --------------------------------------------------------------- Cierre
    def closeEvent(self, event) -> None:  # noqa: N802 (firma de Qt)
        """Asegura que el worker se detenga al cerrar la ventana."""
        if self.hotkey is not None:
            self.hotkey.unregister()
        if self.worker is not None:
            self.worker.request_stop()
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait(3000)
        self.overlay.hide_badge()
        self.overlay.close()
        super().closeEvent(event)
