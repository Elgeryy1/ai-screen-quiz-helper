"""Cliente para la IA local mediante Ollama (HTTP /api/generate).

Construye el prompt, envía la petición y devuelve un resultado normalizado.
Gestiona los errores típicos: Ollama apagado, modelo no descargado, timeout y
JSON inválido devuelto por la IA.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import requests

from .utils import extract_json, get_logger, normalize_result, truncate_text

log = get_logger("ollama_client")

DEFAULT_BASE_URL = "http://localhost:11434"
DEFAULT_MODEL = "gemma4:latest"

# Prompt interno. El placeholder {texto_ocr} se rellena en tiempo de ejecución.
PROMPT_TEMPLATE = """Analiza el siguiente texto extraído de pantalla.

Debes responder SOLO en JSON válido, sin markdown ni explicación fuera del JSON.

Formato obligatorio:
{{
  "tipo": "TEST" | "ABIERTA" | "NADA",
  "respuesta": "A/B/C/D o texto breve",
  "confianza": 0.0,
  "explicacion": "breve"
}}

Reglas:
- Si no hay una pregunta clara, usa "NADA".
- Si hay opciones A/B/C/D o varias respuestas posibles, usa "TEST".
- Si es una pregunta de desarrollar, usa "ABIERTA".
- En TEST, "respuesta" debe ser solo la letra correcta.
- En ABIERTA, "respuesta" debe ser la RESPUESTA REAL a la pregunta (lo que se escribiría en el examen): concreta, específica y breve.
- PROHIBIDO describir la pantalla o meta-comentar. NUNCA escribas en "respuesta" cosas como "El texto contiene...", "Respuesta desarrollada sobre...", "Una serie de preguntas...". Responde el contenido, no lo que ves.
- Si hay VARIAS preguntas para desarrollar, recórrelas en orden de ARRIBA A ABAJO y responde SOLO la PRIMERA que todavía NO tenga una respuesta escrita debajo. En "explicacion" indica cuál es (p. ej. "Pregunta 1"). Si TODAS ya tienen respuesta escrita, usa tipo "NADA".
- Si se incluye CONTEXTO (teoría de la asignatura y/o búsqueda web), básate en él para responder con datos reales y exactos.
- Si aun así no sabes la respuesta concreta, da tu mejor respuesta breve y baja la confianza; no rellenes con descripciones.
- No inventes datos si el texto es ilegible.

{enfoque}{contexto}Texto OCR:
{texto_ocr}

