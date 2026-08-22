"""Tests de la normalización de la respuesta del modelo."""

from __future__ import annotations

import pytest

from app.models import AnalysisResult, QuestionKind


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("TEST", QuestionKind.TEST),
        ("test", QuestionKind.TEST),
        (" abierta ", QuestionKind.OPEN),
        ("open", QuestionKind.OPEN),
        ("NADA", QuestionKind.NONE),
        ("cualquier cosa", QuestionKind.NONE),
        (None, QuestionKind.NONE),
    ],
)
def test_question_kind_parse(raw, expected):
    assert QuestionKind.parse(raw) is expected


def test_from_payload_claves_en_espanol():
    result = AnalysisResult.from_payload(
        {"tipo": "TEST", "respuesta": " B ", "confianza": 0.87, "explicacion": "clara"}
    )
    assert result.kind is QuestionKind.TEST
    assert result.answer == "B"
    assert result.confidence == 0.87
    assert result.explanation == "clara"


def test_from_payload_claves_en_ingles():
    result = AnalysisResult.from_payload(
        {"type": "open", "answer": "París", "confidence": 0.5}
    )
    assert result.kind is QuestionKind.OPEN
    assert result.answer == "París"


def test_from_payload_recorta_la_confianza():
    assert AnalysisResult.from_payload({"confianza": 5}).confidence == 1.0
    assert AnalysisResult.from_payload({"confianza": -2}).confidence == 0.0
    assert AnalysisResult.from_payload({"confianza": "alta"}).confidence == 0.0


def test_from_payload_con_basura():
    result = AnalysisResult.from_payload(None)
    assert result.kind is QuestionKind.NONE
    assert result.answer == ""


def test_is_actionable():
    assert AnalysisResult(QuestionKind.TEST, "B").is_actionable is True
    assert AnalysisResult(QuestionKind.TEST, "").is_actionable is False
    assert AnalysisResult(QuestionKind.NONE, "B").is_actionable is False


def test_failure_conserva_el_motivo():
    result = AnalysisResult.failure("sin JSON")
    assert result.kind is QuestionKind.NONE
    assert result.explanation == "sin JSON"


def test_to_dict_usa_las_claves_del_prompt():
    payload = AnalysisResult(QuestionKind.TEST, "C", 0.9).to_dict()
    assert payload["tipo"] == "TEST"
    assert payload["respuesta"] == "C"
    assert payload["confianza"] == 0.9
