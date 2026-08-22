"""Tests del cliente de Ollama con un servidor simulado (sin red real)."""

from __future__ import annotations

import json

import pytest
import requests

from app.config import OllamaSettings
from app.models import QuestionKind
from app.ollama_client import OllamaClient, OllamaError


class FakeResponse:
    def __init__(self, status_code: int = 200, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text or json.dumps(self._payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(response=self)


@pytest.fixture
def client():
    return OllamaClient(OllamaSettings(model="test-model:1b"))


def _chat_payload(content: str):
    return {"message": {"role": "assistant", "content": content}}


def test_analyze_devuelve_resultado_normalizado(client, monkeypatch):
    body = json.dumps({"tipo": "TEST", "respuesta": "C", "confianza": 0.8})
    monkeypatch.setattr(
        client, "_post", lambda payload: FakeResponse(200, _chat_payload(body))
    )
    result = client.analyze("¿Capital?\nA) Madrid\nB) París\nC) Roma")
    assert result.kind is QuestionKind.TEST
    assert result.answer == "C"
    assert result.model == "test-model:1b"
    assert result.latency_ms >= 0


def test_analyze_tolera_json_envuelto_en_markdown(client, monkeypatch):
    body = '```json\n{"tipo": "ABIERTA", "respuesta": "42", "confianza": 0.6}\n```'
    monkeypatch.setattr(
        client, "_post", lambda payload: FakeResponse(200, _chat_payload(body))
    )
    assert client.analyze("pregunta abierta").answer == "42"


def test_analyze_sin_json_no_rompe(client, monkeypatch):
    monkeypatch.setattr(
        client, "_post", lambda payload: FakeResponse(200, _chat_payload("lo siento"))
    )
    result = client.analyze("texto")
    assert result.kind is QuestionKind.NONE
    assert "JSON" in result.explanation


def test_modelo_no_descargado_da_error_accionable(client, monkeypatch):
    monkeypatch.setattr(client, "_post", lambda payload: FakeResponse(404))
    with pytest.raises(OllamaError) as exc:
        client.analyze("texto")
    assert "ollama pull test-model:1b" in str(exc.value)


def test_reintenta_sin_esquema_si_el_servidor_lo_rechaza(client, monkeypatch):
    formatos = []

    def fake_post(payload):
        formatos.append(payload["format"])
        if len(formatos) == 1:
            return FakeResponse(400, text="unsupported format")
        body = json.dumps({"tipo": "NADA", "respuesta": "", "confianza": 0.0})
        return FakeResponse(200, _chat_payload(body))

    monkeypatch.setattr(client, "_post", fake_post)
    client.analyze("texto")

    assert isinstance(formatos[0], dict)  # primero, con esquema
    assert formatos[1] == "json"          # después, degradado
    assert client._schema_supported is False


def test_test_connection_sin_servidor(client, monkeypatch):
    def boom(*args, **kwargs):
        raise requests.exceptions.ConnectionError()

    monkeypatch.setattr(client._session, "get", boom)
    ok, message = client.test_connection()
    assert ok is False
    assert "ollama serve" in message


def test_test_connection_modelo_ausente(client, monkeypatch):
    payload = {"models": [{"name": "otro:7b"}]}
    monkeypatch.setattr(
        client._session, "get", lambda *a, **k: FakeResponse(200, payload)
    )
    ok, message = client.test_connection()
    assert ok is False
    assert "otro:7b" in message


def test_test_connection_ok(client, monkeypatch):
    payload = {"models": [{"name": "test-model:1b"}]}
    monkeypatch.setattr(
        client._session, "get", lambda *a, **k: FakeResponse(200, payload)
    )
    ok, message = client.test_connection()
    assert ok is True
    assert "disponible" in message


def test_prompt_incluye_contexto_y_foco(client):
    prompt = client._build_prompt(
        "texto ocr", context="APUNTES: bla", focus_question="¿Qué es HTTP?"
    )
    assert "APUNTES: bla" in prompt
    assert "¿Qué es HTTP?" in prompt
    assert "texto ocr" in prompt
