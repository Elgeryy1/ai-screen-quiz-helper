"""Ventana principal de AI Screen Quiz Helper.

Compone la interfaz (sesión, ajustes y diagnóstico), gestiona el ciclo de vida
del worker en segundo plano y conecta el overlay, las notificaciones y los
atajos globales.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from dataclasses import replace

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __app_name__, __version__
from ..config import AppConfig
from ..hotkey import GlobalHotkeys
from ..models import AnalysisResult, HistoryEntry, QuestionKind
from ..notifier import Notifier
from ..ocr_engine import OcrEngine, TesseractNotFoundError, locate_tesseract
from ..ollama_client import OllamaClient
from ..overlay import OverlayController
from ..screen_capture import ScreenCapture
from ..theory import TheoryIndex
from ..utils import clean_text, default_log_path, get_logger, human_duration
from ..worker import AnalysisWorker, SessionStats
from .theme import stylesheet
from .widgets import Card, StatTile, StatusPill

log = get_logger("ui")

_KIND_LABEL = {
    QuestionKind.TEST: "Test",
    QuestionKind.OPEN: "Abierta",
    QuestionKind.NONE: "Sin pregunta",
}


# ---------------------------------------------------------------------------
# Puente de logging -> vista de logs
# ---------------------------------------------------------------------------


class _LogBridge(QObject):
    """Reenvía registros de ``logging`` al hilo de la GUI mediante una señal."""

    message = pyqtSignal(str, int)


class QtLogHandler(logging.Handler):
    """Handler de logging que vuelca en la interfaz (seguro entre hilos)."""

    def __init__(self, bridge: _LogBridge) -> None:
        super().__init__()
        self._bridge = bridge
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._bridge.message.emit(self.format(record), record.levelno)
        except RuntimeError:
            # La ventana ya se ha destruido; nada que hacer.
            pass


def app_icon() -> QIcon:
    """Icono generado en tiempo de ejecución (evita depender de un fichero)."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor(34, 197, 94))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(2, 2, 60, 60, 16, 16)
    painter.setPen(QColor(6, 33, 15))
    painter.setFont(QFont("Segoe UI", 26, QFont.Weight.Bold))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "AI")
    painter.end()
    return QIcon(pixmap)


# ---------------------------------------------------------------------------
# Ventana principal
# ---------------------------------------------------------------------------


