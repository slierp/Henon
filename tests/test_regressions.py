# -*- coding: utf-8 -*-
"""Focused regressions for deep views, rendering and lifecycle."""

import os

from Henon.font_config import configure_font_database  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
configure_font_database()

import tempfile  # noqa: E402
import unittest  # noqa: E402
from pathlib import Path  # noqa: E402
from unittest import mock  # noqa: E402

import numpy as np  # noqa: E402
from PyQt6 import QtCore, QtGui, QtWidgets  # noqa: E402

from Henon import calc_cpu, core  # noqa: E402
from Henon.dialogs import AxisScaleDialog  # noqa: E402
from Henon.main_window import MainWindow  # noqa: E402
from Henon.settings import Settings  # noqa: E402
from Henon.widget import COLOR_RGB, HenonWidget  # noqa: E402


def _failing_worker(run_number, settings, shared):
    raise RuntimeError("intentional worker failure")


class DeepViewTests(unittest.TestCase):
    def test_deep_view_mapping_ignores_nonfinite_samples(self):
        indices, mask = core.pixel_indices(
            np.array([1.0 + 0.5e-6, np.nan, np.inf]),
            np.array([2.0 + 0.5e-6] * 3),
            xleft=1.0, xright=1.0 + 1e-6,
            ybottom=2.0, ytop=2.0 + 1e-6,
            width=4, height=2)
        self.assertEqual(mask.tolist(), [True, False, False])
        # fx=2, fy=1, then vertical flip gives row zero.
        self.assertEqual(indices[0], 2)


class QtRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or \
            QtWidgets.QApplication([])

    def make_window(self):
        window = MainWindow(Settings())
        self.addCleanup(self._close_window, window)
        return window

    @staticmethod
    def _close_window(window):
        window.shutdown()
        window.deleteLater()

    def test_deep_view_zoom_uses_widget_coordinates(self):
        window = self.make_window()
        window.initialize_calculation = mock.Mock()
        window.resize(320, 240)
        window.show()
        self.app.processEvents()
        # This selection remains below the old 1e-6 cutoff and must still zoom.
        old_view = (1.0, 1.0 + 1e-7, 2.0, 2.0 + 1e-7)
        window._apply_view(*old_view, remember=False)
        begin = QtCore.QPoint(10, 10)
        end = QtCore.QPoint(90, 70)
        window.zoom_to_widget_rect(begin, end)
        w = max(1, window.henon_widget.geometry().width())
        h = max(1, window.henon_widget.geometry().height())
        fx0, fx1 = 10.0 / w, 90.0 / w
        fy0, fy1 = 1.0 - 70.0 / h, 1.0 - 10.0 / h
        expected = (old_view[0] + (old_view[1] - old_view[0]) * fx0,
                    old_view[0] + (old_view[1] - old_view[0]) * fx1,
                    old_view[2] + (old_view[3] - old_view[2]) * fy0,
                    old_view[2] + (old_view[3] - old_view[2]) * fy1)
        actual = (window._settings.xleft, window._settings.xright,
                  window._settings.ybottom, window._settings.ytop)
        for got, want in zip(actual, expected):
            self.assertAlmostEqual(got, want)

    def test_orbit_initial_views_match_legacy_defaults(self):
        window = self.make_window()
        window.initialize_calculation = mock.Mock()
        settings = window._settings
        cases = (
            (True, True, (0.9, 1.4, -0.4, 0.4)),
            (True, False, (0.9, 1.4, -1.5, 1.5)),
            (False, True, (-0.3, 0.3, -0.4, 0.4)),
            (False, False, (-0.3, 0.3, -1.5, 1.5)),
        )
        for parameter, coordinate, expected in cases:
            with self.subTest(parameter=parameter, coordinate=coordinate):
                settings.orbit_parameter = parameter
                settings.orbit_coordinate = coordinate
                self.assertEqual(window._initial_orbit_view(), expected)

    def test_changing_orbit_selection_restores_its_default_view(self):
        window = self.make_window()
        window.initialize_calculation = mock.Mock()
        old_settings = window._settings
        old_settings.orbit_mode = True
        old_settings.xleft, old_settings.xright = -2.0, 2.0
        old_settings.ybottom, old_settings.ytop = -10.0, 10.0
        new_settings = old_settings.copy()
        new_settings.orbit_parameter = False
        new_settings.orbit_coordinate = False
        dialog = mock.Mock()
        dialog.exec.return_value = QtWidgets.QDialog.DialogCode.Accepted
        dialog.result = new_settings
        with mock.patch("Henon.main_window.SettingsDialog",
                        return_value=dialog):
            window.open_settings_dialog()
        self.assertEqual(
            (new_settings.xleft, new_settings.xright,
             new_settings.ybottom, new_settings.ytop),
            (-0.3, 0.3, -1.5, 1.5))
        window.initialize_calculation.assert_called_once_with()

    def test_axis_dialog_preserves_deep_view(self):
        settings = Settings()
        settings.xleft, settings.xright = 1.0, 1.0 + 1e-7
        settings.ybottom, settings.ytop = 2.0, 2.0 + 1e-7
        dialog = AxisScaleDialog(settings)
        self.addCleanup(dialog.deleteLater)
        self.assertGreater(dialog.spin_xleft.decimals(), 4)
        dialog._on_accept()
        self.assertIsNotNone(dialog.result)
        for got, want in zip(dialog.result,
                             (settings.xleft, settings.xright,
                              settings.ybottom, settings.ytop)):
            self.assertAlmostEqual(got, want, places=12)

    def test_sparse_render_is_complete_and_exportable(self):
        widget = HenonWidget()
        self.addCleanup(widget.deleteLater)
        widget.window_width, widget.window_height = 4, 3
        widget.window_representation = np.zeros((3, 4), dtype=np.uint8)
        widget.window_representation[1, 1] = 1
        settings = Settings()
        settings.enlarge_rare_pixels = True
        image = widget._build_image(COLOR_RGB[0], settings)
        accent = COLOR_RGB[0]
        expected = (accent[0] << 16) | (accent[1] << 8) | accent[2]
        count = sum(image.pixel(x, y) & 0xFFFFFF == expected
                    for y in range(3) for x in range(4))
        self.assertEqual(count, 5)  # centre plus four neighbours
        self.assertTrue(all((image.pixel(x, y) >> 24) & 0xFF == 255
                            for y in range(3) for x in range(4)))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sparse.png"
            self.assertTrue(widget.save_image(settings, path))
            self.assertFalse(QtGui.QImage(str(path)).isNull())

    def test_orbit_animation_rejects_swept_parameter(self):
        window = self.make_window()
        window.initialize_calculation = mock.Mock()
        settings = window._settings
        settings.orbit_mode = True
        settings.orbit_parameter = True
        settings.hena_anim = True
        settings.henb_anim = False
        with mock.patch.object(QtWidgets.QMessageBox, "warning") as warning:
            window.initialize_animation()
        warning.assert_called_once()
        self.assertFalse(window._animation_running)

        settings.hena_anim = False
        settings.henb_anim = True
        window.initialize_animation()
        self.assertTrue(window._animation_running)
        window.initialize_calculation.assert_called_once_with()

    def test_orbit_animation_uses_resolved_auto_interval(self):
        window = self.make_window()
        settings = window._settings
        settings.orbit_mode = True
        settings.iter_auto_mode_orbit = True
        settings.plot_interval_orbit = 100
        settings.hena_anim = False
        settings.henb_anim = True
        settings.henb_start = 0.0
        settings.henb_stop = 1.0
        settings.henb_increment = 0.5
        window._animation_running = True
        with mock.patch("Henon.main_window.core.auto_orbit_iterations",
                        return_value=(7, 3)):
            calc = window._build_calc_settings()
        self.assertEqual(calc["plot_interval_orbit"], 3)
        self.assertEqual(calc["max_iter_anim"], 9)

    def test_stale_controller_signals_are_ignored(self):
        window = self.make_window()
        current, stale = mock.Mock(), object()
        window._controller = current
        window._animation_running = True
        window._on_calculation_finished("stale result", stale)
        self.assertTrue(window._animation_running)
        window._on_controller_stopped(stale)
        self.assertIs(window._controller, current)
        with mock.patch.object(window.henon_widget, "refresh_pixmap") as refresh:
            window._on_screen_updated(stale)
            refresh.assert_not_called()
        window._on_calculation_finished("", current)
        self.assertFalse(window._animation_running)

        # Completion from the old controller must not cancel a pending
        # animation replacement.
        window._controller = current
        window._pending_settings = {"animation_running": True}
        window._animation_running = True
        window._on_calculation_finished("", current)
        self.assertTrue(window._animation_running)
        window._pending_settings = None

    def test_worker_exception_publishes_failure(self):
        shared = calc_cpu.make_shared(2, 2, 1, False)
        calc_cpu._worker_entry(_failing_worker, 0, {}, shared)
        self.assertEqual(shared[2][0], -1)
        self.assertTrue(shared[3].is_set())


if __name__ == "__main__":
    unittest.main()
