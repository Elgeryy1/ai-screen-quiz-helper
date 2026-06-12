"""Utilidades compartidas: logging, limpieza de texto, hashing y parseo de JSON.

Este módulo no depende de PyQt ni de servicios externos, de modo que puede
reutilizarse y testearse de forma aislada.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from logging.handlers import RotatingFileHandler
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

_LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
_DATE_FORMAT = "%H:%M:%S"
_FILE_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def default_log_path() -> str:
    """Ruta por defecto del fichero de log (carpeta ``logs/`` del proyecto)."""
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "logs", "app.log")


def setup_logging(
    level: int = logging.INFO, log_file: Optional[str] = None
) -> logging.Logger:
    """Configura el logger raíz: consola + fichero rotativo (UTF-8).

    El fichero permite revisar lo ocurrido en sesiones anteriores (la app se
    lanza con ``pythonw`` y no tiene consola visible).

    Devuelve el logger del paquete ``app`` para comodidad.
    """
    root = logging.getLogger()
    if not root.handlers:
        console = logging.StreamHandler()
        console.setFormatter(logging.Formatter(_LOG_FORMAT, _DATE_FORMAT))
        root.addHandler(console)

        # Fichero rotativo (no rompe la app si no se puede escribir).
        path = log_file or default_log_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            file_handler = RotatingFileHandler(
                path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            file_handler.setFormatter(
                logging.Formatter(_LOG_FORMAT, _FILE_DATE_FORMAT)
            )
            root.addHandler(file_handler)
            logging.getLogger("app").info("Log de fichero: %s", path)
        except Exception:  # noqa: BLE001
            pass
    root.setLevel(level)
    return logging.getLogger("app")


def get_logger(name: str) -> logging.Logger:
    """Devuelve un logger hijo del paquete de la app."""
    return logging.getLogger(f"app.{name}")


# ---------------------------------------------------------------------------
# Texto
# ---------------------------------------------------------------------------

# Caracteres alfanuméricos mínimos para considerar que "hay texto suficiente".
MIN_MEANINGFUL_CHARS = 12
MIN_MEANINGFUL_WORDS = 3


def clean_text(text: str) -> str:
    """Normaliza el texto OCR: colapsa espacios y limpia líneas vacías.

    No altera el contenido semántico; solo facilita el trabajo de la IA y
    reduce el tamaño del prompt.
    """
    if not text:
        return ""

    lines: List[str] = []
    for raw_line in text.splitlines():
        # Colapsa espacios/tabs múltiples dentro de la línea.
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines).strip()


def has_enough_text(text: str) -> bool:
    """Heurística para decidir si merece la pena consultar a la IA.

    Evita llamadas innecesarias a Ollama cuando la pantalla no contiene
    una pregunta legible (escritorio vacío, ruido, etc.).
    """
    if not text:
        return False
    alnum = re.sub(r"[^0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]", "", text)
    words = [w for w in re.split(r"\s+", text.strip()) if w]
    return len(alnum) >= MIN_MEANINGFUL_CHARS and len(words) >= MIN_MEANINGFUL_WORDS


def truncate_text(text: str, max_chars: int = 4000) -> str:
    """Recorta texto muy largo para no saturar el prompt de la IA.

    Pantallas con mucho texto se truncan de forma segura conservando el inicio,
    que suele contener el enunciado y las opciones.
    """
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "\n[...texto truncado...]"


def text_hash(text: str) -> str:
    """Hash estable del texto (para detectar si la pantalla cambió)."""
    return hashlib.sha1(text.strip().encode("utf-8", errors="ignore")).hexdigest()


# ---------------------------------------------------------------------------
# Parseo de la respuesta JSON de la IA
# ---------------------------------------------------------------------------

VALID_TYPES = {"TEST", "ABIERTA", "NADA"}


def extract_json(raw: str) -> Optional[Dict[str, Any]]:
    """Extrae el primer objeto JSON válido de la respuesta de la IA.

    Los modelos a veces envuelven el JSON en ```json ... ``` o añaden texto
    antes/después. Esta función intenta varias estrategias antes de rendirse.
    Devuelve ``None`` si no logra parsear nada.
    """
    if not raw:
        return None

    candidate = raw.strip()

    # 1) Quitar vallas de markdown ```json ... ``` o ``` ... ```
    fence = re.search(r"```(?:json)?\s*(.*?)```", candidate, re.DOTALL | re.IGNORECASE)
    if fence:
        candidate = fence.group(1).strip()

    # 2) Intento directo.
    parsed = _try_json(candidate)
    if parsed is not None:
        return parsed

    # 3) Buscar el primer bloque {...} balanceado dentro del texto.
    block = _find_balanced_object(candidate)
    if block:
        parsed = _try_json(block)
        if parsed is not None:
            return parsed

    return None


def _try_json(text: str) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except (json.JSONDecodeError, TypeError):
        return None


def _find_balanced_object(text: str) -> Optional[str]:
    """Devuelve la subcadena del primer objeto JSON con llaves balanceadas."""
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def normalize_result(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Valida y normaliza el dict de la IA a un formato seguro y consistente.

    Garantiza que siempre existan las claves esperadas con tipos correctos,
    incluso si la IA devolvió algo parcial o inválido.
    """
    result: Dict[str, Any] = {
        "tipo": "NADA",
        "respuesta": "",
        "confianza": 0.0,
        "explicacion": "",
    }
    if not isinstance(data, dict):
        return result

    tipo = str(data.get("tipo", "NADA")).strip().upper()
    result["tipo"] = tipo if tipo in VALID_TYPES else "NADA"

    result["respuesta"] = str(data.get("respuesta", "")).strip()
    result["explicacion"] = str(data.get("explicacion", "")).strip()

    try:
        conf = float(data.get("confianza", 0.0))
        result["confianza"] = max(0.0, min(1.0, conf))
    except (TypeError, ValueError):
        result["confianza"] = 0.0

    return result


