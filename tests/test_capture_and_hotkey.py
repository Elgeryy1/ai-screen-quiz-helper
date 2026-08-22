"""Tests de la comparación de fotogramas y del parseo de atajos."""

from __future__ import annotations

from PIL import Image

from app.hotkey import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, parse_hotkey
from app.screen_capture import CaptureResult, frame_difference


def _capture(color, size=(200, 100), left=0, top=0) -> CaptureResult:
    image = Image.new("RGB", size, color)
    return CaptureResult(image=image, left=left, top=top, width=size[0], height=size[1])


def test_firmas_iguales_no_tienen_diferencia():
    a = _capture((10, 10, 10)).signature()
    b = _capture((10, 10, 10)).signature()
    assert frame_difference(a, b) == 0.0


def test_firmas_muy_distintas():
    a = _capture((0, 0, 0)).signature()
    b = _capture((255, 255, 255)).signature()
    assert frame_difference(a, b) > 0.9


def test_frame_difference_con_datos_ausentes():
    assert frame_difference(None, b"x") == 1.0
    assert frame_difference(b"xy", b"x") == 1.0


def test_image_to_screen_aplica_offset_y_escala():
    # Imagen de 200x100 que representa un área de 400x200 en pantalla.
    capture = CaptureResult(
        image=Image.new("RGB", (200, 100)), left=50, top=20, width=400, height=200
    )
    assert capture.image_to_screen(0, 0) == (50, 20)
    assert capture.image_to_screen(100, 50) == (250, 120)


def test_parse_hotkey_combinaciones_validas():
    mods, vk = parse_hotkey("Ctrl+F12")
    assert mods == MOD_CONTROL | MOD_NOREPEAT
    assert vk == 0x7B

    mods, _ = parse_hotkey("ctrl+alt+shift+K")
    assert mods == MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT


def test_parse_hotkey_invalido():
    assert parse_hotkey("") is None
    assert parse_hotkey("Ctrl") is None
    assert parse_hotkey("Ctrl+NoExiste") is None