class MainWindow(QMainWindow):
    """Ventana principal: sesión, ajustes y diagnóstico."""

    def __init__(self, config: AppConfig | None = None) -> None:
        super().__init__()
        self.config = config or AppConfig.load()

        # --- Servicios ---
        self.ollama = OllamaClient(self.config.ollama)
        self.ocr = OcrEngine(self.config.ocr)
        self.capture = ScreenCapture(self.config.capture)
        self.overlay = OverlayController(self.config.overlay)
        self.notifier = Notifier(__app_name__, self.config.ui.notifications)
        self.theory = TheoryIndex(self.config.theory)

        # --- Estado ---
        self.worker: AnalysisWorker | None = None
        self.thread: QThread | None = None
        self.hotkeys: GlobalHotkeys | None = None
        self.tray: QSystemTrayIcon | None = None
        self._settings_widgets: dict[str, QWidget] = {}
        self._log_min_level = logging.INFO
        self._quitting = False

        self._build_ui()
        self._install_log_bridge()
        self._load_settings_into_ui()
        self._setup_tray()
        self._setup_hotkeys()
        self._announce_startup()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        self.setWindowTitle(f"{__app_name__} {__version__}")
        self.setWindowIcon(app_icon())
        self.resize(1040, 720)
        self.setMinimumSize(880, 600)
        self.apply_theme(self.config.ui.theme)

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.addTab(self._build_session_tab(), "Sesión")
        self.tabs.addTab(self._build_settings_tab(), "Ajustes")
        self.tabs.addTab(self._build_diagnostics_tab(), "Diagnóstico")

        wrapper = QWidget()
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(16, 12, 16, 8)
        wrapper_layout.addWidget(self.tabs)
        root.addWidget(wrapper, 1)

        self.setCentralWidget(central)
        self._build_status_bar()

        if self.config.ui.window_geometry:
            try:
                from PyQt6.QtCore import QByteArray

                self.restoreGeometry(
                    QByteArray.fromBase64(self.config.ui.window_geometry.encode())
                )
            except Exception:  # noqa: BLE001 - geometría inválida guardada
                pass

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("HeaderBar")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(12)

        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(34, 34))
        layout.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel(__app_name__)
        title.setObjectName("AppTitle")
        subtitle = QLabel("OCR local + IA local · uso educativo")
        subtitle.setObjectName("AppSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        layout.addLayout(titles)
        layout.addStretch(1)

        self.status_pill = StatusPill("Detenido")
        layout.addWidget(self.status_pill)

        self.start_btn = QPushButton("Iniciar")
        self.start_btn.setObjectName("Primary")
        self.start_btn.setMinimumWidth(120)
        self.start_btn.clicked.connect(self.toggle_running)
        layout.addWidget(self.start_btn)

        return header

    # -- Pestaña: sesión ----------------------------------------------------

    def _build_session_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(12)

        layout.addWidget(self._build_answer_card())
        layout.addWidget(self._build_stats_card())

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_history_card())
        splitter.addWidget(self._build_log_card())
        splitter.setSizes([260, 180])
        layout.addWidget(splitter, 1)
        return page

    def _build_answer_card(self) -> QWidget:
        card = Card("Última respuesta")

        top = QHBoxLayout()
        top.setSpacing(14)

        self.answer_value = QLabel("—")
        self.answer_value.setObjectName("AnswerValue")
        self.answer_value.setMinimumWidth(56)
        self.answer_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.answer_value)

        detail = QVBoxLayout()
        detail.setSpacing(4)
        self.answer_text = QLabel("Pulsa «Iniciar» para analizar la pantalla.")
        self.answer_text.setObjectName("AnswerText")
        self.answer_text.setWordWrap(True)
        detail.addWidget(self.answer_text)

        self.answer_meta = QLabel("")
        self.answer_meta.setObjectName("Hint")
        self.answer_meta.setWordWrap(True)
        detail.addWidget(self.answer_meta)

        conf_row = QHBoxLayout()
        conf_row.setSpacing(8)
        conf_label = QLabel("Confianza")
        conf_label.setObjectName("StatLabel")
        conf_row.addWidget(conf_label)
        self.confidence_bar = QProgressBar()
        self.confidence_bar.setRange(0, 100)
        self.confidence_bar.setValue(0)
        self.confidence_bar.setMaximumWidth(220)
        conf_row.addWidget(self.confidence_bar)
        self.confidence_value = QLabel("0 %")
        self.confidence_value.setObjectName("StatLabel")
        conf_row.addWidget(self.confidence_value)
        conf_row.addStretch(1)
        detail.addLayout(conf_row)

        top.addLayout(detail, 1)

        self.copy_btn = QPushButton("Copiar")
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_current_answer)
        top.addWidget(self.copy_btn, 0, Qt.AlignmentFlag.AlignTop)

        card.add_layout(top)
        return card

    def _build_stats_card(self) -> QWidget:
        card = Card()
        grid = QHBoxLayout()
        grid.setSpacing(28)
        self.stat_tiles = {
            "cycles": StatTile("Ciclos"),
            "ocr": StatTile("Pasadas OCR"),
            "ai": StatTile("Consultas IA"),
            "answered": StatTile("Respondidas"),
            "skipped": StatTile("Frames omitidos"),
            "latency": StatTile("Latencia media", "—"),
        }
        for tile in self.stat_tiles.values():
            grid.addWidget(tile)
        grid.addStretch(1)
        card.add_layout(grid)
        return card

    def _build_history_card(self) -> QWidget:
        card = Card("Historial de la sesión")

        self.history_table = QTableWidget(0, 5)
        self.history_table.setHorizontalHeaderLabels(
            ["Hora", "Tipo", "Pregunta", "Respuesta", "Conf."]
        )
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.setAlternatingRowColors(True)
        self.history_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.history_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history_table.setWordWrap(False)
        header = self.history_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.history_table.doubleClicked.connect(self._copy_selected_history)
        self.history_table.setToolTip("Doble clic para copiar la respuesta.")
        card.add(self.history_table, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        clear_btn = QPushButton("Vaciar historial")
        clear_btn.clicked.connect(lambda: self.history_table.setRowCount(0))
        actions.addWidget(clear_btn)
        actions.addStretch(1)
        hint = QLabel("Las preguntas ya respondidas no se vuelven a consultar a la IA.")
        hint.setObjectName("Hint")
        actions.addWidget(hint)
        card.add_layout(actions)
        return card

    def _build_log_card(self) -> QWidget:
        card = Card("Registro")

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(QLabel("Nivel:"))
        self.log_level_combo = QComboBox()
        self.log_level_combo.addItems(["DEBUG", "INFO", "WARNING", "ERROR"])
        self.log_level_combo.setCurrentText("INFO")
        self.log_level_combo.currentTextChanged.connect(self._on_log_level_changed)
        self.log_level_combo.setMaximumWidth(120)
        controls.addWidget(self.log_level_combo)
        controls.addStretch(1)

        open_logs = QPushButton("Abrir carpeta de logs")
        open_logs.clicked.connect(self._open_logs_folder)
        controls.addWidget(open_logs)

        clear_log = QPushButton("Limpiar")
        clear_log.clicked.connect(lambda: self.log_view.clear())
        controls.addWidget(clear_log)
        card.add_layout(controls)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("LogView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        card.add(self.log_view, 1)
        return card

    # -- Pestaña: ajustes ---------------------------------------------------

    def _build_settings_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 6, 6)
        layout.setSpacing(12)

        layout.addWidget(self._build_ai_settings())
        layout.addWidget(self._build_capture_settings())
        layout.addWidget(self._build_analysis_settings())
        layout.addWidget(self._build_ui_settings())

        actions = QHBoxLayout()
        actions.setSpacing(8)
        save_btn = QPushButton("Guardar ajustes")
        save_btn.setObjectName("Primary")
        save_btn.clicked.connect(self.save_settings)
        actions.addWidget(save_btn)

        reset_btn = QPushButton("Restablecer valores por defecto")
        reset_btn.clicked.connect(self.reset_settings)
        actions.addWidget(reset_btn)

        self.settings_hint = QLabel("")
        self.settings_hint.setObjectName("Hint")
        actions.addWidget(self.settings_hint)
        actions.addStretch(1)
        layout.addLayout(actions)
        layout.addStretch(1)

        scroll.setWidget(page)
        return scroll

    def _build_ai_settings(self) -> QWidget:
        card = Card("IA local (Ollama)")
        form = card.add_form()

        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        refresh = QPushButton("Actualizar lista")
        refresh.clicked.connect(self.refresh_models)
        model_row = QWidget()
        model_layout = QHBoxLayout(model_row)
        model_layout.setContentsMargins(0, 0, 0, 0)
        model_layout.addWidget(self.model_combo, 1)
        model_layout.addWidget(refresh)
        form.addRow("Modelo", model_row)

        self.base_url_input = QLineEdit()
        self.base_url_input.setPlaceholderText("http://localhost:11434")
        form.addRow("Servidor", self.base_url_input)

        self.temperature_input = QDoubleSpinBox()
        self.temperature_input.setRange(0.0, 1.5)
        self.temperature_input.setSingleStep(0.05)
        self.temperature_input.setDecimals(2)
        form.addRow("Temperatura", self.temperature_input)

        self.timeout_input = QSpinBox()
        self.timeout_input.setRange(10, 600)
        self.timeout_input.setSuffix(" s")
        form.addRow("Timeout", self.timeout_input)

        self.schema_check = QCheckBox(
            "Forzar el formato de respuesta con esquema JSON (recomendado)"
        )
        form.addRow("", self.schema_check)
        return card

    def _build_capture_settings(self) -> QWidget:
        card = Card("Captura y OCR")
        form = card.add_form()

        self.monitor_combo = QComboBox()
        self._populate_monitors()
        form.addRow("Monitor", self.monitor_combo)

        self.lang_input = QLineEdit()
        self.lang_input.setPlaceholderText("spa+eng")
        form.addRow("Idiomas OCR", self.lang_input)

        self.psm_input = QSpinBox()
        self.psm_input.setRange(0, 13)
        form.addRow("Modo de segmentación (psm)", self.psm_input)

        self.min_conf_input = QSpinBox()
        self.min_conf_input.setRange(0, 100)
        form.addRow("Confianza mínima por palabra", self.min_conf_input)

        self.upscale_input = QDoubleSpinBox()
        self.upscale_input.setRange(0.5, 3.0)
        self.upscale_input.setSingleStep(0.25)
        self.upscale_input.setDecimals(2)
        self.upscale_input.setToolTip(
            "Aumentar la imagen antes del OCR mejora el texto pequeño, "
            "pero cada pasada tarda más."
        )
        form.addRow("Reescalado antes del OCR", self.upscale_input)

        self.grayscale_check = QCheckBox("Convertir a escala de grises")
        form.addRow("", self.grayscale_check)

        self.tesseract_input = QLineEdit()
        self.tesseract_input.setPlaceholderText("(detección automática)")
        browse = QPushButton("Examinar…")
        browse.clicked.connect(self._browse_tesseract)
        tess_row = QWidget()
        tess_layout = QHBoxLayout(tess_row)
        tess_layout.setContentsMargins(0, 0, 0, 0)
        tess_layout.addWidget(self.tesseract_input, 1)
        tess_layout.addWidget(browse)
        form.addRow("Ruta de tesseract.exe", tess_row)

        self.tessdata_input = QLineEdit()
        self.tessdata_input.setPlaceholderText("(la de la instalación de Tesseract)")
        self.tessdata_input.setToolTip(
            "Carpeta con ficheros .traineddata. Úsala para añadir idiomas "
            "(por ejemplo 'spa') sin permisos de administrador."
        )
        browse_data = QPushButton("Examinar…")
        browse_data.clicked.connect(self._browse_tessdata)
        data_row = QWidget()
        data_layout = QHBoxLayout(data_row)
        data_layout.setContentsMargins(0, 0, 0, 0)
        data_layout.addWidget(self.tessdata_input, 1)
        data_layout.addWidget(browse_data)
        form.addRow("Carpeta de idiomas", data_row)
        return card

    def _build_analysis_settings(self) -> QWidget:
        card = Card("Análisis")
        form = card.add_form()

        self.interval_input = QDoubleSpinBox()
        self.interval_input.setRange(0.5, 600.0)
        self.interval_input.setSingleStep(0.5)
        self.interval_input.setSuffix(" s")
        form.addRow("Intervalo base", self.interval_input)

        self.test_interval_input = QDoubleSpinBox()
        self.test_interval_input.setRange(0.5, 120.0)
        self.test_interval_input.setSingleStep(0.5)
        self.test_interval_input.setSuffix(" s")
        form.addRow("Espera tras un test", self.test_interval_input)

        self.open_interval_input = QDoubleSpinBox()
        self.open_interval_input.setRange(1.0, 600.0)
        self.open_interval_input.setSingleStep(1.0)
        self.open_interval_input.setSuffix(" s")
        form.addRow("Espera tras una pregunta abierta", self.open_interval_input)

        self.min_confidence_input = QDoubleSpinBox()
        self.min_confidence_input.setRange(0.0, 1.0)
        self.min_confidence_input.setSingleStep(0.05)
        self.min_confidence_input.setDecimals(2)
        self.min_confidence_input.setToolTip(
            "Por debajo de este valor no se muestra ni se notifica nada."
        )
        form.addRow("Confianza mínima para actuar", self.min_confidence_input)

        self.web_check = QCheckBox("Buscar en la web en preguntas abiertas")
        form.addRow("", self.web_check)

        self.theory_check = QCheckBox("Usar los apuntes locales como contexto")
        form.addRow("", self.theory_check)

        self.skip_frames_check = QCheckBox(
            "Saltar el OCR si la pantalla no ha cambiado"
        )
        form.addRow("", self.skip_frames_check)

        self.theory_status = QLabel("")
        self.theory_status.setObjectName("Hint")
        self.theory_status.setWordWrap(True)
        form.addRow("Apuntes", self.theory_status)
        return card

    def _build_ui_settings(self) -> QWidget:
        card = Card("Interfaz y overlay")
        form = card.add_form()

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["dark", "light"])
        self.theme_combo.currentTextChanged.connect(self.apply_theme)
        form.addRow("Tema", self.theme_combo)

        self.position_combo = QComboBox()
        self.position_combo.addItems(
            ["top-left", "top-right", "bottom-left", "bottom-right"]
        )
        form.addRow("Posición del badge", self.position_combo)

        self.badge_size_input = QSpinBox()
        self.badge_size_input.setRange(32, 160)
        self.badge_size_input.setSuffix(" px")
        form.addRow("Tamaño del badge", self.badge_size_input)

        self.badge_duration_input = QSpinBox()
        self.badge_duration_input.setRange(500, 60000)
        self.badge_duration_input.setSingleStep(500)
        self.badge_duration_input.setSuffix(" ms")
        form.addRow("Duración en pantalla", self.badge_duration_input)

        self.badge_opacity_input = QDoubleSpinBox()
        self.badge_opacity_input.setRange(0.2, 1.0)
        self.badge_opacity_input.setSingleStep(0.05)
        self.badge_opacity_input.setDecimals(2)
        form.addRow("Opacidad", self.badge_opacity_input)

        self.show_open_check = QCheckBox(
            "Mostrar también las respuestas abiertas en el overlay"
        )
        form.addRow("", self.show_open_check)

        self.notifications_check = QCheckBox("Notificaciones de Windows")
        form.addRow("", self.notifications_check)

        self.clipboard_check = QCheckBox(
            "Copiar automáticamente las respuestas abiertas"
        )
        form.addRow("", self.clipboard_check)

        self.tray_check = QCheckBox("Minimizar a la bandeja del sistema")
        form.addRow("", self.tray_check)

        preview = QPushButton("Previsualizar overlay")
        preview.clicked.connect(self._preview_overlay)
        form.addRow("", preview)
        return card

    # -- Pestaña: diagnóstico ----------------------------------------------

    def _build_diagnostics_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(12)

        card = Card("Comprobaciones del entorno")
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for label, slot in (
            ("Probar Ollama", self.check_ollama),
            ("Probar OCR", self.check_ocr),
            ("Reindexar apuntes", self.reindex_theory),
            ("Resumen del entorno", self.show_environment),
        ):
            btn = QPushButton(label)
            btn.clicked.connect(slot)
            buttons.addWidget(btn)
        buttons.addStretch(1)
        card.add_layout(buttons)

        self.diagnostics_view = QPlainTextEdit()
        self.diagnostics_view.setObjectName("LogView")
        self.diagnostics_view.setReadOnly(True)
        self.diagnostics_view.setPlaceholderText(
            "Ejecuta una comprobación para ver el resultado aquí."
        )
        card.add(self.diagnostics_view, 1)
        layout.addWidget(card, 1)

        notice = Card("Aviso de uso")
        text = QLabel(
            "Esta aplicación es una demo educativa pensada para cuestionarios "
            "propios o controlados (aprender sobre OCR, overlays y modelos de "
            "lenguaje locales). No está pensada para pruebas evaluables reales "
            "ni para ningún uso que infrinja normas académicas o de examen."
        )
        text.setWordWrap(True)
        text.setObjectName("Warning")
        notice.add(text)
        layout.addWidget(notice)
        return page

    # -- Barra de estado ----------------------------------------------------

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        self.status_summary = QLabel("Listo.")
        bar.addWidget(self.status_summary, 1)
        self.hotkey_label = QLabel("")
        bar.addPermanentWidget(self.hotkey_label)
        bar.addPermanentWidget(QLabel(f"v{__version__}"))

    # ------------------------------------------------------------- Arranque

    def _install_log_bridge(self) -> None:
        """Conecta el logging de la app con la vista de registro."""
        self._log_bridge = _LogBridge()
        self._log_bridge.message.connect(self._on_log_record)
        handler = QtLogHandler(self._log_bridge)
        handler.setLevel(logging.DEBUG)
        logging.getLogger("app").addHandler(handler)
        self._log_handler = handler

    def _announce_startup(self) -> None:
        self.append_log(f"{__app_name__} v{__version__} listo.")
        if self.theory.available:
            self.append_log(
                f"Apuntes: {self.theory.num_chunks} pasajes de "
                f"{len(self.theory.sources)} documento(s)."
            )
        else:
            self.append_log(
                "Apuntes: ninguno. Coloca PDF/TXT/MD en la carpeta 'theory/'."
            )
        self._refresh_theory_status()

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(__app_name__)

        menu = QMenu()
        self._tray_toggle = QAction("Iniciar", self)
        self._tray_toggle.triggered.connect(self.toggle_running)
        menu.addAction(self._tray_toggle)

        show_action = QAction("Mostrar ventana", self)
        show_action.triggered.connect(self._restore_window)
        menu.addAction(show_action)

        menu.addSeparator()
        quit_action = QAction("Salir", self)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(quit_action)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _setup_hotkeys(self) -> None:
        """Registra el cierre de emergencia (global) y su respaldo local."""
        self.hotkeys = GlobalHotkeys(hwnd=int(self.winId()))
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self.hotkeys)

        combo = self.config.panic_hotkey or "Ctrl+F12"
        registered = self.hotkeys.register(combo, self.emergency_close)
        scope = "global" if registered else "solo con la app enfocada"
        self.hotkey_label.setText(f"Cierre de emergencia: {combo} ({scope})")
        self.append_log(f"Cierre de emergencia: {combo} ({scope}).")

        shortcut = QShortcut(QKeySequence(combo), self)
        shortcut.activated.connect(self.emergency_close)

    # ------------------------------------------------------ Ajustes <-> UI

    def _populate_monitors(self) -> None:
        self.monitor_combo.clear()
        monitors = ScreenCapture.list_monitors()
        if not monitors:
            self.monitor_combo.addItem("Monitor principal", 1)
            return
        for info in monitors:
            self.monitor_combo.addItem(info.label, info.index)

    def _load_settings_into_ui(self) -> None:
        cfg = self.config

        self.model_combo.setCurrentText(cfg.ollama.model)
        self.base_url_input.setText(cfg.ollama.base_url)
        self.temperature_input.setValue(cfg.ollama.temperature)
        self.timeout_input.setValue(int(cfg.ollama.request_timeout))
        self.schema_check.setChecked(cfg.ollama.use_json_schema)

        index = self.monitor_combo.findData(cfg.capture.monitor_index)
        self.monitor_combo.setCurrentIndex(max(0, index))
        self.lang_input.setText(cfg.ocr.languages)
        self.psm_input.setValue(cfg.ocr.psm)
        self.min_conf_input.setValue(cfg.ocr.min_word_confidence)
        self.upscale_input.setValue(cfg.ocr.upscale)
        self.grayscale_check.setChecked(cfg.ocr.grayscale)
        self.tesseract_input.setText(cfg.ocr.tesseract_cmd)
        self.tessdata_input.setText(cfg.ocr.tessdata_dir)

        self.interval_input.setValue(cfg.analysis.interval_seconds)
        self.test_interval_input.setValue(cfg.analysis.test_interval_seconds)
        self.open_interval_input.setValue(cfg.analysis.open_interval_seconds)
        self.min_confidence_input.setValue(cfg.analysis.min_confidence)
        self.web_check.setChecked(cfg.analysis.use_web_search)
        self.theory_check.setChecked(cfg.analysis.use_theory)
        self.skip_frames_check.setChecked(cfg.analysis.skip_unchanged_frames)

        self.theme_combo.setCurrentText(cfg.ui.theme)
        self.position_combo.setCurrentText(cfg.overlay.position)
        self.badge_size_input.setValue(cfg.overlay.size)
        self.badge_duration_input.setValue(cfg.overlay.duration_ms)
        self.badge_opacity_input.setValue(cfg.overlay.opacity)
        self.show_open_check.setChecked(cfg.overlay.show_open_answers)
        self.notifications_check.setChecked(cfg.ui.notifications)
        self.clipboard_check.setChecked(cfg.ui.copy_open_answers)
        self.tray_check.setChecked(cfg.ui.minimize_to_tray)

    def _collect_settings_from_ui(self) -> AppConfig:
        cfg = self.config

        cfg.ollama.model = self.model_combo.currentText().strip() or cfg.ollama.model
        cfg.ollama.base_url = (
            self.base_url_input.text().strip() or "http://localhost:11434"
        ).rstrip("/")
        cfg.ollama.temperature = float(self.temperature_input.value())
        cfg.ollama.request_timeout = float(self.timeout_input.value())
        cfg.ollama.use_json_schema = self.schema_check.isChecked()

        cfg.capture.monitor_index = int(self.monitor_combo.currentData() or 1)
        cfg.ocr.languages = self.lang_input.text().strip() or "spa+eng"
        cfg.ocr.psm = int(self.psm_input.value())
        cfg.ocr.min_word_confidence = int(self.min_conf_input.value())
        cfg.ocr.upscale = float(self.upscale_input.value())
        cfg.ocr.grayscale = self.grayscale_check.isChecked()
        cfg.ocr.tesseract_cmd = self.tesseract_input.text().strip()
        cfg.ocr.tessdata_dir = self.tessdata_input.text().strip()

        cfg.analysis.interval_seconds = float(self.interval_input.value())
        cfg.analysis.test_interval_seconds = float(self.test_interval_input.value())
        cfg.analysis.open_interval_seconds = float(self.open_interval_input.value())
        cfg.analysis.min_confidence = float(self.min_confidence_input.value())
        cfg.analysis.use_web_search = self.web_check.isChecked()
        cfg.analysis.use_theory = self.theory_check.isChecked()
        cfg.analysis.skip_unchanged_frames = self.skip_frames_check.isChecked()

        cfg.ui.theme = self.theme_combo.currentText()
        cfg.overlay.position = self.position_combo.currentText()
        cfg.overlay.size = int(self.badge_size_input.value())
        cfg.overlay.duration_ms = int(self.badge_duration_input.value())
        cfg.overlay.opacity = float(self.badge_opacity_input.value())
        cfg.overlay.show_open_answers = self.show_open_check.isChecked()
        cfg.ui.notifications = self.notifications_check.isChecked()
        cfg.ui.copy_open_answers = self.clipboard_check.isChecked()
        cfg.ui.minimize_to_tray = self.tray_check.isChecked()
        return cfg

    def _apply_settings_to_services(self) -> None:
        """Propaga la configuración actual a los servicios ya instanciados."""
        self.ollama.configure(self.config.ollama)
        self.ocr.configure(self.config.ocr)
        self.capture.settings = self.config.capture
        self.overlay.apply_settings(self.config.overlay)
        self.notifier.enabled = self.config.ui.notifications

    def save_settings(self) -> None:
        """Guarda la configuración en disco y la aplica en caliente."""
        self._collect_settings_from_ui()
        self._apply_settings_to_services()
        try:
            path = self.config.save()
        except OSError as exc:
            QMessageBox.warning(self, "Ajustes", f"No se pudo guardar: {exc}")
            return
        self.settings_hint.setText(f"Guardado en {path}")
        self.append_log("Ajustes guardados.")
        if self.worker is not None:
            self.append_log(
                "Nota: algunos cambios se aplican al reiniciar el análisis."
            )

    def reset_settings(self) -> None:
        """Vuelve a los valores por defecto (tras confirmación)."""
        answer = QMessageBox.question(
            self,
            "Restablecer ajustes",
            "¿Seguro que quieres volver a los valores por defecto?",
        )
        if answer is not QMessageBox.StandardButton.Yes:
            return
        self.config = AppConfig()
        self._load_settings_into_ui()
        self._apply_settings_to_services()
        self.apply_theme(self.config.ui.theme)
        self.append_log("Ajustes restablecidos.")

    def apply_theme(self, theme: str) -> None:
        """Aplica la hoja de estilos del tema a toda la aplicación."""
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(theme))
        self.config.ui.theme = theme

    # ------------------------------------------------------------ Ejecución

    @property
    def is_running(self) -> bool:
        return self.thread is not None

    def toggle_running(self) -> None:
        self.stop() if self.is_running else self.start()

    def start(self) -> None:
        """Arranca el worker de análisis en su propio hilo."""
        if self.is_running:
            return

        self._collect_settings_from_ui()
        self._apply_settings_to_services()
        self.notifier.reset()

        self.worker = AnalysisWorker(
            config=self.config,
            ollama_client=self.ollama,
            ocr_engine=self.ocr,
            screen_capture=self.capture,
            theory_index=self.theory,
        )
        self.thread = QThread(self)
        self.worker.moveToThread(self.thread)

        self.thread.started.connect(self.worker.run)
        self.worker.status_changed.connect(self.set_status)
        self.worker.result_ready.connect(self.on_result)
        self.worker.show_answer.connect(self.on_show_answer)
        self.worker.hide_answer.connect(self.overlay.hide)
        self.worker.open_question.connect(self.on_open_question)
        self.worker.copy_answer.connect(self.on_copy_answer)
        self.worker.question_answered.connect(self.on_question_answered)
        self.worker.stats_changed.connect(self.on_stats)
        self.worker.fatal_error.connect(self.on_fatal_error)
        self.worker.finished.connect(self._on_worker_finished)

        self.thread.start()
        self._set_running_ui(True)

    def stop(self) -> None:
        """Pide al worker que se detenga de forma ordenada."""
        if self.worker is None:
            return
        self.append_log("Deteniendo…")
        self.start_btn.setEnabled(False)
        self.worker.request_stop()
        self.overlay.hide()

    def _on_worker_finished(self) -> None:
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait(3000)
        self.thread = None
        self.worker = None
        self.overlay.hide()
        self._set_running_ui(False)
        self.set_status("Detenido")

    def _set_running_ui(self, running: bool) -> None:
        self.start_btn.setEnabled(True)
        self.start_btn.setText("Detener" if running else "Iniciar")
        self.start_btn.setObjectName("Danger" if running else "Primary")
        # Reaplicar el estilo para que el nuevo objectName tenga efecto.
        self.start_btn.style().unpolish(self.start_btn)
        self.start_btn.style().polish(self.start_btn)
        self.status_pill.set_state(
            "running" if running else "idle", "En ejecución" if running else "Detenido"
        )
        if self.tray is not None:
            self._tray_toggle.setText("Detener" if running else "Iniciar")
        self.tabs.setTabEnabled(1, not running)

    # -------------------------------------------------------------- Señales

    def set_status(self, text: str) -> None:
        state = "idle"
        lowered = text.lower()
        if "analizando" in lowered or "buscando" in lowered:
            state = "busy"
        elif "ejecución" in lowered:
            state = "running"
        self.status_pill.set_state(state, text)

    def on_result(self, result: AnalysisResult) -> None:
        """Refresca la tarjeta de resultado."""
        self._current_answer = result.answer
        self.copy_btn.setEnabled(bool(result.answer))

        if result.kind is QuestionKind.TEST:
            self.answer_value.setText(result.answer[:2].upper() or "?")
            self.answer_text.setText(_KIND_LABEL[result.kind])
        elif result.kind is QuestionKind.OPEN:
            self.answer_value.setText("¶")
            self.answer_text.setText(result.answer or "(sin respuesta)")
        else:
            self.answer_value.setText("—")
            self.answer_text.setText(result.explanation or "Sin pregunta detectada.")

        percent = int(result.confidence * 100)
        self.confidence_bar.setValue(percent)
        self.confidence_value.setText(f"{percent} %")

        meta: list[str] = []
        if result.model:
            meta.append(result.model)
        if result.latency_ms:
            meta.append(human_duration(result.latency_ms))
        if result.used_context:
            meta.append("con contexto")
        if result.explanation and result.kind is not QuestionKind.NONE:
            meta.append(result.explanation)
        self.answer_meta.setText(" · ".join(meta))

    def on_show_answer(self, content: str, highlight) -> None:
        self.overlay.show_answer(content, highlight)

    def on_open_question(self, answer: str) -> None:
        if answer and self.config.ui.copy_open_answers:
            QGuiApplication.clipboard().setText(answer)
            self.append_log("Respuesta copiada al portapapeles (Ctrl+V para pegar).")
        if self.notifier.notify_open_question(answer):
            self.append_log("Notificación de pregunta abierta mostrada.")

    def on_copy_answer(self, answer: str) -> None:
        if not self.config.ui.copy_open_answers or not answer:
            return
        clipboard = QGuiApplication.clipboard()
        if clipboard.text() != answer:
            clipboard.setText(answer)

    def on_question_answered(self, entry: HistoryEntry) -> None:
        row = self.history_table.rowCount()
        self.history_table.insertRow(row)
        values = [
            entry.clock,
            _KIND_LABEL.get(entry.kind, entry.kind.value),
            entry.question or "(sin enunciado)",
            entry.answer,
            f"{entry.confidence:.2f}",
        ]
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            self.history_table.setItem(row, column, item)
        self.history_table.scrollToBottom()

    def on_stats(self, stats: SessionStats) -> None:
        self.stat_tiles["cycles"].set_value(stats.cycles)
        self.stat_tiles["ocr"].set_value(stats.ocr_runs)
        self.stat_tiles["ai"].set_value(stats.ai_calls)
        self.stat_tiles["answered"].set_value(stats.answered)
        self.stat_tiles["skipped"].set_value(stats.skipped_frames)
        self.stat_tiles["latency"].set_value(
            human_duration(stats.avg_latency_ms) if stats.avg_latency_ms else "—"
        )
        self.status_summary.setText(
            f"{stats.cycles} ciclos · {stats.ai_calls} consultas a la IA · "
            f"{stats.answered} respondidas"
        )

    def on_fatal_error(self, message: str) -> None:
        self.append_log(f"ERROR: {message}")
        self.status_pill.set_state("error", "Error")
        QMessageBox.critical(self, "Error", message)

    # ------------------------------------------------------------ Registro

    def append_log(self, message: str) -> None:
        """Registra un mensaje: fichero, consola y vista de la interfaz.

        Pasa por ``logging`` a propósito, para que exista un único camino y la
        vista no muestre la misma línea dos veces.
        """
        log.info(message)

    def _on_log_record(self, message: str, level: int) -> None:
        """Único punto que escribe en la vista de registro."""
        if level < self._log_min_level:
            return
        self.log_view.appendPlainText(message)
        self.log_view.moveCursor(QTextCursor.MoveOperation.End)

    def _on_log_level_changed(self, name: str) -> None:
        self._log_min_level = getattr(logging, name, logging.INFO)

    def _open_logs_folder(self) -> None:
        folder = default_log_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(str(folder))  # noqa: S606 - abrir el explorador
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except Exception as exc:  # noqa: BLE001
            QMessageBox.information(self, "Logs", f"Carpeta de logs: {folder}\n{exc}")

    # ------------------------------------------------------- Diagnósticos

    def _diag(self, text: str) -> None:
        self.diagnostics_view.appendPlainText(text)
        self.diagnostics_view.moveCursor(QTextCursor.MoveOperation.End)

    def refresh_models(self) -> None:
        """Rellena el desplegable con los modelos descargados en Ollama."""
        self.ollama.configure(
            replace(self.config.ollama, base_url=self.base_url_input.text().strip()
                    or self.config.ollama.base_url)
        )
        current = self.model_combo.currentText()
        models = self.ollama.list_models()
        self.model_combo.clear()
        if models:
            self.model_combo.addItems(models)
            self.append_log(f"Modelos disponibles: {', '.join(models)}")
        self.model_combo.setCurrentText(current)
        if not models:
            self.append_log("No se pudo obtener la lista de modelos de Ollama.")

    def check_ollama(self) -> None:
        self._collect_settings_from_ui()
        self.ollama.configure(self.config.ollama)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ok, message = self.ollama.test_connection()
        finally:
            QApplication.restoreOverrideCursor()
        self._diag(("[OK] " if ok else "[FALLO] ") + message)

    def check_ocr(self) -> None:
        self._collect_settings_from_ui()
        self.ocr.configure(self.config.ocr)
        self.capture.settings = self.config.capture
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            version = self.ocr.check_available()
            capture = self.capture.capture()
            if capture is None:
                raise RuntimeError("No se pudo capturar la pantalla.")
            result = self.ocr.run(capture.image)
            languages = ", ".join(self.ocr.available_languages()) or "(desconocidos)"
            preview = clean_text(result.text)[:400] or "(sin texto)"
            self._diag(
                f"[OK] Tesseract {version} en {self.ocr.tesseract_path}\n"
                f"     Idiomas instalados: {languages}\n"
                f"     Palabras detectadas: {result.word_count} en "
                f"{human_duration(result.duration_ms)}\n"
                f"     Texto:\n{preview}\n"
            )
        except TesseractNotFoundError as exc:
            self._diag(f"[FALLO] {exc}")
        except Exception as exc:  # noqa: BLE001
            self._diag(f"[FALLO] Error en OCR: {exc}")
        finally:
            QApplication.restoreOverrideCursor()

    def reindex_theory(self) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.theory.reload(self.config.theory)
        finally:
            QApplication.restoreOverrideCursor()
        self._refresh_theory_status()
        self._diag(
            f"[OK] Apuntes: {self.theory.num_chunks} pasajes de "
            f"{len(self.theory.sources)} documento(s).\n"
            f"     Carpetas: {', '.join(self.config.theory.resolved_folders())}\n"
            f"     Documentos: {', '.join(self.theory.sources) or '(ninguno)'}"
        )

    def show_environment(self) -> None:
        from ..config import default_config_path

        tesseract = locate_tesseract(self.config.ocr.tesseract_cmd) or "(no encontrado)"
        monitors = ScreenCapture.list_monitors()
        self._diag(
            "Resumen del entorno\n"
            f"  Python:      {sys.version.split()[0]}\n"
            f"  Config:      {default_config_path()}\n"
            f"  Logs:        {default_log_path()}\n"
            f"  Tesseract:   {tesseract}\n"
            f"  Ollama:      {self.config.ollama.base_url} "
            f"(modelo {self.config.ollama.model})\n"
            f"  Monitores:   {len(monitors)}\n"
            + "".join(f"    - {m.label}\n" for m in monitors)
        )

    def _refresh_theory_status(self) -> None:
        if self.theory.available:
            self.theory_status.setText(
                f"{self.theory.num_chunks} pasajes · "
                f"{', '.join(self.theory.sources)}"
            )
        else:
            self.theory_status.setText(
                "Sin documentos. Coloca PDF/TXT/MD en "
                f"{', '.join(self.config.theory.resolved_folders())}"
            )
        self.theory_check.setEnabled(self.theory.available)

    # ------------------------------------------------------------- Acciones

    def _copy_current_answer(self) -> None:
        answer = getattr(self, "_current_answer", "")
        if answer:
            QGuiApplication.clipboard().setText(answer)
            self.append_log("Respuesta copiada al portapapeles.")

    def _copy_selected_history(self) -> None:
        row = self.history_table.currentRow()
        if row < 0:
            return
        item = self.history_table.item(row, 3)
        if item is not None:
            QGuiApplication.clipboard().setText(item.text())
            self.append_log("Respuesta del historial copiada al portapapeles.")

    def _browse_tessdata(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Selecciona la carpeta con los ficheros .traineddata"
        )
        if folder:
            self.tessdata_input.setText(folder)

    def _browse_tesseract(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Selecciona tesseract.exe", "", "Ejecutables (*.exe);;Todos (*)"
        )
        if path:
            self.tesseract_input.setText(path)

    def _preview_overlay(self) -> None:
        self._collect_settings_from_ui()
        self.overlay.apply_settings(self.config.overlay)
        self.overlay.show_answer("B")

    # ---------------------------------------------------- Bandeja y cierre

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._restore_window()

    def _restore_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def emergency_close(self) -> None:
        """Cierre de emergencia: oculta todo y termina al instante."""
        try:
            self.overlay.hide()
            self.overlay.close()
        except Exception:  # noqa: BLE001
            pass
        if self.worker is not None:
            self.worker.request_stop()
        log.info("CIERRE DE EMERGENCIA (%s).", self.config.panic_hotkey)
        for handler in logging.getLogger().handlers:
            try:
                handler.flush()
            except Exception:  # noqa: BLE001
                pass
        os._exit(0)

    def quit_app(self) -> None:
        """Salida ordenada desde la bandeja."""
        self._quitting = True
        self.close()

    def changeEvent(self, event) -> None:  # noqa: N802 (firma de Qt)
        """Oculta la ventana en la bandeja al minimizar, si está configurado."""
        super().changeEvent(event)
        if (
            event.type() == event.Type.WindowStateChange
            and self.isMinimized()
            and self.config.ui.minimize_to_tray
            and self.tray is not None
        ):
            self.hide()

    def closeEvent(self, event) -> None:  # noqa: N802 (firma de Qt)
        """Detiene el worker y guarda la geometría antes de cerrar."""
        if self.hotkeys is not None:
            self.hotkeys.unregister_all()
        if self.worker is not None:
            self.worker.request_stop()
        if self.thread is not None:
            self.thread.quit()
            self.thread.wait(3000)

        self.overlay.hide()
        self.overlay.close()
        if self.tray is not None:
            self.tray.hide()

        try:
            self.config.ui.window_geometry = bytes(
                self.saveGeometry().toBase64()
            ).decode()
            self.config.save()
        except Exception as exc:  # noqa: BLE001
            log.debug("No se pudo guardar la configuración al cerrar: %s", exc)

        logging.getLogger("app").removeHandler(self._log_handler)
        self.ollama.close()
        super().closeEvent(event)