# ---------------------------------------------------------------------------
# Localización de la letra correcta dentro de los datos OCR
# ---------------------------------------------------------------------------

# Variantes que puede tener una opción para la letra X: "X", "X)", "X.", "X:"...
def _letter_variants(letter: str) -> set[str]:
    letter = letter.upper()
    base = [
        letter,
        f"{letter})",
        f"{letter}.",
        f"{letter}:",
        f"{letter}-",
        f"({letter})",
        f"{letter}]",
    ]
    return {v.upper() for v in base}


def extract_answer_letter(respuesta: str) -> Optional[str]:
    """Obtiene la letra de opción (A-Z) a partir del campo ``respuesta``.

    Acepta formatos como "A", "a)", "Opción B", "La C", etc.
    """
    if not respuesta:
        return None
    match = re.search(r"\b([A-Za-z])\b", respuesta)
    if match:
        return match.group(1).upper()
    # Como último recurso, el primer carácter alfabético.
    for ch in respuesta:
        if ch.isalpha():
            return ch.upper()
    return None


def find_option_box(
    words: List[Dict[str, Any]], letter: str
) -> Optional[Dict[str, int]]:
    """Busca en los datos OCR la palabra que representa la opción ``letter``.

    ``words`` es una lista de dicts con claves: ``text``, ``left``, ``top``,
    ``width``, ``height`` (coordenadas en píxeles de la imagen capturada).

    Devuelve el box {left, top, width, height} de la coincidencia, o ``None``.
    """
    if not letter:
        return None
    variants = _letter_variants(letter)

    for word in words:
        token = str(word.get("text", "")).strip().upper()
        if token in variants:
            return {
                "left": int(word["left"]),
                "top": int(word["top"]),
                "width": int(word["width"]),
                "height": int(word["height"]),
            }
    return None


