"""Configuración persistente de la aplicación.

Toda la parametrización vive en un único :class:`AppConfig` serializable a
JSON. Así la GUI no esconde constantes mágicas, la app recuerda los ajustes
entre sesiones y los tests pueden construir configuraciones a medida.

Ubicación por defecto del fichero:
``%APPDATA%/ai-screen-quiz-helper/config.json`` (se puede forzar con la
variable de entorno ``AISQH_CONFIG``).
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from . import __app_slug__

# ---------------------------------------------------------------------------
# Rutas
# ---------------------------------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Carpeta de datos del usuario (config, caché, logs)."""
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base) / __app_slug__
    return Path.home() / f".{__app_slug__}"


def default_config_path() -> Path:
    """Ruta del fichero de configuración (respeta ``AISQH_CONFIG``)."""
    override = os.environ.get("AISQH_CONFIG")
    if override:
        return Path(override)
    return user_data_dir() / "config.json"


# ---------------------------------------------------------------------------
# Secciones de configuración
# ---------------------------------------------------------------------------


@dataclass
class OllamaSettings:
    """Parámetros del modelo local."""

    base_url: str = "http://localhost:11434"
    model: str = "gemma3:4b"
    temperature: float = 0.1
    request_timeout: float = 120.0
    # Cuánto mantiene Ollama el modelo cargado en memoria entre peticiones.
    keep_alive: str = "10m"
    # Límite de tokens generados: la respuesta es un JSON corto.
    max_tokens: int = 400
    # Structured outputs (``format`` con esquema JSON). Se desactiva solo si el
    # servidor es antiguo y no lo soporta.
    use_json_schema: bool = True


@dataclass
class OcrSettings:
    """Parámetros del motor OCR."""

    languages: str = "spa+eng"
    # Page segmentation mode de Tesseract (6 = bloque uniforme de texto).
    psm: int = 6
    # Confianza mínima (0-100) para conservar una palabra.
    min_word_confidence: int = 40
    # Preprocesado: escala de grises + reescalado ayuda con texto pequeño.
    grayscale: bool = True
    upscale: float = 1.0
    tesseract_cmd: str = ""
    # Carpeta alternativa de ficheros .traineddata. Útil para añadir idiomas
    # sin permisos de administrador sobre la instalación de Tesseract.
    tessdata_dir: str = ""


@dataclass
class CaptureSettings:
    """Qué parte de la pantalla se captura."""

    monitor_index: int = 1
    # Región opcional en coordenadas del monitor: [left, top, width, height].
    region: list[int] | None = None

    def region_tuple(self) -> tuple[int, int, int, int] | None:
        """Devuelve la región como tupla, o ``None`` si es pantalla completa."""
        if not self.region or len(self.region) != 4:
            return None
        left, top, width, height = (int(v) for v in self.region)
        if width <= 0 or height <= 0:
            return None
        return (left, top, width, height)


@dataclass
class AnalysisSettings:
    """Cadencia y umbrales del bucle de análisis."""

    interval_seconds: float = 5.0
    # Tras un TEST resuelto se vuelve a mirar casi al instante...
    test_interval_seconds: float = 2.0
    # ...y tras una pregunta abierta se espera (da tiempo a escribir).
    open_interval_seconds: float = 15.0
    min_confidence: float = 0.4
    use_web_search: bool = True
    use_theory: bool = True
    # Si la pantalla no ha cambiado lo suficiente, se salta el OCR (barato).
    skip_unchanged_frames: bool = True
    frame_change_threshold: float = 0.02


@dataclass
class OverlaySettings:
    """Aspecto y posición del badge de respuesta."""

    # top-left | top-right | bottom-left | bottom-right
    position: str = "bottom-left"
    margin: int = 18
    size: int = 56
    duration_ms: int = 4000
    opacity: float = 0.92
    # Muestra también la respuesta de las preguntas abiertas en el overlay.
    show_open_answers: bool = True


@dataclass
class UiSettings:
    """Preferencias de interfaz."""

    theme: str = "dark"  # dark | light
    minimize_to_tray: bool = True
    notifications: bool = True
    copy_open_answers: bool = True
    window_geometry: str = ""


@dataclass
class TheorySettings:
    """Índice RAG local de apuntes."""

    # Carpetas donde buscar PDFs/TXT/MD. Vacío => ``theory/`` del proyecto.
    folders: list[str] = field(default_factory=list)
    chunk_words: int = 130
    chunk_overlap: int = 30
    top_k: int = 3

    def resolved_folders(self) -> list[str]:
        """Carpetas efectivas a indexar."""
        if self.folders:
            return [str(f) for f in self.folders if str(f).strip()]
        return [str(PROJECT_DIR / "theory")]


@dataclass
class AppConfig:
    """Configuración completa de la aplicación."""

    ollama: OllamaSettings = field(default_factory=OllamaSettings)
    ocr: OcrSettings = field(default_factory=OcrSettings)
    capture: CaptureSettings = field(default_factory=CaptureSettings)
    analysis: AnalysisSettings = field(default_factory=AnalysisSettings)
    overlay: OverlaySettings = field(default_factory=OverlaySettings)
    ui: UiSettings = field(default_factory=UiSettings)
    theory: TheorySettings = field(default_factory=TheorySettings)
    panic_hotkey: str = "Ctrl+F12"
    log_level: str = "INFO"

    # -- Serialización ------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> AppConfig:
        """Construye la config tolerando claves ausentes, extra o mal tipadas."""
        cfg = cls()
        if not isinstance(data, dict):
            return cfg
        for f in fields(cls):
            if f.name not in data:
                continue
            value = data[f.name]
            current = getattr(cfg, f.name)
            if hasattr(current, "__dataclass_fields__"):
                setattr(cfg, f.name, _merge_section(current, value))
            elif value is not None:
                setattr(cfg, f.name, value)
        return cfg

    # -- Persistencia -------------------------------------------------------

    def save(self, path: Path | None = None) -> Path:
        """Guarda la config en disco (escritura atómica). Devuelve la ruta."""
        target = Path(path or default_config_path())
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(target)
        return target

    @classmethod
    def load(cls, path: Path | None = None) -> AppConfig:
        """Carga la config; si no existe o está corrupta, usa los valores por
        defecto (nunca lanza)."""
        target = Path(path or default_config_path())
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return cls()
        return cls.from_dict(raw)


def _merge_section(section: Any, value: Any) -> Any:
    """Aplica sobre una sección dataclass solo las claves conocidas y válidas."""
    if not isinstance(value, dict):
        return section
    for f in fields(section):
        if f.name not in value:
            continue
        new = value[f.name]
        old = getattr(section, f.name)
        # Conserva el tipo del valor por defecto cuando es casteable.
        if isinstance(old, bool):
            setattr(section, f.name, bool(new))
        elif isinstance(old, int) and not isinstance(new, bool):
            try:
                setattr(section, f.name, int(new))
            except (TypeError, ValueError):
                pass
        elif isinstance(old, float):
            try:
                setattr(section, f.name, float(new))
            except (TypeError, ValueError):
                pass
        elif isinstance(old, str):
            setattr(section, f.name, str(new))
        else:
            setattr(section, f.name, new)
    return section
