"""Qt binding auto-detection and cross-binding helpers for PySide6 and PyQt6."""
from __future__ import annotations

import os
from typing import Any

BINDING_NAME: str = ""
QtCore: Any = None
QtGui: Any = None
QtWidgets: Any = None
QtTest: Any = None


def _load_binding(name: str) -> bool:
    global BINDING_NAME, QtCore, QtGui, QtWidgets, QtTest
    if name == "PySide6":
        try:
            from PySide6 import QtCore as _c
            from PySide6 import QtGui as _g
            from PySide6 import QtTest as _t
            from PySide6 import QtWidgets as _w

            BINDING_NAME = "PySide6"
            QtCore, QtGui, QtWidgets, QtTest = _c, _g, _w, _t
            return True
        except ImportError:
            return False
    if name == "PyQt6":
        try:
            from PyQt6 import QtCore as _c
            from PyQt6 import QtGui as _g
            from PyQt6 import QtTest as _t
            from PyQt6 import QtWidgets as _w

            BINDING_NAME = "PyQt6"
            QtCore, QtGui, QtWidgets, QtTest = _c, _g, _w, _t
            return True
        except ImportError:
            return False
    return False


def ensure_qt_loaded() -> str:
    """Loads PySide6 or PyQt6 lazily and returns the active binding name."""
    if BINDING_NAME:
        return BINDING_NAME

    preferred = os.environ.get("QT_DOCVID_BINDING", "").strip()
    candidates = [preferred] if preferred in ("PySide6", "PyQt6") else ["PySide6", "PyQt6"]
    for candidate in candidates:
        if _load_binding(candidate):
            return BINDING_NAME

    raise RuntimeError(
        "No supported Qt binding found. Install either PySide6 or PyQt6 in your environment "
        "(e.g. `pip install PySide6` or `pip install PyQt6`)."
    )


def is_qobject_valid(obj: Any) -> bool:
    """Returns True if a Qt QObject wrapper still points to a live C++ object."""
    if obj is None:
        return False
    try:
        if BINDING_NAME == "PySide6":
            import shiboken6

            return bool(shiboken6.isValid(obj))
        if BINDING_NAME == "PyQt6":
            from PyQt6 import sip

            return not bool(sip.isdeleted(obj))
    except Exception:
        return False
    return True


def qimage_to_rgba_bytes(image: Any) -> bytes:
    """Converts any QImage to tightly packed RGBA8888 bytes across PySide6 and PyQt6."""
    fmt_enum = getattr(QtGui.QImage, "Format", QtGui.QImage)
    rgba_fmt = fmt_enum.Format_RGBA8888
    if image.format() != rgba_fmt:
        image = image.convertToFormat(rgba_fmt)

    width = int(image.width())
    height = int(image.height())
    expected_stride = width * 4
    bpl = int(image.bytesPerLine())
    total_bytes = bpl * height

    raw_ptr = image.constBits()
    if BINDING_NAME == "PyQt6":
        raw_ptr.setsize(total_bytes)
        buf = bytes(raw_ptr)
    else:
        buf = bytes(memoryview(raw_ptr)[:total_bytes])

    if bpl == expected_stride:
        return buf
    # Strip per-row padding if present
    rows = [buf[y * bpl : y * bpl + expected_stride] for y in range(height)]
    return b"".join(rows)


def qt_enum(parent: Any, nested_name: str, member: str) -> Any:
    """Safe scoped/unscoped Qt6 enum lookup."""
    nested = getattr(parent, nested_name, parent)
    return getattr(nested, member)
