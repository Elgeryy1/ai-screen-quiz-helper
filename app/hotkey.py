"""Atajos de teclado GLOBALES para Windows.

Usa la API nativa ``RegisterHotKey`` (vía ctypes) para que los atajos funcionen
aunque la aplicación no tenga el foco, y capta ``WM_HOTKEY`` con un filtro de
eventos nativo de Qt.

Se implementa como subclase pura de ``QAbstractNativeEventFilter`` (sin mezclar
``QObject``) para evitar problemas con la herencia múltiple de PyQt.
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from ctypes import wintypes

from PyQt6.QtCore import QAbstractNativeEventFilter

from .utils import get_logger

log = get_logger("hotkey")

# Constantes de la API de Windows.
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

_MODIFIERS = {
    "CTRL": MOD_CONTROL,
    "CONTROL": MOD_CONTROL,
    "ALT": MOD_ALT,
    "SHIFT": MOD_SHIFT,
    "WIN": MOD_WIN,
    "META": MOD_WIN,
}

# Teclas soportadas como parte del atajo (virtual key codes de Windows).
_KEYS: dict[str, int] = {f"F{i}": 0x6F + i for i in range(1, 25)}
_KEYS.update({chr(c): c for c in range(ord("A"), ord("Z") + 1)})
_KEYS.update({str(d): ord(str(d)) for d in range(0, 10)})
_KEYS.update({"ESC": 0x1B, "ESCAPE": 0x1B, "SPACE": 0x20, "INS": 0x2D, "DEL": 0x2E})

try:
    _user32 = ctypes.windll.user32
    _user32.RegisterHotKey.argtypes = [
        wintypes.HWND,
        ctypes.c_int,
        wintypes.UINT,
        wintypes.UINT,
    ]
    _user32.RegisterHotKey.restype = wintypes.BOOL
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wintypes.BOOL
    _WINDOWS = True
except Exception:  # noqa: BLE001 - solo Windows
    _user32 = None
    _WINDOWS = False


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """Convierte "Ctrl+F12" en ``(modificadores, virtual key)``.

    Devuelve ``None`` si la combinación no se reconoce.
    """
    if not text:
        return None
    mods = 0
    key: int | None = None
    for part in str(text).replace(" ", "").split("+"):
        token = part.upper()
        if not token:
            continue
        if token in _MODIFIERS:
            mods |= _MODIFIERS[token]
        elif token in _KEYS:
            key = _KEYS[token]
        else:
            return None
    if key is None:
        return None
    return (mods | MOD_NOREPEAT, key)


class GlobalHotkeys(QAbstractNativeEventFilter):
    """Registra varios atajos globales y despacha los callbacks.

    Hay que instalarlo como filtro nativo de la aplicación::

        QApplication.instance().installNativeEventFilter(hotkeys)
    """

    def __init__(self, hwnd: int = 0) -> None:
        super().__init__()
        self._hwnd = hwnd
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._labels: dict[int, str] = {}
        self._next_id = 1

    @property
    def registered(self) -> dict[int, str]:
        """Atajos registrados con éxito: ``{id: descripción}``."""
        return dict(self._labels)

    def register(self, combo: str, callback: Callable[[], None]) -> bool:
        """Registra un atajo. Devuelve ``True`` si Windows lo aceptó."""
        parsed = parse_hotkey(combo)
        if parsed is None:
            log.warning("Combinación de teclas no reconocida: %r", combo)
            return False
        if not _WINDOWS or _user32 is None:
            return False

        mods, vk = parsed
        hotkey_id = self._next_id
        try:
            ok = bool(_user32.RegisterHotKey(self._hwnd or None, hotkey_id, mods, vk))
        except Exception as exc:  # noqa: BLE001
            log.warning("Error registrando el atajo %s: %s", combo, exc)
            return False

        if not ok:
            log.warning("No se pudo registrar el atajo global %s (¿ocupado?).", combo)
            return False

        self._callbacks[hotkey_id] = callback
        self._labels[hotkey_id] = combo
        self._next_id += 1
        log.info("Atajo global registrado: %s", combo)
        return True

    def unregister_all(self) -> None:
        if not _WINDOWS or _user32 is None:
            return
        for hotkey_id in list(self._callbacks):
            try:
                _user32.UnregisterHotKey(self._hwnd or None, hotkey_id)
            except Exception:  # noqa: BLE001
                pass
        self._callbacks.clear()
        self._labels.clear()

    def nativeEventFilter(self, event_type, message):  # noqa: N802 (firma de Qt)
        """Capta WM_HOTKEY y dispara el callback correspondiente."""
        try:
            et = bytes(event_type)
        except Exception:  # noqa: BLE001
            return False, 0
        if b"MSG" not in et:
            return False, 0
        try:
            msg = wintypes.MSG.from_address(int(message))
        except Exception:  # noqa: BLE001
            return False, 0
        if msg.message == WM_HOTKEY:
            callback = self._callbacks.get(int(msg.wParam))
            if callback is not None:
                callback()
        return False, 0
