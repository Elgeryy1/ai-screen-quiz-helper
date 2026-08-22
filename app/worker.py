"""Worker en segundo plano: captura -> OCR -> contexto -> IA -> acciones.

Se ejecuta en un ``QThread`` propio para no congelar la interfaz; toda la
comunicación con la GUI pasa por señales de Qt (seguras entre hilos).

Optimizaciones del bucle:

* **Salto de fotogramas idénticos**: si la pantalla no ha cambiado respecto al
  ciclo anterior no se ejecuta ni el OCR (que es lo caro).
* **Deduplicación por pregunta**: una pregunta ya respondida no se vuelve a
  enviar a la IA; se reutiliza el resultado guardado.
* **Cadencia adaptativa**: tras un TEST se vuelve a mirar casi al instante;
  tras una pregunta abierta se espera más (da tiempo a escribir).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

from PyQt6.QtCore import QObject, pyqtSignal

from .config import AppConfig
from .models import AnalysisResult, HistoryEntry, OcrWord, QuestionKind
from .ocr_engine import OcrEngine, TesseractNotFoundError
from .ollama_client import OllamaClient, OllamaError
from .screen_capture import CaptureResult, ScreenCapture, frame_difference
from .theory import TheoryIndex
from .utils import (
    extract_answer_letter,
    find_first_unanswered_question,
    find_option_line_box,
    get_logger,
    has_enough_text,
    looks_like_question,
    looks_like_test,
    normalize_question,
    question_preview,
    text_hash,
)
from .web_search import WebSearcher

log = get_logger("worker")

# Cada cuánto se comprueba la señal de stop mientras se espera.
_POLL_INTERVAL = 0.1


@dataclass
class SessionStats:
    """Contadores de la sesión, mostrados en la barra de estado."""

    cycles: int = 0
    ocr_runs: int = 0
    ai_calls: int = 0
    answered: int = 0
    skipped_frames: int = 0
    ai_latencies: list[int] = field(default_factory=list)

    @property
    def avg_latency_ms(self) -> int:
        if not self.ai_latencies:
            return 0
        return int(sum(self.ai_latencies) / len(self.ai_latencies))


@dataclass
class Highlight:
    """Zona de la pantalla a resaltar (coordenadas globales, en píxeles)."""

    left: int
    top: int
    width: int
    height: int
    letter: str = ""


class AnalysisWorker(QObject):
    """Bucle de análisis que vive en un hilo aparte."""

    # Señales hacia la GUI -------------------------------------------------
    # Los mensajes informativos NO viajan por una señal propia: van al logger,
    # que la ventana ya escucha (así hay un único camino y no se duplican).
    status_changed = pyqtSignal(str)
    result_ready = pyqtSignal(object)        # AnalysisResult
    show_answer = pyqtSignal(str, object)    # letra/texto, Highlight | None
    hide_answer = pyqtSignal()
    open_question = pyqtSignal(str)          # respuesta (notifica + copia)
    copy_answer = pyqtSignal(str)            # mantener en el portapapeles
    question_answered = pyqtSignal(object)   # HistoryEntry
    stats_changed = pyqtSignal(object)       # SessionStats
    fatal_error = pyqtSignal(str)
    finished = pyqtSignal()

    def __init__(
        self,
        config: AppConfig,
        ollama_client: OllamaClient,
        ocr_engine: OcrEngine,
        screen_capture: ScreenCapture,
        theory_index: TheoryIndex | None = None,
    ) -> None:
        super().__init__()
        self._config = config
        self._ollama = ollama_client
        self._ocr = ocr_engine
        self._capture = screen_capture
        self._theory = theory_index
        self._web: WebSearcher | None = (
            WebSearcher() if config.analysis.use_web_search else None
        )

        self._stop_event = threading.Event()
        self._processed: dict[str, HistoryEntry] = {}
        self._last_signature: bytes | None = None
        self.stats = SessionStats()

    # -- Control ------------------------------------------------------------

    def request_stop(self) -> None:
        """Pide al worker que termine de forma ordenada."""
        self._stop_event.set()

    @property
    def _running(self) -> bool:
        return not self._stop_event.is_set()

    def _log(self, message: str) -> None:
        """Mensaje informativo: fichero, consola y vista de registro."""
        log.info(message)

    # -- Bucle principal ----------------------------------------------------

    def run(self) -> None:
        """Punto de entrada del hilo. Itera hasta que se solicita stop."""
        self._stop_event.clear()
        self._processed.clear()
        self._last_signature = None
        self.stats = SessionStats()

        cfg = self._config.analysis
        self.status_changed.emit("En ejecución")
        self._log(
            f"Worker iniciado — intervalo {cfg.interval_seconds:.0f}s · "
            f"web {'ON' if cfg.use_web_search else 'OFF'} · "
            f"apuntes {'ON' if self._theory_enabled else 'OFF'}."
        )

        try:
            while self._running:
                wait = self._run_cycle()
                self.stats.cycles += 1
                self.stats_changed.emit(self.stats)
                if not self._running:
                    break
                self._sleep(wait)
        except Exception as exc:  # noqa: BLE001 - el hilo nunca debe morir mudo
            log.exception("Error no controlado en el worker")
            self.fatal_error.emit(f"Error interno del worker: {exc}")
        finally:
            self.hide_answer.emit()
            self.status_changed.emit("Detenido")
            self._log("Worker detenido.")
            self.finished.emit()

    def _sleep(self, seconds: float) -> None:
        """Espera reaccionando pronto a la señal de stop."""
        target = max(0.2, float(seconds))
        waited = 0.0
        while waited < target and self._running:
            self._stop_event.wait(_POLL_INTERVAL)
            waited += _POLL_INTERVAL

    # -- Un ciclo -----------------------------------------------------------

    def _run_cycle(self) -> float:
        """Ejecuta un ciclo completo. Devuelve cuántos segundos esperar."""
        cfg = self._config.analysis

        # 1) Captura.
        capture = self._capture.capture()
        if capture is None:
            self._log("No se pudo capturar la pantalla; reintentando.")
            return cfg.interval_seconds
        if not self._running:
            return cfg.interval_seconds

        # 2) ¿Ha cambiado la pantalla? Si no, nos ahorramos el OCR.
        if cfg.skip_unchanged_frames:
            signature = capture.signature()
            if self._last_signature is not None:
                diff = frame_difference(self._last_signature, signature)
                if diff < cfg.frame_change_threshold:
                    self.stats.skipped_frames += 1
                    return cfg.interval_seconds
            self._last_signature = signature

        # 3) OCR.
        try:
            ocr = self._ocr.run(capture.image)
            self.stats.ocr_runs += 1
        except TesseractNotFoundError as exc:
            self.fatal_error.emit(str(exc))
            self.request_stop()
            return cfg.interval_seconds
        except Exception as exc:  # noqa: BLE001
            self._log(f"Error en OCR: {exc}")
            return cfg.interval_seconds

        if not self._running:
            return cfg.interval_seconds

        # 4) ¿Hay texto suficiente?
        if not has_enough_text(ocr.text):
            self.result_ready.emit(
                AnalysisResult.failure("Sin texto suficiente en pantalla.")
            )
            self.hide_answer.emit()
            return cfg.interval_seconds

        # 5) ¿Pregunta ya vista? Reutilizamos sin llamar a la IA.
        key = text_hash(normalize_question(ocr.text))
        if key in self._processed:
            return self._reuse(self._processed[key])

        # 6) El TIPO lo decidimos aquí: si en pantalla hay opciones "A) B) C)"
        #    es un test, y punto. Los modelos pequeños fallan mucho en esto.
        is_test = looks_like_test(ocr.text)

        # 6b) Sin opciones y sin señal de enunciado no hay nada que preguntar:
        #     nos ahorramos la consulta (y que la IA se invente una pregunta).
        if not is_test and not looks_like_question(ocr.text):
            self.result_ready.emit(
                AnalysisResult.failure("No se ve ninguna pregunta en pantalla.")
            )
            self.hide_answer.emit()
            return cfg.interval_seconds

        # 7) Contexto (apuntes + web) y foco en la primera pregunta sin responder.
        context = self._build_context(ocr.text, is_test)
        focus = None if is_test else find_first_unanswered_question(ocr.text)
        if focus:
            self._log("Varias preguntas detectadas: respondiendo la primera libre.")
        if not self._running:
            return cfg.interval_seconds

        # 8) Consulta a la IA local.
        self.status_changed.emit("Analizando con la IA…")
        try:
            result = self._ollama.analyze(
                ocr.text, context=context, focus_question=focus, is_test=is_test
            )
            self.stats.ai_calls += 1
            self.stats.ai_latencies.append(result.latency_ms)
        except OllamaError as exc:
            self._log(f"IA no disponible: {exc}")
            self.status_changed.emit("En ejecución")
            return cfg.interval_seconds
        except Exception as exc:  # noqa: BLE001
            self._log(f"Error inesperado con la IA: {exc}")
            self.status_changed.emit("En ejecución")
            return cfg.interval_seconds

        if not self._running:
            return cfg.interval_seconds

        self.result_ready.emit(result)
        self._log(
            f"{result.kind.value} · «{result.answer[:60]}» · "
            f"confianza {result.confidence:.2f} · {result.latency_ms} ms"
        )

        # 9) Actuar y registrar.
        acted = self._handle_result(result, ocr.words, capture)
        if acted:
            entry = HistoryEntry(
                kind=result.kind,
                question=focus or question_preview(ocr.text),
                answer=result.answer,
                confidence=result.confidence,
            )
            self._processed[key] = entry
            self.stats.answered += 1
            self.question_answered.emit(entry)

        self.status_changed.emit("En ejecución")
        return self._next_wait(result.kind)

    def _next_wait(self, kind: QuestionKind) -> float:
        """Cadencia según lo que acabamos de resolver."""
        cfg = self._config.analysis
        if kind is QuestionKind.TEST:
            return cfg.test_interval_seconds
        if kind is QuestionKind.OPEN:
            return cfg.open_interval_seconds
        return cfg.interval_seconds

    # -- Reutilización de preguntas ya respondidas --------------------------

    def _reuse(self, entry: HistoryEntry) -> float:
        """Maneja una pregunta ya vista sin volver a llamar a la IA."""
        if entry.kind is QuestionKind.OPEN:
            # Mantener la respuesta a mano, pero sin volver a notificar.
            self.copy_answer.emit(entry.answer)
            return self._config.analysis.open_interval_seconds
        return self._config.analysis.test_interval_seconds

    # -- Contexto -----------------------------------------------------------

    @property
    def _theory_enabled(self) -> bool:
        return bool(
            self._config.analysis.use_theory
            and self._theory is not None
            and self._theory.available
        )

    def _build_context(self, ocr_text: str, is_test: bool) -> str | None:
        """Construye el contexto para la IA: apuntes + (web si no es test)."""
        parts: list[str] = []
        query = question_preview(ocr_text) or ocr_text[:200]

        if self._theory_enabled and self._theory is not None:
            try:
                passages = self._theory.retrieve(query)
            except Exception as exc:  # noqa: BLE001
                passages = []
                self._log(f"Los apuntes fallaron: {exc}")
            if passages:
                parts.append(
                    "APUNTES DE LA ASIGNATURA:\n"
                    + "\n".join(p.as_context() for p in passages)
                )
                self._log(f"Apuntes: {len(passages)} pasajes añadidos.")

        # La búsqueda web solo en preguntas abiertas: los TEST deben ser rápidos.
        if self._web is not None and not is_test:
            self.status_changed.emit("Buscando en la web…")
            try:
                snippets = self._web.search(query)
            except Exception as exc:  # noqa: BLE001
                snippets = []
                self._log(f"La búsqueda web falló: {exc}")
            if snippets:
                parts.append("BÚSQUEDA WEB:\n" + "\n".join(f"- {s}" for s in snippets))
                self._log(f"Búsqueda web: {len(snippets)} fragmentos añadidos.")

        return "\n\n".join(parts) if parts else None

    # -- Acciones sobre el resultado ---------------------------------------

    def _handle_result(
        self,
        result: AnalysisResult,
        words: list[OcrWord],
        capture: CaptureResult,
    ) -> bool:
        """Actúa según el resultado. Devuelve True si se mostró algo."""
        if result.kind is QuestionKind.NONE:
            self.hide_answer.emit()
            return False

        threshold = self._config.analysis.min_confidence
        if result.confidence < threshold:
            self._log(
                f"Confianza baja ({result.confidence:.2f} < {threshold:.2f}); "
                "no se muestra nada."
            )
            self.hide_answer.emit()
            return False

        if result.kind is QuestionKind.TEST:
            return self._handle_test(result, words, capture)

        # ABIERTA
        self.hide_answer.emit()
        if not result.answer:
            return False
        self.open_question.emit(result.answer)
        if self._config.overlay.show_open_answers:
            self.show_answer.emit(result.answer, None)
        return True

    def _handle_test(
        self,
        result: AnalysisResult,
        words: list[OcrWord],
        capture: CaptureResult,
    ) -> bool:
        """Muestra la letra correcta y, si se localiza, resalta la opción."""
        letter = extract_answer_letter(result.answer)
        if not letter:
            self._log("TEST sin letra clara; no se muestra respuesta.")
            self.hide_answer.emit()
            return False

        highlight = self._locate_option(words, letter, capture)
        where = "con resaltado" if highlight else "sin resaltado (opción no localizada)"
        self._log(f"Respuesta TEST: {letter} ({where}).")
        self.show_answer.emit(letter, highlight)
        return True

    @staticmethod
    def _locate_option(
        words: list[OcrWord], letter: str, capture: CaptureResult
    ) -> Highlight | None:
        """Traduce la caja de la opción a coordenadas globales de pantalla."""
        box = find_option_line_box(words, letter)
        if not box:
            return None
        left, top = capture.image_to_screen(box["left"], box["top"])
        right, bottom = capture.image_to_screen(
            box["left"] + box["width"], box["top"] + box["height"]
        )
        return Highlight(
            left=int(left),
            top=int(top),
            width=max(1, int(right - left)),
            height=max(1, int(bottom - top)),
            letter=letter,
        )
