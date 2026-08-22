"""Cliente para la IA local (Ollama).

Usa ``/api/chat`` con **structured outputs**: se le pasa a Ollama el esquema
JSON exacto que debe cumplir la respuesta, de modo que el modelo no puede
devolver markdown ni prosa alrededor. Si el servidor es antiguo y no soporta
esquemas, se reintenta con ``format: "json"`` y, en último término, se parsea
el texto a mano.

Gestiona los errores típicos con mensajes accionables: Ollama apagado, modelo
no descargado, timeout y JSON inválido.
"""

from __future__ import annotations

import time
from typing import Any

import requests

from .config import OllamaSettings
from .models import AnalysisResult
from .utils import extract_json, get_logger, truncate_text

log = get_logger("ollama")

# Esquema que debe cumplir la respuesta del modelo.
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "tipo": {"type": "string", "enum": ["TEST", "ABIERTA", "NADA"]},
        "respuesta": {"type": "string"},
        "confianza": {"type": "number", "minimum": 0, "maximum": 1},
        "explicacion": {"type": "string"},
    },
    "required": ["tipo", "respuesta", "confianza"],
}

SYSTEM_PROMPT = """Eres un asistente que analiza texto extraído por OCR de una \
pantalla y responde SIEMPRE con un único objeto JSON que cumpla el esquema dado.

Clasificación:
- "TEST": hay una pregunta con opciones (A/B/C/D, 1/2/3...). En "respuesta" pon \
SOLO la letra de la opción correcta.
- "ABIERTA": hay una pregunta para desarrollar. En "respuesta" pon la RESPUESTA \
REAL, concreta y breve (lo que se escribiría), nunca una descripción de la pantalla.
- "NADA": no hay ninguna pregunta clara, o todas las preguntas ya están respondidas.

Reglas:
- Nunca metacomentes ("el texto contiene...", "se ve una pregunta sobre..."). \
Responde el contenido, no lo que ves.
- Si se te da CONTEXTO (apuntes o búsqueda web), básate en él para dar datos exactos.
- Si no sabes la respuesta, da tu mejor intento breve y BAJA la confianza.
- No inventes datos si el texto es ilegible: usa "NADA" con confianza baja.
- "confianza" es un número entre 0 y 1 y debe reflejar tu certeza real.
- "explicacion" es una frase muy breve (máx. 15 palabras)."""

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
    ) -> AnalysisResult:
        """Envía el texto OCR al modelo y devuelve el resultado normalizado.

        ``context`` inyecta apuntes o resultados de búsqueda web.
        ``focus_question``, si se indica, obliga a responder solo esa pregunta
        (la primera sin responder, elegida en código para respetar el orden).

        Lanza :class:`OllamaError` con un mensaje accionable ante fallos de red
        o del servidor.
        """
        prompt = self._build_prompt(ocr_text, context, focus_question)
        started = time.perf_counter()
        raw = self._chat(prompt)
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

    def _payload(self, prompt: str, fmt: Any) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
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

    def _chat(self, prompt: str) -> str:
        """Llama a ``/api/chat`` y devuelve el contenido textual de la respuesta."""
        use_schema = self.settings.use_json_schema and self._schema_supported
        fmt: Any = RESPONSE_SCHEMA if use_schema else "json"

        resp = self._post(self._payload(prompt, fmt))

        # Servidores antiguos rechazan un esquema en 'format': reintenta simple.
        if resp.status_code == 400 and use_schema:
            log.info("El servidor no acepta esquemas JSON; usando format='json'.")
            self._schema_supported = False
            resp = self._post(self._payload(prompt, "json"))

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
