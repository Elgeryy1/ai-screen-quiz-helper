"""Tests del bucle de análisis con dobles de prueba (sin OCR, IA ni pantalla)."""

from __future__ import annotations

import pytest
from PIL import Image

from app.config import AppConfig
from app.models import AnalysisResult, OcrResult, OcrWord, QuestionKind
from app.screen_capture import CaptureResult
from app.worker import AnalysisWorker

pytest.importorskip("PyQt6.QtCore")


TEST_SCREEN = "¿Capital de Francia?\nA) Madrid\nB) París\nC) Roma"
OPEN_SCREEN = "Explica brevemente qué es el protocolo HTTP y para qué sirve."


class FakeCapture:
    """Devuelve siempre la misma captura (con firma estable)."""

    def __init__(self, color=(20, 20, 20)):
        self.color = color
        self.calls = 0

    def capture(self):
        self.calls += 1
        image = Image.new("RGB", (400, 200), self.color)
        return CaptureResult(image=image, left=0, top=0, width=400, height=200)


class FakeOcr:
    """OCR simulado: texto fijo y palabras con las opciones del test."""

    def __init__(self, text=TEST_SCREEN, with_words=True):
        self.text = text
        self.with_words = with_words
        self.calls = 0

    def run(self, image):
        self.calls += 1
        words = []
        if self.with_words:
            for i, (marker, option) in enumerate(
                [("A)", "Madrid"), ("B)", "París"), ("C)", "Roma")]
            ):
                top = 40 + i * 20
                words.append(OcrWord(marker, 95, 10, top, 18, 14, line_num=i + 1))
                words.append(OcrWord(option, 95, 34, top, 60, 14, line_num=i + 1))
        return OcrResult(text=self.text, words=words, duration_ms=5)


class FakeOllama:
    """IA simulada que devuelve un resultado prefijado."""

    def __init__(self, result: AnalysisResult):
        self.result = result
        self.calls = 0
        self.last_context = None
        self.last_focus = None

    def analyze(self, ocr_text, context=None, focus_question=None, is_test=False):
        self.calls += 1
        self.last_context = context
        self.last_focus = focus_question
        return self.result


def build_worker(ocr=None, result=None, **analysis) -> AnalysisWorker:
    config = AppConfig()
    config.analysis.use_web_search = False
    config.analysis.use_theory = False
    config.analysis.skip_unchanged_frames = False
    for key, value in analysis.items():
        setattr(config.analysis, key, value)

    return AnalysisWorker(
        config=config,
        ollama_client=FakeOllama(
            result or AnalysisResult(QuestionKind.TEST, "B", 0.9)
        ),
        ocr_engine=ocr or FakeOcr(),
        screen_capture=FakeCapture(),
        theory_index=None,
    )


def collect(signal) -> list:
    """Acumula en una lista todo lo que emita la señal."""
    received: list = []

    def record(*args):
        received.append(args[0] if len(args) == 1 else args)

    signal.connect(record)
    return received


# ------------------------------------------------------------------- ciclos


def test_test_muestra_la_letra_y_resalta_la_opcion():
    worker = build_worker()
    answers = collect(worker.show_answer)
    history = collect(worker.question_answered)

    worker._run_cycle()

    assert worker._ollama.calls == 1
    letter, highlight = answers[0]
    assert letter == "B"
    assert highlight is not None
    assert highlight.letter == "B"
    assert highlight.top == 60  # segunda línea de opciones
    assert history[0].kind is QuestionKind.TEST


def test_pregunta_abierta_notifica_y_no_resalta():
    worker = build_worker(
        ocr=FakeOcr(OPEN_SCREEN, with_words=False),
        result=AnalysisResult(QuestionKind.OPEN, "Un protocolo de transferencia", 0.8),
    )
    opened = collect(worker.open_question)

    worker._run_cycle()

    assert opened == ["Un protocolo de transferencia"]


def test_confianza_baja_no_muestra_nada():
    worker = build_worker(result=AnalysisResult(QuestionKind.TEST, "B", 0.1))
    answers = collect(worker.show_answer)
    hidden = collect(worker.hide_answer)

    worker._run_cycle()

    assert answers == []
    assert hidden  # se pidió ocultar el overlay


def test_texto_insuficiente_no_llama_a_la_ia():
    worker = build_worker(ocr=FakeOcr("ok", with_words=False))
    worker._run_cycle()
    assert worker._ollama.calls == 0


def test_pregunta_repetida_no_vuelve_a_llamar_a_la_ia():
    worker = build_worker()
    worker._run_cycle()
    worker._run_cycle()
    assert worker._ollama.calls == 1
    assert worker._ocr.calls == 2  # el OCR sí se repite; la IA no


def test_frames_identicos_se_saltan_el_ocr():
    worker = build_worker(skip_unchanged_frames=True)
    worker._run_cycle()
    worker._run_cycle()
    assert worker._ocr.calls == 1
    assert worker.stats.skipped_frames == 1


def test_cadencia_segun_el_tipo():
    worker = build_worker(test_interval_seconds=2.0, open_interval_seconds=15.0)
    assert worker._next_wait(QuestionKind.TEST) == 2.0
    assert worker._next_wait(QuestionKind.OPEN) == 15.0
    assert worker._next_wait(QuestionKind.NONE) == worker._config.analysis.interval_seconds


def test_las_estadisticas_se_actualizan():
    worker = build_worker()
    worker._run_cycle()
    assert worker.stats.ocr_runs == 1
    assert worker.stats.ai_calls == 1
    assert worker.stats.answered == 1


def test_la_busqueda_web_no_se_usa_en_tests():
    """En un test con opciones no debe salir a internet (debe ser instantáneo)."""
    worker = build_worker()
    worker._config.analysis.use_web_search = True

    class ExplodingSearcher:
        def search(self, query):
            raise AssertionError("no debería buscarse en la web en un TEST")

    worker._web = ExplodingSearcher()
    worker._run_cycle()
    assert worker._ollama.last_context is None


def test_el_tipo_lo_decide_el_codigo_no_el_modelo():
    """Con opciones en pantalla se pide modo test; sin ellas, modo abierto."""
    worker = build_worker()

    modos = []
    original = worker._ollama.analyze

    def espia(ocr_text, context=None, focus_question=None, is_test=False):
        modos.append(is_test)
        return original(ocr_text, context, focus_question)

    worker._ollama.analyze = espia
    worker._run_cycle()
    assert modos == [True]

    otro = build_worker(
        ocr=FakeOcr(OPEN_SCREEN, with_words=False),
        result=AnalysisResult(QuestionKind.OPEN, "Un protocolo", 0.8),
    )
    modos2 = []
    original2 = otro._ollama.analyze

    def espia2(ocr_text, context=None, focus_question=None, is_test=False):
        modos2.append(is_test)
        return original2(ocr_text, context, focus_question)

    otro._ollama.analyze = espia2
    otro._run_cycle()
    assert modos2 == [False]


def test_una_pantalla_sin_pregunta_no_llega_a_la_ia():
    """Una bandeja de correo no es una pregunta: nos ahorramos la consulta."""
    pantalla = "Bandeja de entrada. De: Ana. Asunto: reunion. Recibidos 12 mensajes."
    worker = build_worker(ocr=FakeOcr(pantalla, with_words=False))
    resultados = collect(worker.result_ready)

    worker._run_cycle()

    assert worker._ollama.calls == 0
    assert resultados[0].kind is QuestionKind.NONE
