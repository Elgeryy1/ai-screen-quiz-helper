"""Tipos de dominio compartidos.

Sustituyen a los diccionarios "stringly typed" que circulaban antes entre el
worker y la GUI: ahora el contrato está explícito y los tests pueden
construirlo sin adivinar claves.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class QuestionKind(StrEnum):
    """Qué ha visto la IA en la pantalla."""

    TEST = "TEST"
    OPEN = "ABIERTA"
    NONE = "NADA"

    @classmethod
    def parse(cls, value: Any) -> QuestionKind:
        """Convierte cualquier entrada en un tipo válido (por defecto NADA)."""
        text = str(value or "").strip().upper()
        for member in cls:
            if text == member.value:
                return member
        # Sinónimos que algunos modelos devuelven.
        if text in {"MULTIPLE_CHOICE", "CHOICE", "MCQ"}:
            return cls.TEST
        if text in {"OPEN", "ESSAY", "ABIERTO"}:
            return cls.OPEN
        return cls.NONE


@dataclass
class AnalysisResult:
    """Respuesta normalizada de la IA para un ciclo de análisis."""

    kind: QuestionKind = QuestionKind.NONE
    answer: str = ""
    confidence: float = 0.0
    explanation: str = ""
    # Metadatos de la ejecución (útiles en la UI y en los logs).
    model: str = ""
    latency_ms: int = 0
    used_context: bool = False

    @property
    def is_actionable(self) -> bool:
        """¿Hay algo que mostrar al usuario?"""
        return self.kind is not QuestionKind.NONE and bool(self.answer)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tipo": self.kind.value,
            "respuesta": self.answer,
            "confianza": self.confidence,
            "explicacion": self.explanation,
            "model": self.model,
            "latency_ms": self.latency_ms,
            "used_context": self.used_context,
        }

    @classmethod
    def from_payload(cls, data: dict[str, Any] | None) -> AnalysisResult:
        """Normaliza el JSON devuelto por el modelo.

        Acepta tanto las claves en español del prompt (``tipo``, ``respuesta``,
        ``confianza``, ``explicacion``) como sus equivalentes en inglés, que
        algunos modelos usan por su cuenta.
        """
        if not isinstance(data, dict):
            return cls()

        def pick(*keys: str) -> Any:
            for key in keys:
                if key in data and data[key] is not None:
                    return data[key]
            return None

        try:
            confidence = float(pick("confianza", "confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0

        return cls(
            kind=QuestionKind.parse(pick("tipo", "type", "kind")),
            answer=str(pick("respuesta", "answer") or "").strip(),
            confidence=max(0.0, min(1.0, confidence)),
            explanation=str(pick("explicacion", "explanation", "reason") or "").strip(),
        )

    @classmethod
    def failure(cls, explanation: str) -> AnalysisResult:
        """Resultado neutro con el motivo del fallo (la app nunca se rompe)."""
        return cls(kind=QuestionKind.NONE, explanation=explanation)


@dataclass
class HistoryEntry:
    """Una pregunta ya respondida durante la sesión."""

    kind: QuestionKind
    question: str
    answer: str
    confidence: float = 0.0
    timestamp: float = field(default_factory=time.time)

    @property
    def clock(self) -> str:
        return time.strftime("%H:%M:%S", time.localtime(self.timestamp))


@dataclass
class OcrWord:
    """Una palabra reconocida por Tesseract, con su caja en la imagen."""

    text: str
    conf: float
    left: int
    top: int
    width: int
    height: int
    line_num: int = 0
    par_num: int = 0
    block_num: int = 0

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height


@dataclass
class OcrResult:
    """Resultado del OCR: texto limpio + palabras con coordenadas."""

    text: str = ""
    words: list[OcrWord] = field(default_factory=list)
    duration_ms: int = 0

    @property
    def word_count(self) -> int:
        return len(self.words)
