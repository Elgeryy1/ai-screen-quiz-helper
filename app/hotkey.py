"""Atajo de teclado GLOBAL para Windows (cierre de emergencia).

Usa la API nativa ``RegisterHotKey`` (vía ctypes) para que el atajo funcione
aunque la aplicación NO tenga el foco (estás en otra ventana). Captura el
mensaje ``WM_HOTKEY`` mediante un filtro de eventos nativo de Qt y llama a un
callback cuando se pulsa.

Se implementa como subclase PURA de ``QAbstractNativeEventFilter`` (sin mezclar
``QObject``) para evitar problemas de inicialización con la herencia múltiple.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import Callable

from PyQt6.QtCore import QAbstractNativeEventFilter

from .utils import get_logger

log = get_logger("hotkey")

# Constantes de la API de Windows.
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
VK_F12 = 0x7B

try:
    _user32 = ctypes.windll.user32
    _user32.RegisterHotKey.argtypes = [
        wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT
    ]
    _user32.RegisterHotKey.restype = wintypes.BOOL
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wintypes.BOOL
    _WIN = True
except Exception:  # noqa: BLE001 - solo Windows
    _user32 = None
    _WIN = False


class GlobalHotkey(QAbstractNativeEventFilter):
    """Registra un atajo global y llama a ``on_activated`` cuando se pulsa.

    Por defecto, Ctrl+F12. Hay que instalarlo como filtro nativo en la
    aplicación: ``QApplication.instance().installNativeEventFilter(hk)`` y
    llamar a :meth:`register`.
    """

    def __init__(
        self,
        on_activated: Callable[[], None],
        hwnd: int = 0,
        hotkey_id: int = 1,
        modifiers: int = MOD_CONTROL | MOD_NOREPEAT,
        vk: int = VK_F12,
    ) -> None:
        super().__init__()
        self._cb = on_activated
        self._hwnd = hwnd
        self._id = hotkey_id
        self._mods = modifiers
        self._vk = vk
        self._registered = False

    @property
    def description(self) -> str:
        return "Ctrl+F12"

    def register(self) -> bool:
        """Registra el atajo global. Devuelve True si lo consigue."""
        if not _WIN or _user32 is None:
            return False
        try:
            ok = _user32.RegisterHotKey(
                self._hwnd or None, self._id, self._mods, self._vk
            )
            self._registered = bool(ok)
            if self._registered:
                log.info("Atajo global registrado: %s", self.description)
            else:
                log.warning(
                    "No se pudo registrar el atajo global %s (¿ocupado?).",
                    self.description,
                )
            return self._registered
        except Exception as exc:  # noqa: BLE001
            log.warning("Error registrando atajo global: %s", exc)
            return False

    def unregister(self) -> None:
        if self._registered and _user32 is not None:
            try:
                _user32.UnregisterHotKey(self._hwnd or None, self._id)
            except Exception:  # noqa: BLE001
                pass
            self._registered = False

    def nativeEventFilter(self, event_type, message):  # noqa: N802 (firma Qt)
        """Capta WM_HOTKEY y dispara el callback."""
        try:
            et = bytes(event_type)
        except Exception:  # noqa: BLE001
            et = b""
        if b"MSG" in et:
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == self._id:
                    self._cb()
            except Exception:  # noqa: BLE001
                pass
        return False, 0
