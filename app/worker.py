"""Worker en segundo plano: orquesta captura -> OCR -> (web) -> IA -> acciones.

Se ejecuta en un ``QThread`` propio para no congelar la interfaz. La
comunicación con la GUI se hace exclusivamente mediante señales de Qt (que son
seguras entre hilos con conexiones en cola).

Características:
- Búsqueda web opcional para dar contexto real a la IA (solo en preguntas que
  no parecen test, para no ralentizar los TEST).
- Historial/deduplicación: no vuelve a consultar a la IA por una pregunta ya
  respondida (evita spam de notificaciones y repetir trabajo).
- Cadencia por tipo: TEST casi instantáneo; ABIERTA espera más (das tiempo a
  escribir); NADA usa el intervalo configurado.
"""

from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import QObject, pyqtSignal

from .ocr_engine import OcrEngine, TesseractNotFoundError
from .ollama_client import OllamaClient, OllamaError
from .screen_capture import ScreenCapture
from .web_search import WebSearcher
from .utils import (
    extract_answer_letter,
    find_first_unanswered_question,
    get_logger,
    has_enough_text,
    looks_like_test,
    normalize_question,
    question_preview,
    text_hash,
)

log = get_logger("worker")

# Cada cuánto (segundos) se comprueba la señal de stop mientras se "duerme".
_POLL_INTERVAL = 0.2

# Confianza mínima para actuar (marcar/notificar). Por debajo, no se actúa para
# evitar marcar opciones erróneas o notificar respuestas dudosas.
CONFIDENCE_MIN = 0.4


