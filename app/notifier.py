"""Notificaciones nativas de Windows mediante winotify.

Incluye anti-spam (no repite la misma respuesta) y degradación limpia: si
winotify no está disponible o las notificaciones están desactivadas, se limita
a registrar el aviso en el log y la app sigue funcionando.
"""

from __future__ import annotations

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

    def __init__(self, app_id: str = "AI Screen Quiz Helper", enabled: bool = True) -> None:
        self.app_id = app_id
        self.enabled = enabled
        self._last_hash: str | None = None
        if not _WINOTIFY_AVAILABLE:
            log.warning("winotify no está disponible; se omitirán las notificaciones.")

    @property
    def available(self) -> bool:
        return _WINOTIFY_AVAILABLE

    def reset(self) -> None:
        """Olvida la última notificación (al arrancar una sesión nueva)."""
        self._last_hash = None

    def notify_open_question(self, answer: str) -> bool:
        """Notifica la respuesta sugerida a una pregunta abierta.

        Devuelve ``True`` solo si la notificación llegó a mostrarse.
        """
        if not self.enabled:
            return False

        message = (answer or "").strip()
        if not message:
            return False

        current = text_hash(message)
        if current == self._last_hash:
            log.debug("Notificación omitida (misma respuesta).")
            return False
        self._last_hash = current

        title = "Pregunta abierta detectada"
        if not _WINOTIFY_AVAILABLE or Notification is None:
            log.info("[notificación simulada] %s: %s", title, message)
            return False

        try:
            toast = Notification(
                app_id=self.app_id, title=title, msg=message, duration="short"
            )
            toast.show()
            log.info("Notificación mostrada: %s", message[:80])
            return True
        except Exception as exc:  # noqa: BLE001
            log.error("Error mostrando la notificación: %s", exc)
            return False
