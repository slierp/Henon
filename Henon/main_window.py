# -*- coding: utf-8 -*-
"""Main application window.

Modernised PyQt6 replacement for the legacy ``MainGui``:

* Fusion style following the desktop theme (no hard-coded palette);
* organised menus with checkable toggles, separators and shortcuts;
* a single calculation controller at a time with deterministic
  stop/restart lifecycle (no orphaned workers);
* settings edits are transactional and only applied when accepted.
"""

from __future__ import annotations

import os

from PyQt6 import QtCore, QtGui, QtWidgets

from Henon import calc_cpu, calc_opencl, core
from Henon.dialogs import AxisScaleDialog, HelpDialog, SettingsDialog
from Henon.settings import (SETTINGS_FILTER, Settings, load_settings_json,
                            save_settings_json)
from Henon.widget import HenonWidget

#: Default (reset) view for the standard attractor mode.
DEFAULT_VIEW = (-1.5, 1.5, -0.4, 0.4)  # xleft, xright, ybottom, ytop


class MainWindow(QtWidgets.QMainWindow):
    """Main window: menu, status bar and the Henon widget."""

    def __init__(self, settings: Settings | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("H\u00e9non browser"))
        self.resize(1024, 576)

        self._settings = settings if settings is not None else Settings()
        self._previous_views: list[tuple] = []
        self._animation_running = False
        self._full_screen = False
        self._enable_arrow_keys = False
        self._arrow_key_locked = False
        self._controller = None
        self._calc_backend = "cpu"
        self._pending_settings: dict | None = None
        self._closing = False
        self._prev_dir_path = ""

        # If OpenCL was enabled in a previous session but is unavailable
        # now, fall back to the CPU backend with a clear message.
        self._opencl_notice = ""
        if (self._settings.opencl_enabled and
                not calc_opencl.opencl_available()):
            self._settings.opencl_enabled = False
            self._opencl_notice = self.tr(
                "OpenCL is unavailable (pyopencl not installed); "
                "using the CPU backend.")

        self._create_menu()
        self._create_central_widget()
        # Activate the top-level layout before the first show. Qt's offscreen
        # platform otherwise warns about propagateSizeHints().
        self.layout().activate()

        self.henon_widget.resize_settled.connect(self._on_resize_settled)
        if self._opencl_notice:
            QtCore.QTimer.singleShot(
                0, lambda: self.statusBar().showMessage(
                    self._opencl_notice, 8000))

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _create_central_widget(self):
        self.henon_widget = HenonWidget(self)
        container = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.henon_widget)
        self.setCentralWidget(container)
        self.statusBar().showMessage(self.tr("Ready"))

    def _create_menu(self):
        bar = self.menuBar()

        # File -------------------------------------------------------------
        file_menu = bar.addMenu(self.tr("&File"))
        self._add_action(file_menu, self.tr("&Open settings\u2026"),
                         "Ctrl+O", self.open_settings_file,
                         self.tr("Load settings from a JSON file"))
        self._add_action(file_menu, self.tr("&Save settings\u2026"),
                         "Ctrl+S", self.save_settings_file,
                         self.tr("Save settings to a JSON file"))
        file_menu.addSeparator()
        self._add_action(file_menu, self.tr("&Export image\u2026"),
                         "Ctrl+E", self.save_image,
                         self.tr("Export the current view as a PNG image"))
        self._add_action(file_menu, self.tr("Load &defaults"),
                         "", self.load_default_settings,
                         self.tr("Restore all default settings"))
        file_menu.addSeparator()
        self._add_action(file_menu, self.tr("&Quit"),
                         "Ctrl+Q", self.close,
                         self.tr("Exit the application"))

        # Run --------------------------------------------------------------
        run_menu = bar.addMenu(self.tr("&Run"))
        self._add_action(run_menu, self.tr("&Settings\u2026"), "S",
                         self.open_settings_dialog,
                         self.tr("Change calculation and appearance settings"))
        self._add_action(run_menu, self.tr("&Re-draw"), "R",
                         self.restart_calculation,
                         self.tr("Recalculate with the current settings"))
        self._add_action(run_menu, self.tr("&Stop"), "X",
                         self.stop_user_command,
                         self.tr("Stop the current calculation (Esc)"))
        run_menu.addSeparator()
        self._add_action(run_menu, self.tr("&Animate"), "A",
                         self.initialize_animation,
                         self.tr("Animate the selected parameters"))
        self.action_benchmark = self._add_action(
            run_menu, self.tr("&Benchmark"), "B", self.toggle_benchmark,
            self.tr("Show computation time after each run"), checkable=True)
        self.action_benchmark.setChecked(self._settings.benchmark)
        self.action_arrow_keys = self._add_action(
            run_menu, self.tr("&Arrow keys"), "K", self.toggle_arrow_keys,
            self.tr("Allow arrow keys to change parameters a and b"),
            checkable=True)

        # View -------------------------------------------------------------
        view_menu = bar.addMenu(self.tr("&View"))
        self._add_action(view_menu, self.tr("Pre&vious view"), "Ctrl+Z",
                         self.previous_view,
                         self.tr("Return to the previous zoom level"))
        self._add_action(view_menu, self.tr("&Reset view"), "F5",
                         self.reset_view,
                         self.tr("Restore the default zoom and pan"))
        self._add_action(view_menu, self.tr("&Zoom out"), "Z",
                         self.zoom_out,
                         self.tr("Show a much larger area"))
        self._add_action(view_menu, self.tr("&Axis scale\u2026"), "W",
                         self.open_axis_dialog,
                         self.tr("Set the visible x/y ranges"))
        view_menu.addSeparator()
        self.action_orbit = self._add_action(
            view_menu, self.tr("&Bifurcation map"), "O",
            self.toggle_orbit_mode,
            self.tr("Toggle bifurcation (orbit map) mode"), checkable=True)
        self.action_orbit.setChecked(self._settings.orbit_mode)
        self.action_full_screen = self._add_action(
            view_menu, self.tr("&Full-screen"), "F",
            self.toggle_full_screen,
            self.tr("Toggle full-screen mode (Esc exits)"), checkable=True)

        # Help -------------------------------------------------------------
        help_menu = bar.addMenu(self.tr("&Help"))
        self._add_action(help_menu, self.tr("&Help\u2026"), "F1",
                         self.open_help_dialog,
                         self.tr("Show the help document"))
        self._add_action(help_menu, self.tr("&About\u2026"), "",
                         self.on_about,
                         self.tr("About this application"))

    def _add_action(self, menu, text, shortcut, slot, tooltip,
                    checkable=False):
        action = QtGui.QAction(text, self)
        if shortcut:
            action.setShortcut(QtGui.QKeySequence(shortcut))
        action.setToolTip(tooltip)
        action.setStatusTip(tooltip)
        action.setCheckable(checkable)
        action.triggered.connect(slot)
        menu.addAction(action)
        return action

    # ------------------------------------------------------------------
    # Calculation lifecycle
    # ------------------------------------------------------------------
    def _build_calc_settings(self) -> dict:
        """Snapshot the current settings as a plain worker-settings dict."""
        s = self._settings
        widget = self.henon_widget
        d = s.to_dict()
        d["window_width"] = widget.window_width
        d["window_height"] = widget.window_height
        d["animation_running"] = self._animation_running

        # Resolve automatic orbit intervals before deriving the animation
        # frame limit; otherwise max_iter_anim uses a different interval
        # from the one used by the worker.
        if s.orbit_mode and s.iter_auto_mode_orbit:
            d["max_iter_orbit"], d["plot_interval_orbit"] = \
                core.auto_orbit_iterations(
                    widget.window_height, s.orbit_multiplier,
                    s.ytop, s.ybottom, s.orbit_coordinate)

        if self._animation_running:
            frames = core.animation_frame_count(
                s.hena_start, s.hena_stop, s.hena_increment, s.hena_anim,
                s.henb_start, s.henb_stop, s.henb_increment, s.henb_anim)
            d["max_iter_anim"] = frames * (
                d["plot_interval_orbit"] if s.orbit_mode
                else s.plot_interval_anim)
        else:
            d["max_iter_anim"] = s.plot_interval_anim

        if not s.orbit_mode and s.iter_auto_mode:
            d["max_iter"], d["plot_interval"] = core.auto_plot_settings(
                widget.window_width, widget.window_height, s.thread_count,
                s.xleft, s.xright, s.ytop, s.ybottom)
        elif s.plot_interval > s.max_iter > 0:
            d["plot_interval"] = s.max_iter

        return d

    def initialize_calculation(self):
        """Start (or restart) a calculation for the current settings."""
        if self._closing:
            return
        # A new run starts with a fresh image.  Animation frames are cleared
        # by the workers between frames, not by restarting this method.
        self.henon_widget.clear_representation()
        if (self.henon_widget.window_width <= 1 and
                self.henon_widget.window_height <= 1):
            # Widget not laid out yet; the debounced resize will trigger
            # the first calculation.
            return
        settings_dict = self._build_calc_settings()
        if self._controller is not None:
            # Restart: stop first, then launch with the new settings.
            self._pending_settings = settings_dict
            self.statusBar().showMessage(self.tr("Restarting calculation\u2026"))
            self._controller.stop()
        else:
            self._start_controller(settings_dict)

    def _start_controller(self, settings_dict: dict):
        if self._closing:
            return
        widget = self.henon_widget
        use_opencl = (bool(settings_dict.get("opencl_enabled")) and
                      calc_opencl.opencl_available())
        try:
            if use_opencl:
                self._calc_backend = "opencl"
                controller = calc_opencl.OpenCLCalcController(
                    settings_dict, widget.window_representation,
                    device_selection=settings_dict.get("device_selection"))
            else:
                self._calc_backend = "cpu"
                controller = calc_cpu.CpuCalcController(
                    settings_dict, widget.window_representation)
        except Exception as exc:  # noqa: BLE001 - never crash the GUI
            QtWidgets.QMessageBox.warning(
                self, self.tr("Calculation failed"), str(exc))
            return

        controller.screen_updated.connect(
            lambda c=controller: self._on_screen_updated(c))
        controller.calculation_finished.connect(
            lambda msg, c=controller: self._on_calculation_finished(msg, c))
        # The custom stopped signal is emitted just before run() returns.
        # Use QThread.finished for replacement so the preceding result signal
        # is delivered first and no new controller overlaps the old thread.
        controller.finished.connect(
            lambda c=controller: self._on_controller_stopped(c))
        controller.finished.connect(controller.deleteLater)
        self._controller = controller
        self._animation_running = bool(
            settings_dict.get("animation_running", self._animation_running))
        try:
            controller.start()
        except Exception as exc:  # noqa: BLE001 - report start failures
            self._controller = None
            self._pending_settings = None
            self._animation_running = False
            try:
                controller.shutdown()
            except Exception:  # noqa: BLE001 - best-effort cleanup
                pass
            controller.deleteLater()
            QtWidgets.QMessageBox.warning(
                self, self.tr("Calculation failed"), str(exc))

    @QtCore.pyqtSlot()
    def _on_screen_updated(self, controller=None):
        if self._closing:
            return
        if controller is not None and controller is not self._controller:
            return
        if self._pending_settings is not None:
            return
        self.henon_widget.refresh_pixmap(self._settings)

    def _on_calculation_finished(self, message: str, controller):
        if (self._closing or controller is not self._controller or
                self._pending_settings is not None):
            # A pending replacement owns the next run.  In particular, do
            # not let the old controller cancel a newly requested animation.
            return
        self._animation_running = False
        if not message:
            # Normal calculations use an empty result message.  Clear the
            # temporary progress text instead of leaving it in the status bar.
            self.statusBar().clearMessage()
            return
        if (self._calc_backend == "opencl" and
                "finished in" not in message and
                controller is self._controller):
            self.statusBar().showMessage(
                self.tr("OpenCL failed, falling back to CPU: ") + message,
                8000)
            self._settings.opencl_enabled = False
            self.initialize_calculation()
        else:
            self.statusBar().showMessage(message, 8000)

    def _on_controller_stopped(self, controller):
        if controller is not self._controller:
            return
        self._controller = None
        pending = self._pending_settings
        self._pending_settings = None
        if pending is not None and not self._closing:
            self._start_controller(pending)
        elif not self._closing:
            # A thread can finish without delivering its result signal (for
            # example after an abnormal exit); never leave animation latched.
            self._animation_running = False

    def stop_user_command(self):
        """Stop the running calculation and do not restart it."""
        self._pending_settings = None
        self._animation_running = False
        if self._controller is not None:
            self.statusBar().showMessage(self.tr("Stopping\u2026"))
            self._controller.stop()

    def restart_calculation(self):
        """Re-draw with fresh random initial conditions."""
        self.statusBar().showMessage(self.tr("Calculating\u2026"))
        self.initialize_calculation()

    def shutdown(self):
        """Deterministic shutdown: no orphaned workers or threads."""
        self._closing = True
        self._pending_settings = None
        self._animation_running = False
        controller = self._controller
        self._controller = None
        if controller is not None:
            try:
                controller.shutdown()
            except RuntimeError:
                pass

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Resize handling
    # ------------------------------------------------------------------
    @QtCore.pyqtSlot()
    def _on_resize_settled(self):
        changed = self.henon_widget.update_buffer_size(self._settings)
        if changed:
            self.henon_widget.clear_representation()
            self.statusBar().showMessage(self.tr("Calculating\u2026"))
        self.initialize_calculation()

    # ------------------------------------------------------------------
    # View navigation
    # ------------------------------------------------------------------
    def _apply_view(self, xleft, xright, ybottom, ytop, remember=True):
        # A view change is a new calculation, not a continuation of an
        # animation with different axis ranges.
        self._animation_running = False
        s = self._settings
        if remember and (s.xleft, s.xright, s.ybottom, s.ytop) != \
                (xleft, xright, ybottom, ytop):
            self._previous_views.append(
                (s.xleft, s.xright, s.ybottom, s.ytop))
        s.xleft, s.xright = xleft, xright
        s.ybottom, s.ytop = ybottom, ytop
        self.statusBar().showMessage(self.tr("Calculating\u2026"))
        self.henon_widget.clear_representation()
        self.initialize_calculation()

    def _initial_orbit_view(self):
        """Return the useful default view for the selected orbit axes.

        These are the ranges used by the legacy bifurcation-map mode.  The
        horizontal axis is a parameter, while the vertical axis is either x
        or y; keeping those choices independent avoids showing a parameter
        sweep with an unrelated attractor-coordinate range.
        """
        s = self._settings
        if s.orbit_parameter:
            xleft, xright = 0.9, 1.4       # parameter a
        else:
            xleft, xright = -0.3, 0.3      # parameter b
        if s.orbit_coordinate:
            ybottom, ytop = -0.4, 0.4      # y-coordinate
        else:
            ybottom, ytop = -1.5, 1.5      # x-coordinate
        return (xleft, xright, ybottom, ytop)

    def zoom_to_widget_rect(self, begin: QtCore.QPoint,
                            end: QtCore.QPoint):
        """Zoom into the rectangle selected on the widget (widget coords)."""
        w = max(1, self.henon_widget.geometry().width())
        h = max(1, self.henon_widget.geometry().height())
        s = self._settings
        fx0 = min(begin.x(), end.x()) / w
        fx1 = max(begin.x(), end.x()) / w
        fy0 = 1.0 - max(begin.y(), end.y()) / h  # widget y is top-down
        fy1 = 1.0 - min(begin.y(), end.y()) / h
        xleft = s.xleft + (s.xright - s.xleft) * fx0
        xright = s.xleft + (s.xright - s.xleft) * fx1
        ybottom = s.ybottom + (s.ytop - s.ybottom) * fy0
        ytop = s.ybottom + (s.ytop - s.ybottom) * fy1
        # Allow arbitrarily deep (but still representable) views.  Only
        # reject a degenerate selection; a fixed minimum span would make
        # the documented indefinite zoom stop working after a few levels.
        if not (xright > xleft and ytop > ybottom):
            return
        self._apply_view(xleft, xright, ybottom, ytop)

    def reset_view(self):
        self._previous_views.clear()
        if self._settings.orbit_mode:
            self._apply_view(*self._initial_orbit_view(), remember=False)
        else:
            self._apply_view(*DEFAULT_VIEW, remember=False)

    def zoom_out(self):
        s = self._settings
        if s.orbit_mode:
            self._apply_view(-2.0, 2.0, -10.0, 10.0)
        else:
            self._apply_view(-10.0, 10.0, -10.0, 10.0)

    def previous_view(self):
        if self._previous_views:
            self._apply_view(*self._previous_views.pop(), remember=False)
        else:
            self.statusBar().showMessage(self.tr("No previous view"), 3000)

    def toggle_orbit_mode(self, checked):
        s = self._settings
        s.orbit_mode = bool(checked)
        self.action_orbit.setChecked(s.orbit_mode)
        self._previous_views.clear()
        if s.orbit_mode:
            self._apply_view(*self._initial_orbit_view(), remember=False)
        else:
            self._apply_view(*DEFAULT_VIEW, remember=False)

    # ------------------------------------------------------------------
    # Toggles and keyboard
    # ------------------------------------------------------------------
    def toggle_benchmark(self, checked):
        self._settings.benchmark = bool(checked)
        self.action_benchmark.setChecked(checked)

    def toggle_arrow_keys(self, checked):
        self._enable_arrow_keys = bool(checked)
        self.action_arrow_keys.setChecked(checked)
        if checked:
            self.statusBar().showMessage(
                self.tr("Arrow keys: Up/Down change a (\u00b10.01), "
                        "Left/Right change b (\u00b10.01)"), 6000)

    def toggle_full_screen(self, checked):
        if checked:
            self._full_screen = True
            self.showFullScreen()
        else:
            self._full_screen = False
            self.showNormal()
        self.action_full_screen.setChecked(self._full_screen)

    def keyPressEvent(self, event):
        key = event.key()
        if key == QtCore.Qt.Key.Key_Escape:
            if self._full_screen:
                self.action_full_screen.setChecked(False)
                self.toggle_full_screen(False)
                return
            self.stop_user_command()
            return
        if (self._enable_arrow_keys and not self._arrow_key_locked and
                not self._animation_running):
            delta_map = {
                QtCore.Qt.Key.Key_Up: (0.01, 0.0),
                QtCore.Qt.Key.Key_Down: (-0.01, 0.0),
                QtCore.Qt.Key.Key_Right: (0.0, 0.01),
                QtCore.Qt.Key.Key_Left: (0.0, -0.01),
            }
            if key in delta_map:
                da, db = delta_map[key]
                s = self._settings
                s.hena = round(min(4.0, max(-4.0, s.hena + da)), 4)
                s.henb = round(min(2.0, max(-2.0, s.henb + db)), 4)
                self._arrow_key_locked = True
                QtCore.QTimer.singleShot(250, self._unlock_arrow_keys)
                self.statusBar().showMessage(
                    f"a = {s.hena}, b = {s.henb}", 1500)
                self.henon_widget.clear_representation()
                self.initialize_calculation()
                return
        super().keyPressEvent(event)

    @QtCore.pyqtSlot()
    def _unlock_arrow_keys(self):
        self._arrow_key_locked = False

    # ------------------------------------------------------------------
    # Animation
    # ------------------------------------------------------------------
    def initialize_animation(self):
        if self._closing:
            return
        s = self._settings
        if not s.hena_anim and not s.henb_anim:
            self.statusBar().showMessage(
                self.tr("No parameter selected for animation"), 3000)
            return
        if s.orbit_mode:
            # The swept parameter already varies across columns.  Animate
            # the other parameter, matching the legacy orbit behaviour.
            if s.orbit_parameter and s.hena_anim:
                QtWidgets.QMessageBox.warning(
                    self, self.tr("Invalid animation"),
                    self.tr("Parameter a is swept along the x-axis; animate "
                            "parameter b instead."))
                return
            if not s.orbit_parameter and s.henb_anim:
                QtWidgets.QMessageBox.warning(
                    self, self.tr("Invalid animation"),
                    self.tr("Parameter b is swept along the x-axis; animate "
                            "parameter a instead."))
                return
        self._animation_running = True
        self.statusBar().showMessage(self.tr("Animating\u2026"))
        self.henon_widget.clear_representation()
        self.initialize_calculation()

    # ------------------------------------------------------------------
    # Dialogs
    # ------------------------------------------------------------------
    def open_help_dialog(self):
        HelpDialog(self).exec()

    def on_about(self):
        QtWidgets.QMessageBox.about(
            self, self.tr("About"),
            self.tr("<h3>H\u00e9non browser</h3>"
                    "<p>Visualises the H\u00e9non attractor and "
                    "bifurcation maps.</p>"
                    "<p>PyQt6 / NumPy rebuild of the legacy PyQt5 "
                    "application.</p>"))

    def save_image(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, self.tr("Export image"), "henon.png",
            "PNG image (*.png)")
        if not path:
            return
        if self.henon_widget.save_image(self._settings, path):
            self.statusBar().showMessage(
                self.tr("Saved image to %s") % path, 5000)
        else:
            QtWidgets.QMessageBox.warning(
                self, self.tr("Export failed"),
                self.tr("Could not write the image file."))

    def open_axis_dialog(self):
        dialog = AxisScaleDialog(self._settings, self)
        if dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted and \
                dialog.result is not None:
            self._apply_view(*dialog.result)

    def open_settings_dialog(self):
        dialog = SettingsDialog(self._settings, self)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        new_settings = dialog.result
        if new_settings is None:
            return
        orbit_mode_changed = (new_settings.orbit_mode !=
                              self._settings.orbit_mode)
        orbit_selection_changed = (
            new_settings.orbit_mode and
            (new_settings.orbit_parameter != self._settings.orbit_parameter or
             new_settings.orbit_coordinate !=
             self._settings.orbit_coordinate))
        supersampling_changed = (new_settings.super_sampling !=
                                 self._settings.super_sampling)
        self._animation_running = False
        self._settings = new_settings
        self.action_benchmark.setChecked(self._settings.benchmark)
        self.action_orbit.setChecked(self._settings.orbit_mode)
        if orbit_mode_changed or orbit_selection_changed:
            self._previous_views.clear()
            if self._settings.orbit_mode:
                self._apply_view(*self._initial_orbit_view(),
                                 remember=False)
            else:
                self._apply_view(*DEFAULT_VIEW, remember=False)
            return
        if supersampling_changed:
            if self.henon_widget.update_buffer_size(self._settings):
                self.henon_widget.clear_representation()
        else:
            self.henon_widget.refresh_pixmap(self._settings)
        self.statusBar().showMessage(self.tr("Calculating\u2026"))
        self.initialize_calculation()

    def open_settings_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, self.tr("Open settings"), self._prev_dir_path,
            SETTINGS_FILTER)
        if not path:
            return
        self._prev_dir_path = os.path.dirname(path)
        try:
            loaded = load_settings_json(path)
        except Exception as exc:  # noqa: BLE001 - report any load failure
            QtWidgets.QMessageBox.warning(
                self, self.tr("Could not load settings"), str(exc))
            return
        self._animation_running = False
        self._settings = loaded
        self.action_benchmark.setChecked(loaded.benchmark)
        self.action_orbit.setChecked(loaded.orbit_mode)
        if loaded.opencl_enabled and not calc_opencl.opencl_available():
            loaded.opencl_enabled = False
        self._previous_views.clear()
        if self.henon_widget.update_buffer_size(self._settings):
            self.henon_widget.clear_representation()
        self.statusBar().showMessage(
            self.tr("Loaded settings from %s") % path, 5000)
        self.initialize_calculation()

    def save_settings_file(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, self.tr("Save settings"), self._prev_dir_path,
            SETTINGS_FILTER)
        if not path:
            return
        if not path.lower().endswith(".henon"):
            path += ".henon"
        self._prev_dir_path = os.path.dirname(path)
        try:
            save_settings_json(self._settings, path)
        except Exception as exc:  # noqa: BLE001 - report any save failure
            QtWidgets.QMessageBox.warning(
                self, self.tr("Could not save settings"), str(exc))
            return
        self.statusBar().showMessage(
            self.tr("Saved settings to %s") % path, 5000)

    def load_default_settings(self):
        self._animation_running = False
        self._settings = Settings()
        (self._settings.xleft, self._settings.xright,
         self._settings.ybottom, self._settings.ytop) = DEFAULT_VIEW
        self._previous_views.clear()
        self.action_benchmark.setChecked(False)
        self.action_orbit.setChecked(False)
        self._enable_arrow_keys = False
        self.action_arrow_keys.setChecked(False)
        self.henon_widget.update_buffer_size(self._settings)
        self.henon_widget.clear_representation()
        self.statusBar().showMessage(self.tr("Defaults restored"))
        self.initialize_calculation()