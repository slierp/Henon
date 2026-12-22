# -*- coding: utf-8 -*-
"""Functional offscreen tests for the full calculation/UI lifecycle.

Covers the validation checklist: redraw/stop/restart, zoom/reset,
animation, orbit (bifurcation) mode, PNG export, transactional dialogs,
menu action wiring and the OpenCL-absent fallback.  All tests use tiny
buffers and iteration counts so the suite stays fast and deterministic.
"""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from Henon.font_config import configure_font_database  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
configure_font_database()

import multiprocessing as mp  # noqa: E402
import numpy as np  # noqa: E402
from PyQt6 import QtCore, QtGui, QtWidgets  # noqa: E402

from Henon import calc_opencl  # noqa: E402
from Henon.calc_opencl import OpenCLCalcController  # noqa: E402
from Henon.dialogs import AxisScaleDialog, SettingsDialog  # noqa: E402
from Henon.main_window import DEFAULT_VIEW, MainWindow  # noqa: E402
from Henon.settings import Settings  # noqa: E402
from Henon.widget import COLOR_RGB  # noqa: E402


def pump(app, predicate, timeout_s=30.0):
    """Run the event loop until *predicate* is true or timeout."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def fast_settings():
    """Settings with small, deterministic iteration limits."""
    s = Settings()
    s.iter_auto_mode = False
    s.max_iter = 20000
    s.plot_interval = 1000
    s.thread_count = 1
    s.animation_delay = 0
    return s


def calc_settings_dict(width=64, height=48):
    """Plain worker-settings dict for direct controller tests."""
    d = Settings().to_dict()
    d.update(window_width=width, window_height=height,
             animation_running=False, thread_count=1,
             max_iter=20000, plot_interval=1000, drop_iter=50,
             animation_delay=0, benchmark=False, orbit_mode=False)
    return d


class FunctionalTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or \
            QtWidgets.QApplication([])

    def make_window(self, settings=None):
        """Create, show and settle a MainWindow with fast settings."""
        window = MainWindow(settings if settings is not None
                            else fast_settings())
        window.resize(320, 240)
        window.show()
        self.addCleanup(self._close_window, window)
        settled = pump(self.app,
                       lambda: window._controller is None and
                       window.henon_widget.window_width > 1,
                       timeout_s=20.0)
        self.assertTrue(settled, "initial calculation did not settle")
        return window

    @staticmethod
    def _close_window(window):
        window.close()
        window.deleteLater()


class AttractorLifecycleTests(FunctionalTestCase):
    def test_initial_render_draws_pixels(self):
        window = self.make_window()
        representation = window.henon_widget.window_representation
        self.assertGreater(int(representation.sum()), 0,
                           "the initial attractor was not drawn")
        self.assertIsNotNone(window.henon_widget.pixmap())
        self.assertEqual(mp.active_children(), [])

    def test_status_bar_clears_when_calculation_finishes(self):
        window = self.make_window()
        window.restart_calculation()
        self.assertEqual(window.statusBar().currentMessage(),
                         "Calculating…")
        settled = pump(
            self.app,
            lambda: (window._controller is None and
                     window.henon_widget.window_representation.sum() > 0),
            timeout_s=20.0)
        self.assertTrue(settled, "redraw did not complete")
        self.assertEqual(window.statusBar().currentMessage(), "")

    def test_redraw_stop_restart_is_clean_and_non_blocking(self):
        window = self.make_window()
        representation = window.henon_widget.window_representation

        # Effectively infinite run so the stop path is exercised.
        window._settings.max_iter = 10 ** 9
        window.restart_calculation()
        started = pump(self.app, lambda: window._controller is not None,
                       timeout_s=5.0)
        self.assertTrue(started, "calculation did not start")
        # Let workers draw at least one merged chunk.
        pump(self.app, lambda: int(representation.sum()) > 0,
             timeout_s=10.0)

        # Stop must not block the GUI thread.
        begin = time.monotonic()
        window.stop_user_command()
        self.assertLess(time.monotonic() - begin, 0.5,
                        "stop blocked the GUI thread")

        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=15.0)
        self.assertTrue(settled, "stop did not complete in time")
        self.assertEqual(mp.active_children(), [],
                         "orphan worker processes after stop")

        # Restart with finite limits and verify completion.
        window._settings.max_iter = 20000
        window.restart_calculation()
        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=20.0)
        self.assertTrue(settled, "restart did not complete in time")
        self.assertGreater(int(representation.sum()), 0)
        self.assertEqual(mp.active_children(), [])

    def test_zoom_previous_reset_and_zoom_out(self):
        window = self.make_window()
        s = window._settings
        self.assertEqual((s.xleft, s.xright, s.ybottom, s.ytop),
                         DEFAULT_VIEW)
        w = max(1, window.henon_widget.geometry().width())
        h = max(1, window.henon_widget.geometry().height())
        window.zoom_to_widget_rect(QtCore.QPoint(int(w * 0.2),
                                                 int(h * 0.2)),
                                   QtCore.QPoint(int(w * 0.8),
                                                 int(h * 0.8)))
        self.assertNotEqual((s.xleft, s.xright, s.ybottom, s.ytop),
                         DEFAULT_VIEW)
        self.assertEqual(len(window._previous_views), 1)
        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=20.0)
        self.assertTrue(settled)
        self.assertGreater(int(window.henon_widget.window_representation
                               .sum()), 0)

        window.previous_view()
        self.assertEqual((s.xleft, s.xright, s.ybottom, s.ytop),
                         DEFAULT_VIEW)
        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=20.0)
        self.assertTrue(settled)

        window.zoom_out()
        self.assertEqual((s.xleft, s.xright, s.ybottom, s.ytop),
                         (-10.0, 10.0, -10.0, 10.0))
        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=20.0)
        self.assertTrue(settled)

        window.reset_view()
        self.assertEqual((s.xleft, s.xright, s.ybottom, s.ytop),
                         DEFAULT_VIEW)
        self.assertEqual(window._previous_views, [])
        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=20.0)
        self.assertTrue(settled)
        self.assertEqual(mp.active_children(), [])

    def test_orbit_mode_toggle(self):
        window = self.make_window()
        s = window._settings
        window.toggle_orbit_mode(True)
        self.assertTrue(s.orbit_mode)
        self.assertTrue(window.action_orbit.isChecked())
        self.assertEqual((s.xleft, s.xright, s.ybottom, s.ytop),
                         (0.9, 1.4, -0.4, 0.4))
        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=30.0)
        self.assertTrue(settled, "orbit calculation did not finish")
        self.assertGreater(int(window.henon_widget.window_representation
                               .sum()), 0,
                           "bifurcation map drew no pixels")

        window.toggle_orbit_mode(False)
        self.assertFalse(s.orbit_mode)
        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=20.0)
        self.assertTrue(settled)
        self.assertEqual(mp.active_children(), [])

    def test_animation_completes_and_resets_flag(self):
        window = self.make_window()
        s = window._settings
        s.hena_anim = True
        s.henb_anim = False
        s.hena_start = 1.0
        s.hena_stop = 1.4
        s.hena_increment = 0.1
        s.plot_interval_anim = 500
        s.animation_delay = 0
        window.initialize_animation()
        self.assertTrue(window._animation_running)
        settled = pump(self.app,
                       lambda: (not window._animation_running) and
                       window._controller is None,
                       timeout_s=30.0)
        self.assertTrue(settled, "animation did not complete")
        # The final frame (a = 1.4) must have drawn the attractor.
        self.assertGreater(int(window.henon_widget.window_representation
                               .sum()), 0)
        self.assertEqual(mp.active_children(), [])

    def test_reverse_orbit_animation_completes(self):
        s = fast_settings()
        s.orbit_mode = True
        s.iter_auto_mode_orbit = False
        s.orbit_parameter = True
        s.hena_anim = False
        s.henb_anim = True
        s.henb_start = 0.4
        s.henb_stop = 0.2
        s.henb_increment = 0.1
        s.plot_interval_orbit = 10
        s.max_iter_orbit = 100
        s.drop_iter = 0
        window = self.make_window(s)
        window.initialize_animation()
        self.assertTrue(window._animation_running)
        settled = pump(self.app,
                       lambda: (not window._animation_running) and
                       window._controller is None,
                       timeout_s=30.0)
        self.assertTrue(settled, "reverse orbit animation did not complete")
        self.assertGreater(int(window.henon_widget.window_representation
                               .sum()), 0)
        self.assertEqual(mp.active_children(), [])

    def test_png_export_is_valid_and_matches_view(self):
        window = self.make_window()
        representation = window.henon_widget.window_representation
        self.assertGreater(int(representation.sum()), 0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "设置" / "héllo wörld.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            self.assertTrue(
                window.henon_widget.save_image(window._settings, path))
            image = QtGui.QImage(str(path))
            self.assertFalse(image.isNull(), "exported PNG is unreadable")
            self.assertEqual((image.width(), image.height()),
                             (window.henon_widget.window_width,
                              window.henon_widget.window_height))
            rgb = COLOR_RGB[window._settings.color % len(COLOR_RGB)]
            accent = (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]
            count = 0
            for y in range(image.height()):
                for x in range(image.width()):
                    if image.pixel(x, y) & 0xFFFFFF == accent:
                        count += 1
            self.assertEqual(count, int(representation.sum()),
                             "exported pixels do not match the view")

    @staticmethod
    def _find_action(window, shortcut):
        target = QtGui.QKeySequence(shortcut)
        for menu_action in window.menuBar().actions():
            menu = menu_action.menu()
            if menu is None:
                continue
            for action in menu.actions():
                if action.shortcut() == target and action.isEnabled():
                    return action
        return None

    def test_menu_actions_are_connected(self):
        window = self.make_window()
        s = window._settings
        zoom_action = self._find_action(window, "Z")
        reset_action = self._find_action(window, "F5")
        benchmark_action = self._find_action(window, "B")
        self.assertIsNotNone(zoom_action, "zoom-out action missing")
        self.assertIsNotNone(reset_action, "reset-view action missing")
        self.assertIsNotNone(benchmark_action, "benchmark action missing")

        zoom_action.trigger()
        self.assertEqual((s.xleft, s.xright, s.ybottom, s.ytop),
                         (-10.0, 10.0, -10.0, 10.0))
        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=20.0)
        self.assertTrue(settled)

        reset_action.trigger()
        self.assertEqual((s.xleft, s.xright, s.ybottom, s.ytop),
                         DEFAULT_VIEW)
        self.assertEqual(window._previous_views, [])

        benchmark_action.trigger()
        self.assertTrue(s.benchmark)
        benchmark_action.trigger()
        self.assertFalse(s.benchmark)

        settled = pump(self.app, lambda: window._controller is None,
                       timeout_s=20.0)
        self.assertTrue(settled)
        self.assertEqual(mp.active_children(), [])


class DialogTransactionTests(FunctionalTestCase):
    def test_settings_dialog_cancel_discards_edits(self):
        s = Settings()
        dialog = SettingsDialog(s)
        dialog.spin_hena.setValue(2.5)
        dialog.spin_henb.setValue(1.5)
        dialog.reject()
        self.assertIsNone(dialog.result)
        self.assertAlmostEqual(s.hena, 1.4)
        self.assertAlmostEqual(s.henb, 0.3)

    def test_settings_dialog_accept_is_transactional(self):
        s = Settings()
        dialog = SettingsDialog(s)
        dialog.spin_hena.setValue(1.3)
        dialog._on_accept()
        self.assertIsNotNone(dialog.result)
        self.assertAlmostEqual(dialog.result.hena, 1.3)
        # The original settings object is untouched until the caller
        # applies the result.
        self.assertAlmostEqual(s.hena, 1.4)

    def test_axis_dialog_rejects_inverted_bounds(self):
        dialog = AxisScaleDialog(Settings())
        dialog.spin_xleft.setValue(2.0)
        dialog.spin_xright.setValue(-2.0)
        with mock.patch.object(QtWidgets.QMessageBox, "warning") as warn:
            dialog._on_accept()
        self.assertIsNone(dialog.result)
        warn.assert_called_once()

    def test_axis_dialog_accept_returns_bounds(self):
        dialog = AxisScaleDialog(Settings())
        dialog.spin_xleft.setValue(-2.0)
        dialog.spin_xright.setValue(2.0)
        dialog.spin_ybottom.setValue(-1.0)
        dialog.spin_ytop.setValue(1.0)
        dialog._on_accept()
        self.assertEqual(dialog.result, (-2.0, 2.0, -1.0, 1.0))


@unittest.skipIf(calc_opencl.opencl_available(),
                 "pyopencl is installed")
class OpenclAbsentTests(FunctionalTestCase):
    def test_main_window_falls_back_to_cpu(self):
        s = fast_settings()
        s.opencl_enabled = True
        window = MainWindow(s)
        # Constructing the window disables OpenCL and records a notice.
        self.assertFalse(s.opencl_enabled)
        self.assertTrue(window._opencl_notice)
        window.resize(320, 240)
        window.show()
        self.addCleanup(self._close_window, window)
        settled = pump(self.app,
                       lambda: window._controller is None and
                       window.henon_widget.window_width > 1,
                       timeout_s=20.0)
        self.assertTrue(settled)
        self.assertEqual(window._calc_backend, "cpu")
        self.assertGreater(int(window.henon_widget.window_representation
                               .sum()), 0)

    def test_settings_dialog_disables_opencl_section(self):
        dialog = SettingsDialog(Settings())
        self.assertFalse(dialog.check_opencl.isEnabled())
        self.assertFalse(dialog.check_opencl.isChecked())

    def test_opencl_controller_reports_missing_module(self):
        buffer = np.zeros((48, 64), dtype=np.uint8)
        controller = OpenCLCalcController(calc_settings_dict(), buffer)
        messages = []
        controller.calculation_finished.connect(messages.append)
        stopped = []
        controller.stopped.connect(lambda: stopped.append(True))
        controller.start()
        done = pump(self.app, lambda: bool(messages), timeout_s=10.0)
        self.assertTrue(done, "OpenCL controller did not report a result")
        self.assertIn("pyopencl", messages[0])
        self.assertTrue(stopped)
        controller.wait(5000)
        self.assertFalse(controller.isRunning())
        controller.shutdown()
        self.assertEqual(mp.active_children(), [])


if __name__ == "__main__":
    unittest.main()