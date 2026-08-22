"""Motor OCR basado en pytesseract.

Extrae el texto plano y los datos por palabra (con coordenadas), necesarios
para resaltar la opción correcta en pantalla.

Mejoras respecto al enfoque ingenuo:

* el idioma efectivo se resuelve **una sola vez** y se cachea (antes se hacía
  una pasada de prueba de OCR en cada fotograma);
* preprocesado opcional (escala de grises + reescalado) que mejora bastante el
  reconocimiento de texto pequeño;
* ``psm`` y confianza mínima configurables desde los ajustes.
"""

from __future__ import annotations

import os
import shutil
import time
from typing import Any

import pytesseract
from PIL import Image
from pytesseract import Output

from .config import OcrSettings
from .models import OcrResult, OcrWord
from .utils import clean_text, get_logger

log = get_logger("ocr")

# Rutas habituales de instalación de Tesseract en Windows.
_WINDOWS_DEFAULT_PATHS = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
    os.path.expandvars(r"%USERPROFILE%\scoop\apps\tesseract\current\tesseract.exe"),
]


class TesseractNotFoundError(RuntimeError):
    """Se lanza cuando no se encuentra el ejecutable de Tesseract."""


def locate_tesseract(explicit: str = "") -> str | None:
    """Devuelve la ruta a tesseract.exe, buscándola en el orden habitual.

    Prioridad: ruta explícita de la config > variable ``TESSERACT_CMD`` > PATH
    > rutas de instalación conocidas.
    """
    if explicit and os.path.isfile(explicit):
        return explicit
    env_path = os.environ.get("TESSERACT_CMD", "")
    if env_path and os.path.isfile(env_path):
        return env_path
    on_path = shutil.which("tesseract")
    if on_path:
        return on_path
    for path in _WINDOWS_DEFAULT_PATHS:
        if path and os.path.isfile(path):
            return path
    return None


