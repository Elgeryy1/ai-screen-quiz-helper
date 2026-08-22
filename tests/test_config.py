"""Tests de la configuración persistente."""

from __future__ import annotations

import json

from app.config import AppConfig


def test_valores_por_defecto_razonables():
    cfg = AppConfig()
    assert cfg.ollama.base_url == "http://localhost:11434"
    assert cfg.analysis.interval_seconds > 0
    assert 0.0 <= cfg.analysis.min_confidence <= 1.0


def test_ciclo_guardar_cargar(tmp_path):
    path = tmp_path / "config.json"
    cfg = AppConfig()
    cfg.ollama.model = "llama3.2:3b"
    cfg.analysis.interval_seconds = 7.5
    cfg.ui.theme = "light"
    cfg.save(path)

    loaded = AppConfig.load(path)
    assert loaded.ollama.model == "llama3.2:3b"
    assert loaded.analysis.interval_seconds == 7.5
    assert loaded.ui.theme == "light"


def test_load_de_fichero_inexistente_usa_defaults(tmp_path):
    cfg = AppConfig.load(tmp_path / "no-existe.json")
    assert cfg.ollama.model == AppConfig().ollama.model


def test_load_de_json_corrupto_no_lanza(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{esto no es json", encoding="utf-8")
    assert AppConfig.load(path).ui.theme == "dark"


def test_claves_desconocidas_y_tipos_malos_se_ignoran(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "ollama": {"model": "x:1b", "temperature": "no-numero"},
                "seccion_inventada": {"a": 1},
            }
        ),
        encoding="utf-8",
    )
    cfg = AppConfig.load(path)
    assert cfg.ollama.model == "x:1b"
    assert cfg.ollama.temperature == AppConfig().ollama.temperature


def test_region_tuple():
    cfg = AppConfig()
    assert cfg.capture.region_tuple() is None
    cfg.capture.region = [10, 20, 300, 200]
    assert cfg.capture.region_tuple() == (10, 20, 300, 200)
    cfg.capture.region = [10, 20, 0, 200]
    assert cfg.capture.region_tuple() is None


def test_carpetas_de_apuntes_por_defecto():
    cfg = AppConfig()
    folders = cfg.theory.resolved_folders()
    assert len(folders) == 1
    assert folders[0].endswith("theory")
