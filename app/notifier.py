"""Notificaciones nativas de Windows mediante winotify.

Incluye anti-spam: no repite la misma notificación si el texto OCR de origen no
ha cambiado (se compara por hash).
"""

from __future__ import annotations

from typing import Optional

from .utils import get_logger, text_hash

log = get_logger("notifier")

try:
    from winotify import Notification
    _WINOTIFY_AVAILABLE = True
except Exception:  # noqa: BLE001 - winotify solo existe en Windows
    Notification = None  # type: ignore[assignment]
    _WINOTIFY_AVAILABLE = False


class Notifier:
    """Muestra notificaciones de Windows evitando repeticiones."""

    def __init__(self, app_id: str = "AI Screen Quiz Helper") -> None:
        self.app_id = app_id
        self._last_hash: Optional[str] = None
        if not _WINOTIFY_AVAILABLE:
            log.warning(
                "winotify no está disponible; las notificaciones se omitirán."
            )

    def reset(self) -> None:
        """Olvida el último texto notificado (al hacer Stop/Start)."""
        self._last_hash = None

    def notify_open_question(self, answer: str, source_text: str) -> bool:
        """Notifica una pregunta ABIERTA con la respuesta sugerida.

        Devuelve ``True`` si se mostró la notificación, ``False`` si se omitió
        (por anti-spam o porque winotify no está disponible).
        """
        current = text_hash(source_text)
        if current == self._last_hash:
            log.debug("Notificación omitida (texto sin cambios).")
            return False

        title = "Pregunta abierta detectada"
        message = answer.strip() or "(sin respuesta sugerida)"

        if not _WINOTIFY_AVAILABLE or Notification is None:
            log.info("[NOTIF simulada] %s: %s", title, message)
            self._last_hash = current
            return False

        try:
            toast = Notification(
                app_id=self.app_id,
                title=title,
                msg=message,
                duration="short",
            )
            toast.show()
            self._last_hash = current
            log.info("Notificación mostrada: %s", message)
            return True
        except Exception as exc:  # noqa: BLE001
            log.error("Error mostrando notificación: %s", exc)
            return False