class OcrEngine:
    """Ejecuta OCR sobre imágenes PIL según unos :class:`OcrSettings`."""

    def __init__(self, settings: OcrSettings | None = None) -> None:
        self.settings = settings or OcrSettings()
        self._resolved_lang: str | None = None
        self._tessdata_applied = False
        self._lang_checked_for = ""
        self.configure()

    # -- Configuración ------------------------------------------------------

    def configure(self, settings: OcrSettings | None = None) -> None:
        """Aplica ajustes nuevos e invalida la caché de idioma si cambia."""
        if settings is not None:
            self.settings = settings
        path = locate_tesseract(self.settings.tesseract_cmd)
        if path:
            pytesseract.pytesseract.tesseract_cmd = path
        self._apply_tessdata_dir()
        if self._lang_checked_for != self.settings.languages:
            self._resolved_lang = None
            self._lang_checked_for = ""

    @property
    def tesseract_path(self) -> str | None:
        return locate_tesseract(self.settings.tesseract_cmd)

    def _apply_tessdata_dir(self) -> None:
        """Publica la carpeta de idiomas propia en ``TESSDATA_PREFIX``.

        Permite añadir idiomas (p. ej. ``spa``) sin permisos de administrador
        sobre la instalación de Tesseract. Se usa la variable de entorno y no
        ``--tessdata-dir`` porque pytesseract parte el ``config`` por espacios
        y una ruta entrecomillada llegaría con las comillas incluidas.

        Ojo: al fijarla, Tesseract deja de mirar su carpeta por defecto, así
        que esa carpeta debe contener todos los idiomas que se usen.
        """
        folder = (self.settings.tessdata_dir or "").strip()
        if folder and os.path.isdir(folder):
            os.environ["TESSDATA_PREFIX"] = folder
        elif self._tessdata_applied:
            # Se ha quitado la carpeta personalizada: volver al comportamiento
            # por defecto de Tesseract.
            os.environ.pop("TESSDATA_PREFIX", None)
        self._tessdata_applied = bool(folder and os.path.isdir(folder))

    # -- Diagnóstico --------------------------------------------------------

    def check_available(self) -> str:
        """Verifica que Tesseract esté disponible y devuelve su versión.

        Lanza :class:`TesseractNotFoundError` con un mensaje accionable si no.
        """
        self.configure()
        try:
            version = str(pytesseract.get_tesseract_version())
        except Exception as exc:  # noqa: BLE001
            raise TesseractNotFoundError(
                "No se encontró Tesseract OCR. Instálalo desde "
                "https://github.com/UB-Mannheim/tesseract/wiki o indica la ruta "
                "a tesseract.exe en Ajustes."
            ) from exc
        log.info("Tesseract %s en %s", version, self.tesseract_path)
        return version

    def available_languages(self) -> list[str]:
        """Idiomas instalados en Tesseract (lista vacía si no se puede saber)."""
        self.configure()
        try:
            return sorted(pytesseract.get_languages(config=""))
        except Exception as exc:  # noqa: BLE001
            log.debug("No se pudieron listar los idiomas de Tesseract: %s", exc)
            return []

    # -- OCR ----------------------------------------------------------------

    def run(self, image: Image.Image) -> OcrResult:
        """Ejecuta OCR completo (texto + palabras con coordenadas).

        Nunca lanza por texto vacío: devuelve un :class:`OcrResult` vacío. Solo
        lanza :class:`TesseractNotFoundError` si falta el binario.
        """
        started = time.perf_counter()
        prepared = self._preprocess(image)
        lang = self._resolve_lang()
        config = f"--psm {int(self.settings.psm)}"

        try:
            data = pytesseract.image_to_data(
                prepared, lang=lang, config=config, output_type=Output.DICT
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise TesseractNotFoundError(
                "No se encontró Tesseract OCR. Revisa la instalación o la ruta "
                "configurada en Ajustes."
            ) from exc
        except Exception as exc:  # noqa: BLE001
            log.error("Error ejecutando OCR: %s", exc)
            return OcrResult()

        scale = self._scale_factor()
        words = self._parse_words(data, scale)
        text = clean_text(self._reconstruct_text(data))
        elapsed = int((time.perf_counter() - started) * 1000)
        return OcrResult(text=text, words=words, duration_ms=elapsed)

    # -- Internos -----------------------------------------------------------

    def _scale_factor(self) -> float:
        return max(0.25, min(4.0, float(self.settings.upscale or 1.0)))

    def _preprocess(self, image: Image.Image) -> Image.Image:
        """Prepara la imagen para Tesseract (gris + reescalado opcional)."""
        prepared = image
        if self.settings.grayscale:
            prepared = prepared.convert("L")
        scale = self._scale_factor()
        if abs(scale - 1.0) > 0.01:
            new_size = (
                max(1, int(prepared.width * scale)),
                max(1, int(prepared.height * scale)),
            )
            prepared = prepared.resize(new_size, Image.Resampling.LANCZOS)
        return prepared

    def _resolve_lang(self) -> str | None:
        """Idioma válido para esta instalación, resuelto una sola vez.

        Prueba el idioma configurado; si algún componente falta, cae a "eng" y
        finalmente al idioma por defecto de Tesseract.
        """
        if self._resolved_lang is not None or self._lang_checked_for:
            return self._resolved_lang

        wanted = (self.settings.languages or "").strip()
        installed = set(self.available_languages())
        candidate: str | None = None

        if wanted and installed:
            parts = [p for p in wanted.split("+") if p]
            present = [p for p in parts if p in installed]
            if len(present) == len(parts) and parts:
                candidate = wanted
            elif present:
                candidate = "+".join(present)
                log.warning(
                    "Idiomas no instalados en Tesseract (%s); usando '%s'.",
                    ", ".join(p for p in parts if p not in installed),
                    candidate,
                )
            elif "eng" in installed:
                candidate = "eng"
                log.warning("Idioma '%s' no disponible; usando 'eng'.", wanted)
        elif wanted:
            # No hemos podido listar idiomas: confiamos en lo configurado.
            candidate = wanted

        self._resolved_lang = candidate
        self._lang_checked_for = self.settings.languages
        return candidate

    def _parse_words(self, data: dict[str, Any], scale: float) -> list[OcrWord]:
        """Convierte la salida de image_to_data en objetos :class:`OcrWord`.

        Las coordenadas se devuelven en el espacio de la imagen ORIGINAL (se
        deshace el reescalado del preprocesado).
        """
        words: list[OcrWord] = []
        texts = data.get("text", [])
        n = len(texts)
        min_conf = float(self.settings.min_word_confidence)

        for i in range(n):
            text = str(texts[i]).strip()
            if not text:
                continue
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError, KeyError):
                conf = -1.0
            if conf < min_conf:
                continue
            words.append(
                OcrWord(
                    text=text,
                    conf=conf,
                    left=int(data["left"][i] / scale),
                    top=int(data["top"][i] / scale),
                    width=int(data["width"][i] / scale),
                    height=int(data["height"][i] / scale),
                    line_num=int(_at(data, "line_num", i)),
                    par_num=int(_at(data, "par_num", i)),
                    block_num=int(_at(data, "block_num", i)),
                )
            )
        return words

    @staticmethod
    def _reconstruct_text(data: dict[str, Any]) -> str:
        """Reconstruye el texto respetando los saltos de línea detectados."""
        texts = data.get("text", [])
        n = len(texts)
        lines: list[str] = []
        current_key = None
        current_words: list[str] = []

        for i in range(n):
            text = str(texts[i]).strip()
            if not text:
                continue
            key = (
                _at(data, "block_num", i),
                _at(data, "par_num", i),
                _at(data, "line_num", i),
            )
            if key != current_key:
                if current_words:
                    lines.append(" ".join(current_words))
                current_words = []
                current_key = key
            current_words.append(text)

        if current_words:
            lines.append(" ".join(current_words))
        return "\n".join(lines)


def _at(data: dict[str, Any], key: str, index: int, default: int = 0) -> int:
    """Acceso seguro a las columnas opcionales de ``image_to_data``."""
    try:
        return int(data[key][index])
    except (KeyError, IndexError, TypeError, ValueError):
        return default
