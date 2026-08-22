"""Tests del índice BM25 de apuntes locales."""

from __future__ import annotations

from app.config import TheorySettings
from app.theory import TheoryIndex


def _index(tmp_path, **kwargs) -> TheoryIndex:
    settings = TheorySettings(folders=[str(tmp_path)], **kwargs)
    return TheoryIndex(settings, use_cache=False)


def test_indice_vacio_si_no_hay_documentos(tmp_path):
    index = _index(tmp_path)
    assert index.available is False
    assert index.retrieve("lo que sea") == []


def test_indexa_y_recupera_el_pasaje_relevante(tmp_path):
    (tmp_path / "redes.md").write_text(
        "El protocolo HTTP funciona sobre TCP y usa el puerto 80 por defecto. "
        "Es un protocolo sin estado basado en peticiones y respuestas entre "
        "cliente y servidor, ampliamente utilizado en la web moderna.",
        encoding="utf-8",
    )
    (tmp_path / "bases.md").write_text(
        "Una base de datos relacional organiza la información en tablas con "
        "filas y columnas, y utiliza SQL como lenguaje de consulta estándar "
        "para insertar, actualizar y recuperar registros.",
        encoding="utf-8",
    )

    index = _index(tmp_path)
    assert index.available is True
    assert index.sources == ["bases.md", "redes.md"]

    passages = index.retrieve("¿Qué puerto usa HTTP?", k=1)
    assert len(passages) == 1
    assert passages[0].source == "redes.md"
    assert "HTTP" in passages[0].text
    assert passages[0].score > 0


def test_consulta_sin_coincidencias_devuelve_vacio(tmp_path):
    (tmp_path / "n.txt").write_text(
        "Contenido sobre fotosíntesis y cloroplastos en las plantas verdes.",
        encoding="utf-8",
    )
    assert _index(tmp_path).retrieve("zzzzz qqqqq") == []


def test_readme_se_ignora(tmp_path):
    (tmp_path / "README.md").write_text("Documentación del repositorio.", encoding="utf-8")
    assert _index(tmp_path).available is False


def test_as_context_incluye_el_origen(tmp_path):
    (tmp_path / "apuntes.txt").write_text(
        "La capital de Francia es París, situada a orillas del río Sena y "
        "conocida por la torre Eiffel y el museo del Louvre.",
        encoding="utf-8",
    )
    passage = _index(tmp_path).retrieve("capital de Francia", k=1)[0]
    assert passage.as_context().startswith("[apuntes.txt]")


def test_la_cache_evita_reindexar(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text(
        "Texto suficientemente largo sobre algoritmos de ordenación como "
        "quicksort y mergesort para generar al menos un pasaje indexable.",
        encoding="utf-8",
    )
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr("app.theory.user_data_dir", lambda: cache_dir)

    first = TheoryIndex(TheorySettings(folders=[str(tmp_path)]))
    assert first.available
    assert (cache_dir / "theory_index.json").exists()

    # La segunda carga debe leer la caché y dar el mismo resultado.
    second = TheoryIndex(TheorySettings(folders=[str(tmp_path)]))
    assert second.num_chunks == first.num_chunks
    assert second.sources == first.sources
