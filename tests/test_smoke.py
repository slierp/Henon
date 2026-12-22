# -*- coding: utf-8 -*-
"""Offscreen smoke tests: CPU controller lifecycle and main window.

These tests exercise the real multiprocessing backend with tiny
buffers and iteration counts so they stay fast and deterministic.
"""

import os
import time
import unittest

from Henon.font_config import configure_font_database  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
configure_font_database()

import multiprocessing as mp  # noqa: E402
import numpy as np  # noqa: E402
from PyQt6 import QtCore, QtWidgets  # noqa: E402

from Henon.calc_cpu import CpuCalcController  # noqa: E402
from Henon.settings import Settings  # noqa: E402


def make_settings_dict(width=64, height=48, thread_count=1):
    s = Settings()
    d = s.to_dict()
    d.update(window_width=width, window_height=height,
             animation_running=False, thread_count=thread_count,
             max_iter=20000, plot_interval=1000, drop_iter=50,
             animation_delay=0, benchmark=True,
             orbit_mode=False, max_iter_orbit=200,
             plot_interval_orbit=100, max_iter_anim=2000,
             plot_interval_anim=1000)
    return d


def pump(app, predicate, timeout_s=20.0):
    """Run the event loop until *predicate* is true or timeout."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


class CpuControllerLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or \
            QtWidgets.QApplication([])

    def test_calculation_completes_and_cleans_up(self):
        buffer = np.zeros((48, 64), dtype=np.uint8)
        controller = CpuCalcController(make_settings_dict(), buffer)
        finished = []
        controller.calculation_finished.connect(finished.append)
        controller.start()
        done = pump(self.app, lambda: bool(finished), timeout_s=30.0)
        self.assertTrue(done, "calculation did not finish in time")
        self.assertIn("finished in", finished[0])
        controller.wait(5000)
        self.assertFalse(controller.isRunning())
        # The attractor should have drawn some pixels.
        self.assertGreater(int(buffer.sum()), 0)
        # No orphan worker processes may remain.
        self.assertEqual([p for p in mp.active_children()], [])

    def test_stop_is_bounded(self):
        buffer = np.zeros((48, 64), dtype=np.uint8)
        settings = make_settings_dict(thread_count=2)
        settings["max_iter"] = 10 ** 9  # effectively infinite
        controller = CpuCalcController(settings, buffer)
        controller.start()
        time.sleep(0.5)  # let workers get going
        stopped = []
        controller.stopped.connect(lambda: stopped.append(True))
        controller.stop()
        done = pump(self.app, lambda: bool(stopped), timeout_s=15.0)
        self.assertTrue(done, "stop did not complete in time")
        controller.shutdown()
        self.assertFalse(controller.isRunning())
        self.assertEqual([p for p in mp.active_children()], [])


class MainWindowSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or \
            QtWidgets.QApplication([])

    def test_construct_show_and_close(self):
        from Henon.dialogs import AxisScaleDialog, HelpDialog, SettingsDialog
        from Henon.main_window import MainWindow

        # Dialogs construct and can be dismissed without interaction.
        settings = Settings()
        for dialog in (HelpDialog(), SettingsDialog(settings),
                       AxisScaleDialog(settings)):
            dialog.show()
            self.app.processEvents()
            dialog.close()
            dialog.deleteLater()

        s = Settings()
        s.iter_auto_mode = False
        s.max_iter = 20000
        s.plot_interval = 1000
        s.thread_count = 1
        s.animation_delay = 0
        window = MainWindow(s)
        window.resize(320, 240)
        window.show()
        # The debounced resize settles and starts a calculation; wait
        # until it finishes (or at least the controller is cleaned up).
        done = pump(self.app,
                    lambda: window._controller is None and
                    window.henon_widget.window_width > 1,
                    timeout_s=10.0)
        self.assertTrue(done, "initial calculation did not settle")
        window.close()  # triggers shutdown()
        self.app.processEvents()
        window.deleteLater()
        self.app.processEvents()
        self.assertEqual([p for p in mp.active_children()], [])


if __name__ == "__main__":
    unittest.main()