class AnalysisWorker(QObject):
    """Bucle de análisis que vive en un hilo aparte."""

    # Señales hacia la GUI -------------------------------------------------
    log_message = pyqtSignal(str)
    status_changed = pyqtSignal(str)
    result_ready = pyqtSignal(dict)
    show_letter = pyqtSignal(str)           # letra de la respuesta (A/B/C/D)
    hide_dot = pyqtSignal()
    open_question = pyqtSignal(str, str)    # respuesta, id_pregunta (notifica + copia)
    copy_answer = pyqtSignal(str)           # respuesta (solo mantener en portapapeles)
    question_answered = pyqtSignal(dict)    # {tipo, pregunta, respuesta} (historial)
    fatal_error = pyqtSignal(str)           # error que detiene el worker
    finished = pyqtSignal()

    def __init__(
        self,
        ollama_client: OllamaClient,
        ocr_engine: OcrEngine,
        screen_capture: Optional[ScreenCapture] = None,
        interval_seconds: float = 5.0,
        use_web_search: bool = False,
        theory_index=None,
        use_theory: bool = False,
    ) -> None:
        super().__init__()
        self._ollama = ollama_client
        self._ocr = ocr_engine
        self._capture = screen_capture or ScreenCapture()
        self._interval = max(1.0, float(interval_seconds))
        self._use_web_search = use_web_search
        self._web: Optional[WebSearcher] = WebSearcher() if use_web_search else None
        self._theory = theory_index
        self._use_theory = (
            use_theory
            and theory_index is not None
            and getattr(theory_index, "available", False)
        )

        self._stop_event = threading.Event()
        # hash_pregunta -> {"result": dict, "preview": str}
        self._processed: Dict[str, Dict[str, Any]] = {}

    # -- Control ------------------------------------------------------------

    def set_interval(self, seconds: float) -> None:
        self._interval = max(1.0, float(seconds))

    def request_stop(self) -> None:
        """Pide al worker que termine de forma ordenada."""
        self._stop_event.set()

    @property
    def _running(self) -> bool:
        return not self._stop_event.is_set()

    def _log(self, message: str) -> None:
        """Envía el mensaje a la GUI y al log de fichero/consola."""
        self.log_message.emit(message)
        log.info(message)

    # -- Bucle principal ----------------------------------------------------

    def run(self) -> None:
        """Punto de entrada del hilo. Itera hasta que se solicita stop."""
        self._stop_event.clear()
        self._processed.clear()
        self.status_changed.emit("En ejecución")
        web = "ON" if self._use_web_search else "OFF"
        self._log(f"Worker iniciado (búsqueda web: {web}, intervalo: {self._interval:.0f}s).")

        try:
            while self._running:
                self._run_cycle()
                if not self._running:
                    break
                self._sleep_interval()
        finally:
            self.hide_dot.emit()
            self.status_changed.emit("Detenido")
            self._log("Worker detenido.")
            self.finished.emit()

    def _sleep_interval(self) -> None:
        """Espera el intervalo configurado, pero reacciona pronto al stop.

        Flujo: capturar -> IA responde -> esperar el intervalo -> capturar...
        """
        waited = 0.0
        target = max(0.2, float(self._interval))
        while waited < target and self._running:
            self._stop_event.wait(_POLL_INTERVAL)
            waited += _POLL_INTERVAL

    # -- Un ciclo -----------------------------------------------------------

    def _run_cycle(self) -> None:
        """Ejecuta un ciclo completo capturando errores no fatales."""
        # 1) Captura de pantalla.
        capture = self._capture.capture()
        if capture is None:
            self._log("No se pudo capturar la pantalla; reintentando.")
            return
        if not self._running:
            return

        # 2) OCR (texto + coordenadas).
        try:
            ocr = self._ocr.run(capture.image)
        except TesseractNotFoundError as exc:
            self.fatal_error.emit(str(exc))
            self.request_stop()
            return
        except Exception as exc:  # noqa: BLE001
            self._log(f"Error en OCR: {exc}")
            return

        if not self._running:
            return

        # 3) ¿Hay texto suficiente?
        if not has_enough_text(ocr.text):
            self._log("Texto insuficiente en pantalla -> NADA.")
            self._emit_result({"tipo": "NADA", "respuesta": "", "confianza": 0.0,
                               "explicacion": "Sin texto suficiente."})
            self.hide_dot.emit()
            return

        # 4) ¿Pregunta ya vista? (deduplicación / historial)
        key = text_hash(normalize_question(ocr.text))
        if key in self._processed:
            self._reuse_processed(key, ocr.words, capture)
            return

        # 5) Contexto para la IA: teoría local (siempre que esté activa) y
        #    búsqueda web (solo si no parece test, para no ralentizar el TEST).
        context = self._build_context(ocr.text)

        # 5b) En documentos con varias preguntas, elegimos NOSOTROS (no la IA)
        #     la primera sin responder, de arriba a abajo.
        focus = find_first_unanswered_question(ocr.text)
        if focus:
            self._log(f"Varias preguntas: respondiendo la primera sin responder.")
        if not self._running:
            return

        # 6) Consulta a la IA local.
        self.status_changed.emit("Analizando con la IA...")
        try:
            result = self._ollama.analyze(ocr.text, context=context, focus_question=focus)
        except OllamaError as exc:
            self._log(f"IA no disponible: {exc}")
            self.status_changed.emit("En ejecución")
            return
        except Exception as exc:  # noqa: BLE001
            self._log(f"Error inesperado con la IA: {exc}")
            self.status_changed.emit("En ejecución")
            return

        if not self._running:
            return

        # 7) Guardar en historial y procesar.
        preview = focus or question_preview(ocr.text)
        self._processed[key] = {"result": result, "preview": preview}

        self._emit_result(result)
        acted = self._handle_result(result, ocr.words, capture)

        if acted:
            self.question_answered.emit(
                {"tipo": result.get("tipo", ""), "pregunta": preview,
                 "respuesta": result.get("respuesta", "")}
            )
        self.status_changed.emit("En ejecución")

    # -- Reutilización de preguntas ya respondidas --------------------------

    def _reuse_processed(self, key: str, words, capture) -> None:
        """Maneja una pregunta ya vista sin volver a llamar a la IA."""
        stored = self._processed[key]
        result = stored["result"]
        tipo = result.get("tipo", "NADA")

        if tipo == "TEST":
            # El badge ya se mostró (2 s) en la primera detección; no repetimos.
            pass
        elif tipo == "ABIERTA":
            # Mantener la respuesta en el portapapeles, sin volver a notificar.
            self.copy_answer.emit(result.get("respuesta", ""))
        else:  # NADA
            self.hide_dot.emit()

    # -- Búsqueda web -------------------------------------------------------

    def _build_context(self, ocr_text: str) -> Optional[str]:
        """Construye el contexto para la IA: teoría local + (web si no es test)."""
        parts: List[str] = []
        query = question_preview(ocr_text) or ocr_text[:200]
        is_test = looks_like_test(ocr_text)

        # Teoría de la asignatura (local y rápida): útil para test y abiertas.
        if self._use_theory and self._theory is not None:
            try:
                chunks = self._theory.retrieve(query, k=3)
            except Exception as exc:  # noqa: BLE001
                chunks = []
                self._log(f"Teoría falló: {exc}")
            if chunks:
                parts.append("TEORÍA DE LA ASIGNATURA:\n" + "\n".join(chunks))
                self._log(f"Teoría: {len(chunks)} pasajes añadidos.")

        # Búsqueda web: solo si NO parece test (para mantener el TEST rápido).
        if self._use_web_search and self._web is not None and not is_test:
            self.status_changed.emit("Buscando en la web...")
            try:
                snippets: List[str] = self._web.search(query)
            except Exception as exc:  # noqa: BLE001
                snippets = []
                self._log(f"Búsqueda web falló: {exc}")
            if snippets:
                parts.append(
                    "BÚSQUEDA WEB:\n" + "\n".join(f"- {s}" for s in snippets)
                )
                self._log(
                    f"Búsqueda web: {len(snippets)} fragmentos añadidos."
                )

        return "\n\n".join(parts) if parts else None

    # -- Manejo del resultado ----------------------------------------------

    def _emit_result(self, result: Dict[str, Any]) -> None:
        self.result_ready.emit(result)
        tipo = result.get("tipo", "NADA")
        conf = result.get("confianza", 0.0)
        resp = result.get("respuesta", "")
        self._log(
            f"Resultado: {tipo} | respuesta='{resp}' | confianza={conf:.2f}"
        )

    def _handle_result(
        self,
        result: Dict[str, Any],
        words: List[Dict[str, Any]],
        capture,
    ) -> bool:
        """Actúa según el resultado. Devuelve True si se actuó (TEST/ABIERTA)."""
        tipo = result.get("tipo", "NADA")
        conf = float(result.get("confianza", 0.0) or 0.0)

        if tipo == "NADA":
            self.hide_dot.emit()
            return False

        if conf < CONFIDENCE_MIN:
            # Confianza insuficiente: mejor no marcar ni notificar (evita errores).
            self._log(
                f"Confianza baja ({conf:.2f}) en {tipo}; no se marca/notifica."
            )
            self.hide_dot.emit()
            return False

        if tipo == "TEST":
            self._handle_test(result, words, capture)
        else:  # ABIERTA
            self.hide_dot.emit()
            answer = result.get("respuesta", "")
            self.open_question.emit(answer, answer[:40])
        return True

    def _handle_test(
        self,
        result: Dict[str, Any],
        words: List[Dict[str, Any]],
        capture,
    ) -> None:
        """Muestra la letra de la respuesta correcta (badge arriba a la derecha)."""
        letter = extract_answer_letter(result.get("respuesta", ""))
        if not letter:
            self._log("TEST sin letra clara; no se muestra respuesta.")
            self.hide_dot.emit()
            return
        self._log(f"Respuesta TEST: {letter} (mostrada arriba a la derecha).")
        self.show_letter.emit(letter)