def group_lines(words: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Agrupa las palabras OCR en líneas (por bloque + número de línea).

    Devuelve una lista de líneas, cada una con su texto y su caja envolvente
    (left/top/width/height) en coordenadas de imagen, y la lista de palabras
    ordenadas de izquierda a derecha.
    """
    buckets: Dict[tuple, List[Dict[str, Any]]] = {}
    for w in words:
        # Identidad de línea según Tesseract (bloque + párrafo + línea).
        key = (
            w.get("block_num", 0),
            w.get("par_num", 0),
            w.get("line_num", 0),
        )
        buckets.setdefault(key, []).append(w)

    lines: List[Dict[str, Any]] = []
    for ws in buckets.values():
        ws_sorted = sorted(ws, key=lambda x: x["left"])
        left = min(x["left"] for x in ws_sorted)
        top = min(x["top"] for x in ws_sorted)
        right = max(x["left"] + x["width"] for x in ws_sorted)
        bottom = max(x["top"] + x["height"] for x in ws_sorted)
        lines.append(
            {
                "words": ws_sorted,
                "text": " ".join(str(x["text"]) for x in ws_sorted),
                "left": int(left),
                "top": int(top),
                "width": int(right - left),
                "height": int(bottom - top),
            }
        )
    return lines


def find_option_anchor(
    words: List[Dict[str, Any]], letter: str
) -> Optional[tuple[int, int]]:
    """Devuelve el punto (x, y) en coords de imagen donde marcar la opción.

    Estrategia, de más fiable a menos:
    1. Busca la LÍNEA cuyo primer token sea el marcador de la opción
       ("B", "B)", "B.", ...) y ancla al inicio de esa línea, centrado en
       vertical. Esto ubica correctamente layouts tipo "B) París".
    2. Si no hay, busca cualquier token suelto igual al marcador.

    Devuelve ``None`` si no encuentra nada: es preferible no marcar a marcar en
    un sitio equivocado/lejano.
    """
    if not letter:
        return None
    variants = _letter_variants(letter)

    # Busca el marcador de la opción ("B", "B)", "B.", ...) entre los PRIMEROS
    # tokens de cada línea (tolerante a viñetas/radios a la izquierda). Ancla
    # justo en el marcador. Si no aparece como marcador al inicio de una línea,
    # NO devolvemos nada: es preferible no marcar a marcar en un sitio
    # equivocado (un token suelto en mitad del texto daría posiciones lejanas).
    for line in group_lines(words):
        for w in line["words"][:2]:
            token = str(w["text"]).strip().upper()
            if token in variants:
                y = line["top"] + line["height"] // 2
                return (int(w["left"]), int(y))
    return None


# ---------------------------------------------------------------------------
# Heurísticas de tipo de pregunta e identidad de la pregunta
# ---------------------------------------------------------------------------

# Línea que empieza por un marcador de opción: "A)", "b.", "(C)", "D:" ...
_OPTION_LINE_RE = re.compile(r"^\s*[\(\[]?([A-Da-d])[\)\.\:\-\]]", re.MULTILINE)


def looks_like_test(text: str) -> bool:
    """Heurística rápida: ¿el texto parece un test con opciones A/B/C/D?

    Se usa para decidir si merece la pena buscar en la web (en los tests no,
    para mantenerlos instantáneos).
    """
    if not text:
        return False
    letters = {m.group(1).upper() for m in _OPTION_LINE_RE.finditer(text)}
    return len(letters) >= 2


def normalize_question(text: str) -> str:
    """Normaliza el texto de una pregunta para identificarla de forma estable."""
    return clean_text(text).lower()


def question_preview(text: str, max_len: int = 140) -> str:
    """Devuelve una vista previa corta de la pregunta (para historial/logs).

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
# Marcadores de hueco vacío típicos ("(Escriu aquí...)", "(Escribe aquí...)").
_PLACEHOLDER_RE = re.compile(
    r"(?i)(escri[ubt]\w*\s+(la\s+teva\s+|aqu[íi]|tu\s+)|your\s+answer|tu\s+respuesta)"
)
# Marca el inicio de una nueva pregunta/bloque (corta el área de respuesta).
_NEW_QUESTION_RE = re.compile(r"(?i)(\bpregunta\b|\bbloc\b|\bbloque\b|secci[óo]|📝|🖥)")


def find_first_unanswered_question(text: str) -> Optional[str]:
    """En un documento con varias preguntas, devuelve la PRIMERA (de arriba a
    abajo) que aún no tiene respuesta escrita. Devuelve ``None`` si no parece un
    documento multi-pregunta o si todas están respondidas.

    Una pregunta es una línea con '?'. Su "área de respuesta" es el texto hasta
    la siguiente pregunta; se considera SIN responder si ese texto, quitando
    etiquetas ("Resposta:") y huecos entre paréntesis/placeholder, queda vacío.
    """
    lines = [ln.rstrip() for ln in text.splitlines()]
    q_idx = [i for i, ln in enumerate(lines) if "?" in ln and len(ln.strip()) > 8]
    if len(q_idx) < 2:
        return None  # no es claramente un documento de varias preguntas

    for start in q_idx:
        qtext = lines[start].strip()
        # Área de respuesta: líneas tras la pregunta HASTA el siguiente marcador
        # de pregunta/bloque (para no colar la cabecera de la pregunta siguiente).
        answer_lines: List[str] = []
        for j in range(start + 1, len(lines)):
            ln = lines[j].strip()
            if _NEW_QUESTION_RE.search(ln):
                break
            answer_lines.append(ln)
        answer_block = " ".join(answer_lines)
        # Quita huecos entre paréntesis (placeholders), etiquetas y placeholders.
        ans = re.sub(r"\([^)]*\)", " ", answer_block)
        ans = _ANSWER_LABEL_RE.sub(" ", ans)
        ans = _PLACEHOLDER_RE.sub(" ", ans)
        real = re.sub(r"[^0-9a-záéíóúüñçàèìòïü]", "", ans.lower())
        if len(real) < 6:
            return qtext  # primera sin respuesta real
    return None  # todas parecen respondidas
