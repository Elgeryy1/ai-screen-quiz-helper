"""Motor OCR basado en pytesseract.

Extrae tanto el texto plano como los datos por palabra (con coordenadas),
necesarios para ubicar las opciones A/B/C/D en pantalla.

Gestiona de forma robusta los casos en que Tesseract no está instalado o el
idioma solicitado no está disponible.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import pytesseract
from PIL import Image
from pytesseract import Output

from .utils import clean_text, get_logger

log = get_logger("ocr_engine")

# Rutas habituales de instalación de Tesseract en Windows.
_WINDOWS_DEFAULT_PATHS = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
]

# Confianza mínima (0-100) para conservar una palabra en los datos de boxes.
_MIN_WORD_CONF = 30


class TesseractNotFoundError(RuntimeError):
    """Se lanza cuando no se encuentra el ejecutable de Tesseract."""


@dataclass
class OcrResult:
    """Resultado del OCR: texto limpio + palabras con coordenadas."""

    text: str
    words: List[Dict[str, Any]] = field(default_factory=list)


def _autoconfigure_tesseract_path() -> None:
    """Intenta localizar tesseract.exe si no está en el PATH (solo Windows)."""
    # Si ya está en el PATH, no hacemos nada.
    if shutil.which("tesseract"):
        return
    # Variable de entorno explícita tiene prioridad.
    env_path = os.environ.get("TESSERACT_CMD")
    if env_path and os.path.isfile(env_path):
        pytesseract.pytesseract.tesseract_cmd = env_path
        return
    for path in _WINDOWS_DEFAULT_PATHS:
        if os.path.isfile(path):
            pytesseract.pytesseract.tesseract_cmd = path
            log.info("Tesseract localizado en: %s", path)
            return


class OcrEngine:
    """Ejecuta OCR sobre imágenes PIL.

    ``lang`` puede ser algo como "spa+eng". Si el idioma no está disponible,
    se hace fallback automático a "eng" y, en última instancia, al idioma por
    defecto de Tesseract.
    """

    def __init__(self, lang: str = "spa+eng") -> None:
        self.lang = lang
        _autoconfigure_tesseract_path()

    # -- Comprobaciones -----------------------------------------------------

    def check_available(self) -> str:
        """Verifica que Tesseract esté disponible y devuelve su versión.

        Lanza :class:`TesseractNotFoundError` con un mensaje claro si no lo está.
        """
        _autoconfigure_tesseract_path()
        try:
            version = str(pytesseract.get_tesseract_version())
            log.info("Tesseract disponible, versión %s", version)
            return version
        except Exception as exc:  # noqa: BLE001
            raise TesseractNotFoundError(
                "No se encontró Tesseract OCR. Instálalo y/o define la variable "
                "de entorno TESSERACT_CMD con la ruta a tesseract.exe."
            ) from exc

    # -- OCR ----------------------------------------------------------------

    def run(self, image: Image.Image) -> OcrResult:
        """Ejecuta OCR completo (texto + datos de palabras) sobre la imagen.

        Nunca lanza por culpa de texto vacío; devuelve un :class:`OcrResult`
        con ``text`` vacío y ``words`` vacíos si no se detecta nada.

        Lanza :class:`TesseractNotFoundError` solo si el binario no existe.
        """
        lang = self._resolve_lang(image)

        try:
            data = pytesseract.image_to_data(
                image, lang=lang, output_type=Output.DICT
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise TesseractNotFoundError(
                "No se encontró Tesseract OCR. Revisa la instalación."
            ) from exc
        except Exception as exc:  # noqa: BLE001
            log.error("Error ejecutando OCR: %s", exc)
            return OcrResult(text="", words=[])

        words = self._parse_words(data)
        # Reconstruimos el texto a partir de las palabras detectadas; así el
        # texto y las coordenadas provienen de la misma pasada de OCR.
        text = clean_text(self._reconstruct_text(data))
        return OcrResult(text=text, words=words)

    # -- Internos -----------------------------------------------------------

    def _resolve_lang(self, image: Image.Image) -> Optional[str]:
        """Devuelve un idioma válido para esta instalación de Tesseract.

        Prueba el idioma configurado; si falla por idioma faltante, hace
        fallback a "eng" y luego al idioma por defecto (None).
        """
        candidates = [self.lang, "eng", None]
        # Pequeña imagen de prueba para validar el idioma sin coste real.
        probe = image.crop((0, 0, min(8, image.width), min(8, image.height)))
        for cand in candidates:
            try:
                pytesseract.image_to_string(probe, lang=cand)
                if cand != self.lang:
                    log.warning(
                        "Idioma '%s' no disponible; usando '%s'.",
                        self.lang,
                        cand or "default",
                    )
                return cand
            except pytesseract.TesseractNotFoundError:
                raise TesseractNotFoundError(
                    "No se encontró Tesseract OCR. Revisa la instalación."
                )
            except Exception:  # noqa: BLE001 - idioma faltante u otro fallo
                continue
        return None

    @staticmethod
    def _parse_words(data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Convierte la salida de image_to_data en una lista de palabras."""
        words: List[Dict[str, Any]] = []
        n = len(data.get("text", []))
        for i in range(n):
            text = str(data["text"][i]).strip()
            if not text:
                continue
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1.0
            if conf < _MIN_WORD_CONF:
                continue
            words.append(
                {
                    "text": text,
                    "conf": conf,
                    "left": int(data["left"][i]),
                    "top": int(data["top"][i]),
                    "width": int(data["width"][i]),
                    "height": int(data["height"][i]),
                    "line_num": int(data.get("line_num", [0] * n)[i]),
                    "par_num": int(data.get("par_num", [0] * n)[i]),
                    "block_num": int(data.get("block_num", [0] * n)[i]),
                }
            )
        return words

    @staticmethod
    def _reconstruct_text(data: Dict[str, Any]) -> str:
        """Reconstruye el texto respetando saltos de línea aproximados."""
        n = len(data.get("text", []))
        lines: List[str] = []
        current_line_key = None
        current_words: List[str] = []

        for i in range(n):
            text = str(data["text"][i]).strip()
            if not text:
                continue
            key = (
                data.get("block_num", [0] * n)[i],
                data.get("par_num", [0] * n)[i],
                data.get("line_num", [0] * n)[i],
            )
            if key != current_line_key:
                if current_words:
                    lines.append(" ".join(current_words))
                current_words = []
                current_line_key = key
            current_words.append(text)

        if current_words:
            lines.append(" ".join(current_words))
        return "\n".join(lines)
