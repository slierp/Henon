"""Font configuration for Qt platforms without a native font database."""

import os
from pathlib import Path


_OFFSCREEN_PLATFORM = "offscreen"


def configure_font_database():
    """Provide fonts to Qt's headless FreeType font database on Windows.

    PyQt6 wheels do not ship Qt's font directory. Native Windows applications
    use the operating system's fonts, but the offscreen platform uses FreeType
    directly and can otherwise report that no fonts are available.
    An explicit ``QT_QPA_FONTDIR`` always takes precedence.
    """
    if os.name != "nt" or os.environ.get("QT_QPA_FONTDIR"):
        return

    platform = os.environ.get("QT_QPA_PLATFORM", "")
    platform = platform.split(":", 1)[0].lower()
    if platform != _OFFSCREEN_PLATFORM:
        return

    windows_dir = os.environ.get("WINDIR") or r"C:\Windows"
    font_dir = Path(windows_dir) / "Fonts"
    if font_dir.is_dir():
        os.environ["QT_QPA_FONTDIR"] = str(font_dir)
