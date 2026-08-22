"""Tema visual de la aplicación (hoja de estilos Qt).

Un único diccionario de tokens por tema alimenta la plantilla QSS, de modo que
cambiar un color no obliga a tocar veinte reglas repartidas por la UI.
"""

from __future__ import annotations

DARK: dict[str, str] = {
    "bg": "#0f1115",
    "surface": "#161a22",
    "surface_alt": "#1b202a",
    "surface_hover": "#212734",
    "border": "#2a3040",
    "text": "#e6e9ef",
    "muted": "#97a1b4",
    "accent": "#22c55e",
    "accent_hover": "#2ee06b",
    "accent_text": "#06210f",
    "info": "#60a5fa",
    "warn": "#f59e0b",
    "danger": "#ef4444",
    "danger_hover": "#f26060",
    "shadow": "rgba(0, 0, 0, 0.45)",
}

LIGHT: dict[str, str] = {
    "bg": "#f4f6f9",
    "surface": "#ffffff",
    "surface_alt": "#f0f2f6",
    "surface_hover": "#e8ebf1",
    "border": "#dde1e8",
    "text": "#141a24",
    "muted": "#5c6675",
    "accent": "#15a34a",
    "accent_hover": "#12b352",
    "accent_text": "#ffffff",
    "info": "#2563eb",
    "warn": "#b45309",
    "danger": "#dc2626",
    "danger_hover": "#ef4444",
    "shadow": "rgba(15, 23, 42, 0.12)",
}

