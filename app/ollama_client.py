"""Cliente para la IA local (Ollama).

Usa ``/api/chat`` con **structured outputs**: se le pasa a Ollama el esquema
JSON exacto que debe cumplir la respuesta, de modo que el modelo no puede
devolver markdown ni prosa alrededor. Si el servidor es antiguo y no soporta
esquemas, se reintenta con ``format: "json"`` y, en último término, se parsea
el texto a mano.

**El tipo de pregunta lo decide el código, no el modelo.** Detectar si en
pantalla hay opciones ``A) B) C)`` es un problema de patrones que Python
resuelve de forma determinista; los modelos pequeños, en cambio, tienden a
contestar "TEST" a todo. Por eso hay dos modos con esquemas distintos:

* modo test → el modelo solo elige la letra correcta;
* modo abierto → el modelo solo decide entre responder o decir que no hay
  pregunta.

Así una clasificación errónea deja de ser posible por construcción.

Gestiona los errores típicos con mensajes accionables: Ollama apagado, modelo
no descargado, timeout y JSON inválido.
"""

from __future__ import annotations

import time
from typing import Any

import requests

from .config import OllamaSettings
from .models import AnalysisResult, QuestionKind
from .utils import extract_json, get_logger, truncate_text

log = get_logger("ollama")

def _schema(tipos: list[str], respuesta: dict[str, Any]) -> dict[str, Any]:
    """Esquema JSON de la respuesta, con el tipo restringido a ``tipos``."""
    return {
        "type": "object",
        "properties": {
            "tipo": {"type": "string", "enum": tipos},
            "respuesta": respuesta,
            "confianza": {"type": "number", "minimum": 0, "maximum": 1},
            "explicacion": {"type": "string"},
        },
        "required": ["tipo", "respuesta", "confianza"],
    }


# Modo test: el tipo está fijado y la respuesta solo puede ser una letra.
TEST_SCHEMA = _schema(
    ["TEST"], {"type": "string", "pattern": "^[A-Ha-h]$", "maxLength": 1}
)
# Modo abierto: el modelo solo elige entre responder o decir que no hay pregunta.
OPEN_SCHEMA = _schema(["ABIERTA", "NADA"], {"type": "string"})

_COMMON_RULES = """
- Nunca metacomentes ("el texto contiene...", "se ve una pregunta sobre..."): \
responde el contenido, no lo que ves.
- Si se te da CONTEXTO (apuntes o búsqueda web), básate en él para dar datos exactos.
- "confianza" es un número entre 0 y 1 y debe reflejar tu certeza real: si dudas, bájala.
- "explicacion" es una frase muy breve (máximo 15 palabras)."""

TEST_SYSTEM_PROMPT = (
    """Eres un asistente que resuelve preguntas tipo test a partir de texto \
extraído por OCR de una pantalla. Ya se ha comprobado que hay opciones, así que \
tu único trabajo es elegir la correcta.

- "tipo" siempre vale "TEST".
- "respuesta" es SOLO la letra de la opción correcta (A, B, C, D...), sin \
paréntesis, sin punto y sin el texto de la opción.
- Si el texto está tan mal leído que no puedes decidir, elige la opción más \
probable y pon una confianza baja."""
    + _COMMON_RULES
)

OPEN_SYSTEM_PROMPT = (
    """Eres un asistente que responde preguntas a partir de texto extraído por \
OCR de una pantalla. Ya se ha comprobado que NO hay opciones tipo test.

Decide entre dos casos:
- "ABIERTA": hay una pregunta pendiente de responder. En "respuesta" escribe la \
RESPUESTA REAL, concreta y breve, tal cual se escribiría en el examen.
- "NADA": no hay ninguna pregunta (es una web, un escritorio, un menú, un \
documento cualquiera) o todas las preguntas ya tienen respuesta escrita debajo.

Ante la duda entre las dos, elige "NADA": es preferible callar a interrumpir \
con una respuesta a algo que no era una pregunta."""
    + _COMMON_RULES
)

USER_TEMPLATE = """{focus}{context}Texto OCR de la pantalla:
\"\"\"
{ocr_text}
\"\"\""""


class OllamaError(RuntimeError):
    """Error legible de cara al usuario relacionado con Ollama."""


