"""Tests de las utilidades puras (sin GUI, sin red, sin OCR)."""

from __future__ import annotations

import pytest

from app.models import OcrWord
from app.utils import (
    clean_text,
    extract_answer_letter,
    extract_json,
    find_first_unanswered_question,
    find_option_line_box,
    group_lines,
    has_enough_text,
    human_duration,
    looks_like_question,
    looks_like_test,
    question_preview,
    text_hash,
    truncate_text,
)

# --------------------------------------------------------------------- texto


def test_clean_text_colapsa_espacios_y_lineas_vacias():
    assert clean_text("  hola   mundo \n\n\n  adios  ") == "hola mundo\nadios"


def test_clean_text_con_entrada_vacia():
    assert clean_text("") == ""


@pytest.mark.parametrize(
    "text, expected",
    [
        ("", False),
        ("ok", False),
        ("a b c", False),  # pocas letras
        ("¿Cuál es la capital de Francia?", True),
    ],
)
def test_has_enough_text(text, expected):
    assert has_enough_text(text) is expected


def test_truncate_text_marca_el_recorte():
    out = truncate_text("x" * 100, max_chars=10)
    assert out.startswith("x" * 10)
    assert "truncado" in out


def test_text_hash_es_estable_e_ignora_espacios_externos():
    assert text_hash(" hola ") == text_hash("hola")
    assert text_hash("hola") != text_hash("adios")


def test_human_duration():
    assert human_duration(250) == "250 ms"
    assert human_duration(1500) == "1.5 s"


# ---------------------------------------------------------------------- JSON


def test_extract_json_directo():
    assert extract_json('{"tipo": "TEST"}') == {"tipo": "TEST"}


def test_extract_json_en_valla_markdown():
    raw = 'Claro:\n```json\n{"tipo": "ABIERTA", "respuesta": "París"}\n```\n'
    assert extract_json(raw)["respuesta"] == "París"


def test_extract_json_rodeado_de_texto():
    raw = 'La respuesta es {"tipo": "TEST", "respuesta": "B"} y ya está.'
    assert extract_json(raw)["respuesta"] == "B"


def test_extract_json_ignora_llaves_dentro_de_cadenas():
    raw = '{"respuesta": "usa { y } en C"} sobra'
    assert extract_json(raw) == {"respuesta": "usa { y } en C"}


@pytest.mark.parametrize("raw", ["", "no hay json aquí", "{roto", "[1, 2, 3]"])
def test_extract_json_devuelve_none_si_no_hay_objeto(raw):
    assert extract_json(raw) is None


# ------------------------------------------------------------------ opciones


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("A", "A"),
        ("b)", "B"),
        ("Opción C", "C"),
        ("La respuesta correcta es la D", "D"),
        ("", None),
    ],
)
def test_extract_answer_letter(answer, expected):
    assert extract_answer_letter(answer) == expected


def _word(text, left, top, line):
    return OcrWord(
        text=text, conf=95, left=left, top=top, width=20, height=12, line_num=line
    )


def test_group_lines_agrupa_y_ordena():
    words = [_word("mundo", 40, 10, 1), _word("Hola", 10, 10, 1), _word("Adiós", 10, 40, 2)]
    lines = group_lines(words)
    assert [ln["text"] for ln in lines] == ["Hola mundo", "Adiós"]
    assert lines[0]["left"] == 10


def test_find_option_line_box_localiza_la_linea_de_la_opcion():
    words = [
        _word("A)", 10, 10, 1),
        _word("Madrid", 40, 10, 1),
        _word("B)", 10, 30, 2),
        _word("París", 40, 30, 2),
    ]
    box = find_option_line_box(words, "B")
    assert box == {"left": 10, "top": 30, "width": 50, "height": 12}


def test_find_option_line_box_devuelve_none_si_no_esta():
    words = [_word("A)", 10, 10, 1), _word("Madrid", 40, 10, 1)]
    assert find_option_line_box(words, "C") is None


def test_find_option_line_box_ignora_letras_sueltas_en_medio():
    """Una "B" en mitad de una frase no debe confundirse con la opción B."""
    words = [
        _word("A)", 10, 10, 1),
        _word("la", 40, 10, 1),
        _word("B", 70, 10, 1),
        _word("es", 100, 10, 1),
    ]
    assert find_option_line_box(words, "B") is None


# ---------------------------------------------------------------- heurísticas


def test_looks_like_test_detecta_opciones():
    text = "¿Capital de Francia?\nA) Madrid\nB) París\nC) Roma"
    assert looks_like_test(text) is True


def test_looks_like_test_falso_en_pregunta_abierta():
    assert looks_like_test("Explica el teorema de Bayes con tus palabras.") is False


def test_question_preview_prefiere_la_linea_con_interrogante():
    text = "Examen de historia\n¿En qué año cayó el muro de Berlín?\nEscribe aquí"
    assert question_preview(text) == "¿En qué año cayó el muro de Berlín?"


def test_find_first_unanswered_question():
    text = (
        "¿Qué es una API?\n"
        "Resposta: Una interfaz de programación.\n"
        "¿Qué es HTTP?\n"
        "Resposta: (Escriu aquí la teva resposta)\n"
    )
    assert find_first_unanswered_question(text) == "¿Qué es HTTP?"


def test_find_first_unanswered_question_todas_respondidas():
    text = (
        "¿Qué es una API?\nResposta: Una interfaz.\n"
        "¿Qué es HTTP?\nResposta: Un protocolo de transferencia.\n"
    )
    assert find_first_unanswered_question(text) is None


def test_find_first_unanswered_question_una_sola_pregunta():
    assert find_first_unanswered_question("¿Qué es una API?") is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("¿Qué es HTTP?", True),
        ("Cuando ocurrio la revolucion?", True),
        ("Explica el teorema de Bayes con tus palabras.", True),
        ("Defineix el concepte de normalitzacio.", True),
        ("Bandeja de entrada. De: Ana. Recibidos 12 mensajes.", False),
        ("Escritorio de Windows. Barra de tareas. Menú de inicio.", False),
        ("", False),
    ],
)
def test_looks_like_question(text, expected):
    assert looks_like_question(text) is expected