RESPUESTA JSON:"""


@dataclass
class OllamaConfig:
    """Configuración del cliente Ollama."""

    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    temperature: float = 0.1
    # Modelos grandes (p. ej. gemma4:12b) en GPU pequeña pueden tardar bastante
    # al procesar el contexto de teoría; damos margen amplio para no cortarlos.
    request_timeout: float = 180.0


class OllamaError(RuntimeError):
    """Error legible de cara al usuario relacionado con Ollama."""


class OllamaClient:
    """Cliente HTTP minimalista para Ollama."""

    def __init__(self, config: Optional[OllamaConfig] = None) -> None:
        self.config = config or OllamaConfig()

    # -- Configuración ------------------------------------------------------

    def set_model(self, model: str) -> None:
        if model and model.strip():
            self.config.model = model.strip()

    def set_base_url(self, base_url: str) -> None:
        if base_url and base_url.strip():
            self.config.base_url = base_url.strip().rstrip("/")

    # -- Diagnóstico --------------------------------------------------------

    def test_connection(self) -> Tuple[bool, str]:
        """Comprueba que Ollama responde y si el modelo está disponible.

        Devuelve (ok, mensaje). No lanza excepciones.
        """
        url = f"{self.config.base_url}/api/tags"
        try:
            resp = requests.get(url, timeout=5)
            resp.raise_for_status()
        except requests.exceptions.ConnectionError:
            return (
                False,
                "No se pudo conectar con Ollama. ¿Está abierto? "
                f"({self.config.base_url})",
            )
        except requests.exceptions.Timeout:
            return False, "Ollama no respondió a tiempo (timeout)."
        except Exception as exc:  # noqa: BLE001
            return False, f"Error consultando Ollama: {exc}"

        models = self._extract_model_names(resp.json())
        if not models:
            return True, "Ollama responde, pero no hay modelos descargados."

        if self._model_available(models):
            return True, f"Ollama OK. Modelo '{self.config.model}' disponible."

        return (
            True,
            f"Ollama responde, pero el modelo '{self.config.model}' no está "
            f"descargado. Modelos disponibles: {', '.join(models)}.",
        )

    @staticmethod
    def _extract_model_names(payload: Dict[str, Any]) -> List[str]:
        models = payload.get("models", []) if isinstance(payload, dict) else []
        names: List[str] = []
        for item in models:
            name = item.get("name") or item.get("model")
            if name:
                names.append(str(name))
        return names

    def _model_available(self, models: List[str]) -> bool:
        """Comprueba si el modelo configurado está entre los disponibles.

        Permite que el usuario escriba "gemma4" y haga match con
        "gemma4:latest".
        """
        target = self.config.model
        for name in models:
            if name == target or name.startswith(target + ":") or target in name:
                return True
        return False

    # -- Generación ---------------------------------------------------------

    def analyze(
        self,
        ocr_text: str,
        context: Optional[str] = None,
        focus_question: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Envía el texto OCR a la IA y devuelve el resultado normalizado.

        ``context`` es texto opcional (teoría/búsqueda web) que se inyecta en el
        prompt para que la IA responda con datos reales. ``focus_question``, si
        se indica, fuerza a la IA a responder SOLO esa pregunta (la primera sin
        responder, calculada en código, para respetar el orden arriba->abajo).

        El resultado siempre tiene las claves: tipo, respuesta, confianza,
        explicacion. Ante cualquier error se devuelve un resultado "NADA" con
        la explicación del problema (la app no se rompe).
        """
        contexto_block = ""
        if context and context.strip():
            contexto_block = (
                "CONTEXTO (teoría de la asignatura y/o búsqueda web; úsalo solo "
                "si es relevante y fiable):\n" + truncate_text(context, 2500) + "\n\n"
            )
        enfoque_block = ""
        if focus_question and focus_question.strip():
            enfoque_block = (
                "IMPORTANTE: El texto tiene VARIAS preguntas. Responde ÚNICAMENTE "
                "a ESTA pregunta (es la primera sin responder, de arriba a abajo) "
                "y pon su respuesta concreta en 'respuesta':\n"
                f"«{focus_question.strip()}»\n\n"
            )
        prompt = PROMPT_TEMPLATE.format(
            texto_ocr=truncate_text(ocr_text),
            contexto=contexto_block,
            enfoque=enfoque_block,
        )
        payload = {
            "model": self.config.model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": self.config.temperature},
        }
        url = f"{self.config.base_url}/api/generate"

        try:
            resp = requests.post(url, json=payload, timeout=self.config.request_timeout)
        except requests.exceptions.ConnectionError as exc:
            raise OllamaError(
                "No se pudo conectar con Ollama. ¿Está abierto?"
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise OllamaError(
                "La IA tardó demasiado en responder (timeout). "
                "Prueba un modelo más ligero o aumenta el intervalo."
            ) from exc
        except Exception as exc:  # noqa: BLE001
            raise OllamaError(f"Error de red al llamar a Ollama: {exc}") from exc

        if resp.status_code == 404:
            raise OllamaError(
                f"El modelo '{self.config.model}' no está descargado. "
                f"Ejecuta: ollama pull {self.config.model}"
            )
        if resp.status_code >= 400:
            raise OllamaError(
                f"Ollama devolvió un error HTTP {resp.status_code}: "
                f"{resp.text[:200]}"
            )

        return self._parse_response(resp.json())

    @staticmethod
    def _parse_response(payload: Dict[str, Any]) -> Dict[str, Any]:
        """Parsea la respuesta de Ollama y extrae el JSON de la IA."""
        raw = ""
        if isinstance(payload, dict):
            raw = str(payload.get("response", ""))

        data = extract_json(raw)
        if data is None:
            log.warning("La IA no devolvió JSON válido. Respuesta cruda: %r", raw[:300])
            result = normalize_result(None)
            result["explicacion"] = "La IA no devolvió un JSON válido."
            return result

        return normalize_result(data)