class OllamaClient:
    """Cliente HTTP minimalista para Ollama."""

    def __init__(self, settings: OllamaSettings | None = None) -> None:
        self.settings = settings or OllamaSettings()
        self._session = requests.Session()
        self._schema_supported = True

    # -- Configuración ------------------------------------------------------

    def configure(self, settings: OllamaSettings) -> None:
        """Sustituye los ajustes en caliente."""
        if settings.base_url != self.settings.base_url:
            self._schema_supported = True
        self.settings = settings

    @property
    def base_url(self) -> str:
        return self.settings.base_url.rstrip("/")

    @property
    def model(self) -> str:
        return self.settings.model.strip()

    def close(self) -> None:
        self._session.close()

    # -- Diagnóstico --------------------------------------------------------

    def list_models(self) -> list[str]:
        """Modelos descargados en el servidor (lista vacía si falla)."""
        try:
            resp = self._session.get(f"{self.base_url}/api/tags", timeout=5)
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            log.debug("No se pudieron listar los modelos: %s", exc)
            return []

        models = payload.get("models", []) if isinstance(payload, dict) else []
        names = [str(m.get("name") or m.get("model") or "") for m in models]
        return sorted(n for n in names if n)

    def test_connection(self) -> tuple[bool, str]:
        """Comprueba que Ollama responde y si el modelo está disponible.

        Devuelve ``(ok, mensaje)``. No lanza excepciones.
        """
        try:
            resp = self._session.get(f"{self.base_url}/api/tags", timeout=5)
            resp.raise_for_status()
        except requests.exceptions.ConnectionError:
            return False, (
                f"No se pudo conectar con Ollama en {self.base_url}. "
                "¿Está arrancado? Prueba a ejecutar: ollama serve"
            )
        except requests.exceptions.Timeout:
            return False, "Ollama no respondió a tiempo (timeout)."
        except Exception as exc:  # noqa: BLE001
            return False, f"Error consultando Ollama: {exc}"

        models = self.list_models()
        if not models:
            return False, (
                "Ollama responde, pero no hay ningún modelo descargado. "
                f"Ejecuta: ollama pull {self.model or 'gemma3:4b'}"
            )
        if self._model_available(models):
            return True, f"Ollama OK. Modelo '{self.model}' disponible."
        return False, (
            f"El modelo '{self.model}' no está descargado.\n"
            f"Ejecuta: ollama pull {self.model}\n\n"
            f"Modelos disponibles: {', '.join(models)}"
        )

    def _model_available(self, models: list[str]) -> bool:
        """¿El modelo configurado está entre los disponibles?

        Permite escribir "gemma3" y que haga match con "gemma3:latest".
        """
        target = self.model
        if not target:
            return False
        return any(
            name == target or name.startswith(target + ":") for name in models
        )

    # -- Generación ---------------------------------------------------------

    def analyze(
        self,
        ocr_text: str,
        context: str | None = None,
        focus_question: str | None = None,
        is_test: bool = False,
    ) -> AnalysisResult:
        """Envía el texto OCR al modelo y devuelve el resultado normalizado.

        ``is_test`` lo decide quien llama (mirando si hay opciones en pantalla)
        y selecciona el modo: en modo test el esquema solo admite una letra; en
        modo abierto, responder o declarar que no hay pregunta.

        ``context`` inyecta apuntes o resultados de búsqueda web.
        ``focus_question``, si se indica, obliga a responder solo esa pregunta
        (la primera sin responder, elegida en código para respetar el orden).

        Lanza :class:`OllamaError` con un mensaje accionable ante fallos de red
        o del servidor.
        """
        prompt = self._build_prompt(ocr_text, context, focus_question)
        started = time.perf_counter()
        raw = self._chat(prompt, is_test=is_test)
        elapsed = int((time.perf_counter() - started) * 1000)

        data = extract_json(raw)
        if data is None:
            log.warning("El modelo no devolvió JSON válido: %r", raw[:300])
            result = AnalysisResult.failure("El modelo no devolvió un JSON válido.")
        else:
            result = AnalysisResult.from_payload(data)

        result.model = self.model
        result.latency_ms = elapsed
        result.used_context = bool(context)
        return self._enforce_mode(result, is_test)

    @staticmethod
    def _enforce_mode(result: AnalysisResult, is_test: bool) -> AnalysisResult:
        """Ajusta el tipo al modo pedido.

        Con esquema JSON el modelo ya no puede salirse, pero en el modo de
        respaldo (``format: "json"``) sí; el tipo lo decidió el código, así que
        aquí manda el código.
        """
        if is_test:
            if result.answer:
                result.kind = QuestionKind.TEST
            return result
        if result.kind is QuestionKind.TEST:
            result.kind = QuestionKind.OPEN if result.answer else QuestionKind.NONE
        return result

    # -- Internos -----------------------------------------------------------

    @staticmethod
    def _build_prompt(
        ocr_text: str, context: str | None, focus_question: str | None
    ) -> str:
        context_block = ""
        if context and context.strip():
            context_block = (
                "CONTEXTO (apuntes y/o búsqueda web; úsalo solo si es relevante "
                "y fiable):\n" + truncate_text(context, 2500) + "\n\n"
            )
        focus_block = ""
        if focus_question and focus_question.strip():
            focus_block = (
                "IMPORTANTE: la pantalla tiene varias preguntas. Responde "
                "ÚNICAMENTE a esta (la primera sin responder, de arriba a "
                f"abajo):\n«{focus_question.strip()}»\n\n"
            )
        return USER_TEMPLATE.format(
            focus=focus_block,
            context=context_block,
            ocr_text=truncate_text(ocr_text),
        )

    def _payload(self, prompt: str, fmt: Any, is_test: bool) -> dict[str, Any]:
        system = TEST_SYSTEM_PROMPT if is_test else OPEN_SYSTEM_PROMPT
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "format": fmt,
            "keep_alive": self.settings.keep_alive,
            "options": {
                "temperature": float(self.settings.temperature),
                "num_predict": int(self.settings.max_tokens),
            },
        }

    def _chat(self, prompt: str, is_test: bool = False) -> str:
        """Llama a ``/api/chat`` y devuelve el contenido textual de la respuesta."""
        use_schema = self.settings.use_json_schema and self._schema_supported
        schema = TEST_SCHEMA if is_test else OPEN_SCHEMA
        fmt: Any = schema if use_schema else "json"

        resp = self._post(self._payload(prompt, fmt, is_test))

        # Servidores antiguos rechazan un esquema en 'format': reintenta simple.
        if resp.status_code == 400 and use_schema:
            log.info("El servidor no acepta esquemas JSON; usando format='json'.")
            self._schema_supported = False
            resp = self._post(self._payload(prompt, "json", is_test))

        self._raise_for_status(resp)

        try:
            payload = resp.json()
        except ValueError as exc:
            raise OllamaError("Ollama devolvió una respuesta ilegible.") from exc

        message = payload.get("message") if isinstance(payload, dict) else None
        if isinstance(message, dict):
            return str(message.get("content", ""))
        # Compatibilidad con /api/generate por si se apunta a un proxy antiguo.
        return str(payload.get("response", "")) if isinstance(payload, dict) else ""

    def _post(self, payload: dict[str, Any]) -> requests.Response:
        url = f"{self.base_url}/api/chat"
        try:
            return self._session.post(
                url, json=payload, timeout=self.settings.request_timeout
            )
        except requests.exceptions.ConnectionError as exc:
            raise OllamaError(
                f"No se pudo conectar con Ollama en {self.base_url}. ¿Está abierto?"
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise OllamaError(
                "La IA tardó demasiado en responder (timeout). Prueba un modelo "
                "más ligero o sube el intervalo."
            ) from exc
        except requests.exceptions.RequestException as exc:
            raise OllamaError(f"Error de red al llamar a Ollama: {exc}") from exc

    def _raise_for_status(self, resp: requests.Response) -> None:
        if resp.status_code == 404:
            raise OllamaError(
                f"El modelo '{self.model}' no está descargado.\n"
                f"Ejecuta: ollama pull {self.model}"
            )
        if resp.status_code >= 400:
            raise OllamaError(
                f"Ollama devolvió HTTP {resp.status_code}: {resp.text[:200]}"
            )
