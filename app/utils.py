"""Utilidades puras: logging, limpieza de texto, hashing y parseo de JSON.

Este módulo no depende de PyQt ni de servicios externos, de modo que puede
reutilizarse y testearse de forma aislada (ver ``tests/test_utils.py``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Sequence
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from .config import user_data_dir
from .models import OcrWord

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

_LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)-16s | %(message)s"
_CONSOLE_DATE_FORMAT = "%H:%M:%S"
_FILE_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def default_log_path() -> Path:
    """Fichero de log por defecto, en la carpeta de datos del usuario."""
    return user_data_dir() / "logs" / "app.log"


def setup_logging(
    level: str | int = logging.INFO, log_file: Path | None = None
) -> logging.Logger:
    """Configura el logger raíz: consola + fichero rotativo (UTF-8).

    Es idempotente: llamarlo dos veces no duplica handlers, solo actualiza el
    nivel. Devuelve el logger del paquete para comodidad.
    """
    if isinstance(level, str):
        level = getattr(logging, level.strip().upper(), logging.INFO)

    root = logging.getLogger()
    if not any(getattr(h, "_aisqh", False) for h in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter(_LOG_FORMAT, _CONSOLE_DATE_FORMAT))
        console._aisqh = True  # type: ignore[attr-defined]
        root.addHandler(console)

        path = Path(log_file or default_log_path())
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            file_handler = RotatingFileHandler(
                path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            file_handler.setFormatter(
                logging.Formatter(_LOG_FORMAT, _FILE_DATE_FORMAT)
            )
            file_handler._aisqh = True  # type: ignore[attr-defined]
            root.addHandler(file_handler)
            logging.getLogger("app").info("Log de fichero: %s", path)
        except OSError as exc:
            logging.getLogger("app").warning(
                "No se pudo abrir el log de fichero (%s): %s", path, exc
            )

    root.setLevel(level)
    return logging.getLogger("app")


def get_logger(name: str) -> logging.Logger:
    """Devuelve un logger hijo del paquete de la app."""
    return logging.getLogger(f"app.{name}")


# ---------------------------------------------------------------------------
# Texto
# ---------------------------------------------------------------------------

# Umbral mínimo para considerar que "hay texto suficiente" en pantalla.
MIN_MEANINGFUL_CHARS = 12
MIN_MEANINGFUL_WORDS = 3

_ACCENTED = "ÁÉÍÓÚÜÑÇÀÈÌÒáéíóúüñçàèìòï"


def clean_text(text: str) -> str:
    """Normaliza el texto OCR: colapsa espacios y elimina líneas vacías."""
    if not text:
        return ""
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines).strip()


def has_enough_text(text: str) -> bool:
    """Heurística para decidir si merece la pena consultar a la IA.

    Evita llamadas innecesarias cuando la pantalla no contiene una pregunta
    legible (escritorio vacío, ruido del OCR, etc.).
    """
    if not text:
        return False
    alnum = re.sub(rf"[^0-9A-Za-z{_ACCENTED}]", "", text)
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    return len(alnum) >= MIN_MEANINGFUL_CHARS and len(words) >= MIN_MEANINGFUL_WORDS


def truncate_text(text: str, max_chars: int = 4000) -> str:
    """Recorta texto muy largo conservando el inicio (enunciado y opciones)."""
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "\n[...texto truncado...]"


def text_hash(text: str) -> str:
    """Hash estable del texto (para detectar si la pantalla cambió)."""
    return hashlib.sha1(text.strip().encode("utf-8", errors="ignore")).hexdigest()


# ---------------------------------------------------------------------------
# Parseo de la respuesta JSON de la IA
# ---------------------------------------------------------------------------


def extract_json(raw: str) -> dict[str, Any] | None:
    """Extrae el primer objeto JSON válido de la respuesta de la IA.

    Los modelos a veces envuelven el JSON en vallas markdown o añaden texto
    alrededor. Se prueban varias estrategias antes de rendirse; devuelve
    ``None`` si no logra parsear nada.
    """
    if not raw:
        return None

    candidate = raw.strip()

    # 1) Quitar vallas de markdown.
    fence = re.search(r"```(?:json)?\s*(.*?)```", candidate, re.DOTALL | re.IGNORECASE)
    if fence:
        candidate = fence.group(1).strip()

    # 2) Intento directo.
    parsed = _try_json(candidate)
    if parsed is not None:
        return parsed

    # 3) Primer bloque {...} balanceado dentro del texto.
    block = _find_balanced_object(candidate)
    if block:
        parsed = _try_json(block)
        if parsed is not None:
            return parsed

    return None


def _try_json(text: str) -> dict[str, Any] | None:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def _find_balanced_object(text: str) -> str | None:
    """Devuelve la subcadena del primer objeto JSON con llaves balanceadas.

    Ignora las llaves que aparecen dentro de cadenas para no cortar en falso.
    """
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


# ---------------------------------------------------------------------------
# Localización de la opción correcta dentro de los datos OCR
# ---------------------------------------------------------------------------


def _letter_variants(letter: str) -> set[str]:
    """Formas en que el OCR puede leer el marcador de una opción."""
    letter = letter.upper()
    return {
        letter,
        f"{letter})",
        f"{letter}.",
        f"{letter}:",
        f"{letter}-",
        f"({letter})",
        f"[{letter}]",
        f"{letter}]",
    }


def extract_answer_letter(answer: str) -> str | None:
    """Obtiene la letra de opción (A-Z) a partir del texto de respuesta.

    Acepta formatos como "A", "a)", "Opción B", "La C", "Respuesta: D".
    """
    if not answer:
        return None
    # Prioriza un marcador explícito al principio ("B)", "B.", "(B)").
    lead = re.match(r"^\s*[\(\[]?([A-Za-z])[\)\.\:\-\]]", answer)
    if lead:
        return lead.group(1).upper()
    match = re.search(r"\b([A-Za-z])\b", answer)
    if match:
        return match.group(1).upper()
    for ch in answer:
        if ch.isalpha():
            return ch.upper()
    return None


def group_lines(words: Sequence[OcrWord]) -> list[dict[str, Any]]:
    """Agrupa las palabras OCR en líneas (bloque + párrafo + línea).

    Cada línea lleva su texto, su caja envolvente en coordenadas de imagen y
    las palabras ordenadas de izquierda a derecha.
    """
    buckets: dict[tuple[int, int, int], list[OcrWord]] = {}
    for w in words:
        buckets.setdefault((w.block_num, w.par_num, w.line_num), []).append(w)

    lines: list[dict[str, Any]] = []
    for ws in buckets.values():
        ws_sorted = sorted(ws, key=lambda x: x.left)
        left = min(x.left for x in ws_sorted)
        top = min(x.top for x in ws_sorted)
        right = max(x.right for x in ws_sorted)
        bottom = max(x.bottom for x in ws_sorted)
        lines.append(
            {
                "words": ws_sorted,
                "text": " ".join(x.text for x in ws_sorted),
                "left": int(left),
                "top": int(top),
                "width": int(right - left),
                "height": int(bottom - top),
            }
        )
    lines.sort(key=lambda ln: (ln["top"], ln["left"]))
    return lines


def find_option_line_box(
    words: Sequence[OcrWord], letter: str
) -> dict[str, int] | None:
    """Caja de la LÍNEA completa que corresponde a la opción ``letter``.

    Busca el marcador ("B", "B)", "B.", ...) entre los dos primeros tokens de
    cada línea, que es donde aparece en los layouts tipo ``B) París``. Si no lo
    encuentra devuelve ``None``: es preferible no resaltar nada a resaltar en
    el sitio equivocado.
    """
    if not letter:
        return None
    variants = _letter_variants(letter)
    for line in group_lines(words):
        for w in line["words"][:2]:
            if w.text.strip().upper() in variants:
                return {
                    "left": line["left"],
                    "top": line["top"],
                    "width": line["width"],
                    "height": line["height"],
                }
    return None


# ---------------------------------------------------------------------------
# Heurísticas sobre el contenido de la pantalla
# ---------------------------------------------------------------------------

# Línea que empieza por un marcador de opción: "A)", "b.", "(C)", "D:" ...
_OPTION_LINE_RE = re.compile(r"^\s*[\(\[]?([A-Da-d])[\)\.\:\-\]]", re.MULTILINE)


def looks_like_test(text: str) -> bool:
    """¿El texto parece un test con opciones A/B/C/D?

    Se usa para decidir si merece la pena buscar en la web (en los tests no,
    para que la respuesta sea inmediata).
    """
    if not text:
        return False
    letters = {m.group(1).upper() for m in _OPTION_LINE_RE.finditer(text)}
    return len(letters) >= 2


# Verbos con los que suele empezar un enunciado sin signo de interrogación
# (castellano y catalán): "Explica el teorema...", "Defineix el concepte...".
_PROMPT_VERB_RE = re.compile(
    r"(?im)^\s*(explica|describe|descriu|define|defineix|enumera|razona|raona|"
    r"justifica|comenta|indica|se[ñn]ala|calcula|resuelve|resol|demuestra|"
    r"demostra|compara|analiza|analitza|redacta|desarrolla|desenvolupa|cita|"
    r"menciona|argumenta)\b"
)


def looks_like_question(text: str) -> bool:
    """¿Hay algo que parezca un enunciado en pantalla?

    Sirve de filtro previo: si no hay ni opciones de test ni señal de pregunta,
    no merece la pena molestar a la IA. Los modelos pequeños tienden a
    "encontrar" preguntas donde solo hay una bandeja de correo o un escritorio.
    """
    if not text:
        return False
    if "?" in text or "¿" in text:
        return True
    return bool(_PROMPT_VERB_RE.search(text))


def normalize_question(text: str) -> str:
    """Normaliza el texto de una pregunta para identificarla de forma estable."""
    return clean_text(text).lower()


def question_preview(text: str, max_len: int = 140) -> str:
    """Vista previa corta de la pregunta (para historial y logs).

    Prefiere la primera línea que parezca un enunciado (con '?' o '¿').
    """
    cleaned = clean_text(text)
    if not cleaned:
        return ""
    for line in cleaned.splitlines():
        if "?" in line or "¿" in line:
            return line.strip()[:max_len]
    return cleaned.splitlines()[0].strip()[:max_len]


# Etiqueta de respuesta ("Resposta:", "Respuesta:", "Answer:").
_ANSWER_LABEL_RE = re.compile(r"(?i)\b(resposta|respuesta|answer)\b\s*:?")
# Marcadores de hueco vacío ("(Escriu aquí...)", "(Escribe aquí...)").
_PLACEHOLDER_RE = re.compile(
    r"(?i)(escri[ubt]\w*\s+(la\s+teva\s+|aqu[íi]|tu\s+)|your\s+answer|tu\s+respuesta)"
)
# Marca el inicio de una nueva pregunta/bloque (corta el área de respuesta).
_NEW_QUESTION_RE = re.compile(r"(?i)(\bpregunta\b|\bbloc\b|\bbloque\b|secci[óo]n?\b)")


def find_first_unanswered_question(text: str) -> str | None:
    """En un documento con varias preguntas, devuelve la primera sin responder.

    Una pregunta es una línea con '?'. Su "área de respuesta" es el texto hasta
    la siguiente pregunta o cabecera de bloque; se considera sin responder si
    ese texto, quitando etiquetas y huecos, queda prácticamente vacío.

    Devuelve ``None`` si no parece un documento multi-pregunta o si todas están
    respondidas.
    """
    lines = [ln.rstrip() for ln in text.splitlines()]
    q_idx = [i for i, ln in enumerate(lines) if "?" in ln and len(ln.strip()) > 8]
    if len(q_idx) < 2:
        return None  # no es claramente un documento de varias preguntas

    for start in q_idx:
        qtext = lines[start].strip()
        answer_lines: list[str] = []
        for j in range(start + 1, len(lines)):
            ln = lines[j].strip()
            if _NEW_QUESTION_RE.search(ln) or "?" in ln:
                break
            answer_lines.append(ln)
        answer_block = " ".join(answer_lines)
        ans = re.sub(r"\([^)]*\)", " ", answer_block)
        ans = _ANSWER_LABEL_RE.sub(" ", ans)
        ans = _PLACEHOLDER_RE.sub(" ", ans)
        real = re.sub(rf"[^0-9a-z{_ACCENTED.lower()}]", "", ans.lower())
        if len(real) < 6:
            return qtext
    return None


def human_duration(ms: float) -> str:
    """Formatea una duración en milisegundos de forma legible."""
    if ms < 1000:
        return f"{int(ms)} ms"
    return f"{ms / 1000:.1f} s"


def first_non_empty(values: Iterable[str]) -> str:
    """Primer elemento no vacío de una secuencia de textos."""
    for value in values:
        if value and value.strip():
            return value.strip()
    return ""
