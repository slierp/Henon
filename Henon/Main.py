# -*- coding: utf-8 -*-
"""Application entry point for the H\u00e9non browser.

Works both as ``python Henon/Main.py`` (direct script execution) and
``python -m Henon.Main`` (package execution).
"""

import sys


def _ensure_package_importable():
    """Allow direct script execution from the Henon directory."""
    if __package__ in (None, ""):
        import os
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)


_ensure_package_importable()

from multiprocessing import freeze_support  # noqa: E402
from Henon.font_config import configure_font_database  # noqa: E402

configure_font_database()

from PyQt6 import QtWidgets  # noqa: E402

from Henon.main_window import MainWindow  # noqa: E402


def main():
    freeze_support()  # required for frozen builds with multiprocessing
    app = QtWidgets.QApplication.instance()
    if app is None:
        app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")  # follow the native colour scheme
    window = MainWindow()
    window.show()
    try:
        return app.exec()
    finally:
        # Guarantee worker/thread cleanup even when the event loop ends
        # without a window close event (app.quit(), KeyboardInterrupt).
        window.shutdown()


if __name__ == "__main__":
    sys.exit(main())