_QSS_TEMPLATE = """
* {{
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 13px;
}}

QWidget {{
    background-color: {bg};
    color: {text};
}}

QToolTip {{
    background-color: {surface_alt};
    color: {text};
    border: 1px solid {border};
    padding: 6px 8px;
    border-radius: 6px;
}}

/* ------------------------------------------------------------ Tarjetas */

QFrame#Card {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 12px;
}}

QFrame#HeaderBar {{
    background-color: {surface};
    border: none;
    border-bottom: 1px solid {border};
}}

/* Las etiquetas y casillas heredan el fondo de la tarjeta, no el de la página:
   sin esto se recortan como rectángulos oscuros sobre la superficie clara. */
QFrame#Card > QLabel,
QFrame#Card QLabel,
QFrame#Card QCheckBox,
QFrame#HeaderBar QLabel {{
    background: transparent;
}}

QLabel#CardTitle {{
    color: {muted};
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 1px;
}}

QLabel#AppTitle {{
    font-size: 17px;
    font-weight: 700;
}}

QLabel#AppSubtitle,
QLabel#Hint {{
    color: {muted};
    font-size: 11px;
}}

QLabel#AnswerValue {{
    font-size: 30px;
    font-weight: 800;
    color: {accent};
}}

QLabel#AnswerText {{
    font-size: 15px;
    font-weight: 600;
}}

QLabel#StatValue {{
    font-size: 19px;
    font-weight: 700;
}}

QLabel#StatLabel {{
    color: {muted};
    font-size: 11px;
}}

QLabel#Warning {{
    color: {warn};
    font-size: 11px;
}}

/* --------------------------------------------------------------- Chips */

QLabel#StatusPill {{
    border-radius: 11px;
    padding: 3px 12px;
    font-size: 11px;
    font-weight: 700;
    background-color: {surface_alt};
    color: {muted};
    border: 1px solid {border};
}}

QLabel#StatusPill[state="running"] {{
    background-color: rgba(34, 197, 94, 0.16);
    color: {accent};
    border-color: {accent};
}}

QLabel#StatusPill[state="busy"] {{
    background-color: rgba(96, 165, 250, 0.16);
    color: {info};
    border-color: {info};
}}

QLabel#StatusPill[state="error"] {{
    background-color: rgba(239, 68, 68, 0.16);
    color: {danger};
    border-color: {danger};
}}

/* ------------------------------------------------------------- Botones */

QPushButton {{
    background-color: {surface_alt};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}}

QPushButton:hover {{ background-color: {surface_hover}; }}
QPushButton:pressed {{ background-color: {border}; }}
QPushButton:disabled {{ color: {muted}; background-color: {surface}; }}

QPushButton#Primary {{
    background-color: {accent};
    color: {accent_text};
    border: none;
    padding: 8px 22px;
}}
QPushButton#Primary:hover {{ background-color: {accent_hover}; }}
QPushButton#Primary:disabled {{ background-color: {border}; color: {muted}; }}

QPushButton#Danger {{
    background-color: {danger};
    color: #ffffff;
    border: none;
    padding: 8px 22px;
}}
QPushButton#Danger:hover {{ background-color: {danger_hover}; }}

QPushButton#Link {{
    background: transparent;
    border: none;
    color: {info};
    padding: 2px 4px;
    text-align: left;
}}
QPushButton#Link:hover {{ text-decoration: underline; }}

/* -------------------------------------------------------------- Campos */

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background-color: {surface_alt};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 6px 8px;
    selection-background-color: {accent};
    selection-color: {accent_text};
}}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus, QPlainTextEdit:focus {{
    border-color: {accent};
}}

QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QComboBox:disabled {{
    color: {muted};
}}

QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background-color: {surface_alt};
    border: 1px solid {border};
    selection-background-color: {accent};
    selection-color: {accent_text};
    outline: none;
}}

QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 16px;
    border: none;
    background: transparent;
}}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {border};
    background-color: {surface_alt};
}}
QCheckBox::indicator:checked {{
    background-color: {accent};
    border-color: {accent};
}}

/* -------------------------------------------------------------- Pestañas */

QTabWidget::pane {{
    border: none;
    top: 6px;
}}

QTabBar::tab {{
    background: transparent;
    color: {muted};
    padding: 7px 16px;
    margin-right: 4px;
    border-radius: 8px;
    font-weight: 600;
}}
QTabBar::tab:hover {{ background-color: {surface_alt}; color: {text}; }}
QTabBar::tab:selected {{ background-color: {surface}; color: {text}; border: 1px solid {border}; }}

/* --------------------------------------------------------------- Tablas */

QTableWidget {{
    background-color: {surface};
    alternate-background-color: {surface_alt};
    border: none;
    gridline-color: {border};
    selection-background-color: rgba(34, 197, 94, 0.18);
    selection-color: {text};
}}

QHeaderView::section {{
    background-color: {surface_alt};
    color: {muted};
    border: none;
    border-bottom: 1px solid {border};
    padding: 6px 8px;
    font-weight: 700;
    font-size: 11px;
}}

QTableWidget::item {{ padding: 4px 6px; }}

/* ---------------------------------------------------------------- Otros */

QPlainTextEdit#LogView {{
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    background-color: {bg};
}}

QProgressBar {{
    background-color: {surface_alt};
    border: none;
    border-radius: 5px;
    height: 8px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{ background-color: {accent}; border-radius: 5px; }}

QStatusBar {{
    background-color: {surface};
    border-top: 1px solid {border};
    color: {muted};
}}
QStatusBar::item {{ border: none; }}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {border};
    border-radius: 5px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{ background: {muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {border}; border-radius: 5px; min-width: 28px; }}

QSplitter::handle {{ background: transparent; }}
QMenu {{
    background-color: {surface};
    border: 1px solid {border};
    padding: 4px;
}}
QMenu::item {{ padding: 6px 20px; border-radius: 6px; }}
QMenu::item:selected {{ background-color: {surface_hover}; }}
"""


def tokens(theme: str) -> dict[str, str]:
    """Paleta del tema pedido ("dark" o "light")."""
    return LIGHT if str(theme).lower() == "light" else DARK


def stylesheet(theme: str = "dark") -> str:
    """Hoja de estilos completa para el tema indicado."""
    return _QSS_TEMPLATE.format(**tokens(theme))
