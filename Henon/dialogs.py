# -*- coding: utf-8 -*-
"""Application dialogs: settings, axis scale and help.

All dialogs follow transactional semantics: they edit a *copy* of the
current settings and only hand the result to the caller when OK is
accepted with valid values.  Cancel and Escape discard every edit.
"""

from __future__ import annotations

import math
from multiprocessing import cpu_count

from PyQt6 import QtCore, QtGui, QtWidgets

from Henon import calc_opencl
from Henon.settings import (COLOR_OPTIONS, SUPER_SAMPLING_OPTIONS, Settings,
                            validate)

HELP_TEXT = """
<html>
<head>
<meta http-equiv="Content-Type" content="text/html; charset=utf-8">
</head>
<body>
<h1>H&eacute;non map browser</h1>
<a href="#keyboard">Keyboard shortcuts</a><br>
<a href="#settings">Settings window</a><br>
<a href="#bifurcation">Bifurcation map</a><br>
<a href="#animations">Animations</a>

<p>This program explores the H&eacute;non map, which is defined by:</p>

<code>x<sub>n+1</sub> = 1 + y<sub>n</sub> - a * x<sub>n</sub><sup>2</sup></code><br>
<code>y<sub>n+1</sub> = b * x<sub>n</sub></code><br>

<p>Starting from initial conditions (x<sub>0</sub>, y<sub>0</sub>) and
parameters (a, b) the map tells you what the system (x, y) will look like
for any value of n. More information is available on
<a href="https://en.wikipedia.org/wiki/H%C3%A9non_map">wikipedia</a>.</p>

<p>After start-up the program calculates one or more orbits in the basin
of the H&eacute;non attractor and displays the resulting strange attractor
(a = 1.4, b = 0.3). The calculation stops automatically when the maximum
iteration limit has been reached, which depends on window size, area size
and the number of CPU threads available.</p>

<p>You can zoom into the attractor by selecting an area with the left
mouse button. Press Ctrl+Z or right-click to go back to the previous
view. Press F5 to reset the view to its default scale. When zooming in
the program automatically increases the iteration limit. Zooming can be
done indefinitely but calculation time grows sharply with the zoom
factor.</p>

<p><h2><a name="keyboard">Keyboard shortcuts</a></h2></p>

- Press <b>F</b> to toggle full-screen mode (Escape also exits it)<br>
- Press <b>Escape</b> or <b>X</b> to stop the current calculation<br>
- Press <b>R</b> to re-draw with the current settings<br>
- Press <b>S</b> to change settings such as the H&eacute;non parameters<br>
- Press <b>W</b> to set the scale of the x- and y-axis<br>
- Press <b>O</b> to toggle bifurcation map mode<br>
- Press <b>A</b> to start the parameter animation<br>
- Press <b>B</b> to toggle benchmark mode<br>
- Press <b>K</b> to enable/disable arrow-key parameter control<br>
- Press <b>Z</b> to zoom out, <b>F5</b> to reset the view<br>
- Press <b>Ctrl+Z</b> to return to the previous view<br>

<p><h2><a name="settings">Settings window</a></h2></p>

<p><b>General</b><br>
Parameters a and b are straightforward, but some values may not yield a
stable attractor, so the screen may remain empty. Iteration limits are
computed automatically by default; you can disable auto-mode and set your
own values. Supersampling increases image quality by rendering 2-8x more
pixels per axis at the cost of calculation time.</p>

<p><b>Bifurcation map</b><br>
In bifurcation map mode the horizontal axis represents a parameter (a or
b) and the vertical axis a coordinate (x or y). Choose which to sweep and
set iteration limits for each parameter column.</p>

<p><b>Animation</b><br>
Define start, stop and increment values for parameters a and b and select
which one(s) to animate. The animation runs through the parameter range
frame by frame; the delay between frames is configurable.</p>

<p><b>Calculation</b><br>
Each worker thread starts from a random point near the origin and drops a
number of initial iterations before drawing. Worker count defaults to the
number of CPU cores. An optional OpenCL backend can use CPU/GPU devices
when the pyopencl module and an OpenCL driver are available; otherwise the
program falls back to the CPU backend automatically.</p>

<p><h2><a name="bifurcation">Bifurcation map</a></h2></p>

<p>The bifurcation map is especially suited for showing period doublings
and the appearance and disappearance of chaotic behaviour. It is possible
to zoom into the image by selecting an area with the mouse.</p>

<p><h2><a name="animations">Animations</a></h2></p>

<p>The default animation of parameter b starts with a stable point that
doubles its period a few times before growing into the H&eacute;non
attractor. The animation of parameter a shows similar behaviour plus
sudden disappearances of the attractor (e.g. near a = 1.2).</p>

</body>
</html>
"""


class HelpDialog(QtWidgets.QDialog):
    """Help document browser."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Help"))
        layout = QtWidgets.QVBoxLayout(self)

        browser = QtWidgets.QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(HELP_TEXT)
        layout.addWidget(browser)

        button_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setMinimumHeight(576)
        self.setMinimumWidth(760)
        layout.activate()

class SettingsDialog(QtWidgets.QDialog):
    """Tabbed settings dialog with transactional (OK-only) application.

    Edits are made to an internal copy of the settings; :attr:`result`
    holds the validated copy after a successful accept.  Cancel and
    Escape leave the original settings untouched.
    """

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Settings"))
        self.result: Settings | None = None
        self._settings = settings.copy()

        layout = QtWidgets.QVBoxLayout(self)
        tabs = QtWidgets.QTabWidget()
        tabs.addTab(self._build_general_tab(), self.tr("General"))
        tabs.addTab(self._build_orbit_tab(), self.tr("Bifurcation map"))
        tabs.addTab(self._build_animation_tab(), self.tr("Animation"))
        tabs.addTab(self._build_calculation_tab(), self.tr("Calculation"))
        layout.addWidget(tabs)

        button_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(self._on_accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setMinimumWidth(560)
        layout.activate()

    # ------------------------------------------------------------------
    # Widget helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _double_spin(value, low, high, step=0.01, decimals=4):
        spin = QtWidgets.QDoubleSpinBox()
        spin.setDecimals(decimals)
        spin.setRange(low, high)
        spin.setSingleStep(step)
        spin.setValue(value)
        return spin

    @staticmethod
    def _int_spin(value, low, high, step=1):
        spin = QtWidgets.QSpinBox()
        spin.setRange(low, max(low, high))
        spin.setSingleStep(step)
        # Clamp the incoming value into the allowed range so an existing
        # (possibly out-of-range) setting never makes the dialog invalid.
        spin.setValue(min(max(int(value), low), max(low, high)))
        return spin

    @staticmethod
    def _row(form, label_text, widget, tooltip=""):
        form.addRow(label_text, widget)
        if tooltip:
            widget.setToolTip(tooltip)

    # ------------------------------------------------------------------
    # General tab
    # ------------------------------------------------------------------
    def _build_general_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        s = self._settings

        group_params = QtWidgets.QGroupBox(self.tr("H\u00e9non parameters"))
        form = QtWidgets.QFormLayout(group_params)
        self.spin_hena = self._double_spin(s.hena, -4.0, 4.0)
        self.spin_henb = self._double_spin(s.henb, -2.0, 2.0)
        self._row(form, self.tr("Parameter 'a'"), self.spin_hena,
                  self.tr("Henon parameter a in "
                          "x[n+1] = 1 + y[n] - a*x[n]^2"))
        self._row(form, self.tr("Parameter 'b'"), self.spin_henb,
                  self.tr("Henon parameter b in y[n+1] = b*x[n]"))
        layout.addWidget(group_params)

        group_iter = QtWidgets.QGroupBox(self.tr("Iterations"))
        form = QtWidgets.QFormLayout(group_iter)
        self.check_iter_auto = QtWidgets.QCheckBox()
        self.check_iter_auto.setChecked(s.iter_auto_mode)
        self.spin_max_iter = self._int_spin(s.max_iter, 1, 999999999, 1000)
        self.spin_plot_interval = self._int_spin(s.plot_interval, 1,
                                                 999999999, 1000)

        def toggle_iter_auto(on):
            self.spin_max_iter.setEnabled(not on)
            self.spin_plot_interval.setEnabled(not on)

        toggle_iter_auto(s.iter_auto_mode)
        self.check_iter_auto.toggled.connect(toggle_iter_auto)
        self._row(form, self.tr("Automatic iteration limits"),
                  self.check_iter_auto,
                  self.tr("Compute iteration limits from window size, "
                          "zoom level and worker count"))
        self._row(form, self.tr("Max iterations per worker"),
                  self.spin_max_iter)
        self._row(form, self.tr("Plot interval per worker"),
                  self.spin_plot_interval,
                  self.tr("Iterations between screen updates"))
        layout.addWidget(group_iter)

        group_appear = QtWidgets.QGroupBox(self.tr("Appearance"))
        form = QtWidgets.QFormLayout(group_appear)
        self.combo_color = QtWidgets.QComboBox()
        self.combo_color.addItems(COLOR_OPTIONS)
        self.combo_color.setCurrentIndex(s.color)
        self.combo_sampling = QtWidgets.QComboBox()
        self.combo_sampling.addItems(SUPER_SAMPLING_OPTIONS)
        self.combo_sampling.setCurrentIndex(s.super_sampling)
        self.check_enlarge_rare_pixels = QtWidgets.QCheckBox()
        self.check_enlarge_rare_pixels.setChecked(s.enlarge_rare_pixels)
        self._row(form, self.tr("Pixel colour"), self.combo_color)
        self._row(form, self.tr("Supersampling"), self.combo_sampling,
                  self.tr("Render 2-8x more pixels per axis for a sharper "
                          "image at higher calculation cost"))
        self._row(form, self.tr("Enlarge rare pixels"),
                  self.check_enlarge_rare_pixels,
                  self.tr("Add neighbouring pixels when an orbit produces "
                          "only a few visible points"))
        layout.addWidget(group_appear)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Bifurcation map tab
    # ------------------------------------------------------------------
    def _build_orbit_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        s = self._settings

        group_param = QtWidgets.QGroupBox(
            self.tr("Parameter swept along the x-axis"))
        vbox = QtWidgets.QVBoxLayout(group_param)
        self.radio_param_a = QtWidgets.QRadioButton(self.tr("Parameter 'a'"))
        self.radio_param_b = QtWidgets.QRadioButton(self.tr("Parameter 'b'"))
        self.radio_param_a.setChecked(s.orbit_parameter)
        self.radio_param_b.setChecked(not s.orbit_parameter)
        vbox.addWidget(self.radio_param_a)
        vbox.addWidget(self.radio_param_b)
        layout.addWidget(group_param)

        group_coord = QtWidgets.QGroupBox(
            self.tr("Coordinate plotted on the y-axis"))
        vbox = QtWidgets.QVBoxLayout(group_coord)
        self.radio_coord_x = QtWidgets.QRadioButton(self.tr("x-coordinate"))
        self.radio_coord_y = QtWidgets.QRadioButton(self.tr("y-coordinate"))
        self.radio_coord_x.setChecked(not s.orbit_coordinate)
        self.radio_coord_y.setChecked(s.orbit_coordinate)
        vbox.addWidget(self.radio_coord_x)
        vbox.addWidget(self.radio_coord_y)
        layout.addWidget(group_coord)

        group_iter = QtWidgets.QGroupBox(self.tr("Iterations"))
        form = QtWidgets.QFormLayout(group_iter)
        self.check_orbit_auto = QtWidgets.QCheckBox()
        self.check_orbit_auto.setChecked(s.iter_auto_mode_orbit)
        self.spin_max_iter_orbit = self._int_spin(s.max_iter_orbit, 1,
                                                  99999, 100)
        self.spin_plot_interval_orbit = self._int_spin(
            s.plot_interval_orbit, 1, 99999, 100)

        def toggle_orbit_auto(on):
            self.spin_max_iter_orbit.setEnabled(not on)
            self.spin_plot_interval_orbit.setEnabled(not on)

        toggle_orbit_auto(s.iter_auto_mode_orbit)
        self.check_orbit_auto.toggled.connect(toggle_orbit_auto)
        self._row(form, self.tr("Automatic iteration limits"),
                  self.check_orbit_auto)
        self._row(form, self.tr("Max iterations per column"),
                  self.spin_max_iter_orbit,
                  self.tr("Iterations per parameter column along the "
                          "screen width"))
        self._row(form, self.tr("Plot interval per column"),
                  self.spin_plot_interval_orbit)
        layout.addWidget(group_iter)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Animation tab
    # ------------------------------------------------------------------
    def _build_animation_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        s = self._settings

        grid = QtWidgets.QGridLayout()
        self.spin_a_start = self._double_spin(s.hena_start, -4.0, 4.0)
        self.spin_a_stop = self._double_spin(s.hena_stop, -4.0, 4.0)
        self.spin_a_inc = self._double_spin(s.hena_increment, 0.0001, 0.5,
                                            0.0001)
        self.check_a_anim = QtWidgets.QCheckBox()
        self.check_a_anim.setChecked(s.hena_anim)
        self.spin_b_start = self._double_spin(s.henb_start, -2.0, 2.0)
        self.spin_b_stop = self._double_spin(s.henb_stop, -2.0, 2.0)
        self.spin_b_inc = self._double_spin(s.henb_increment, 0.0001, 0.5,
                                            0.0001)
        self.check_b_anim = QtWidgets.QCheckBox()
        self.check_b_anim.setChecked(s.henb_anim)

        headers = (self.tr("Parameter"), self.tr("Start"), self.tr("Stop"),
                   self.tr("Increment"), self.tr("Animate"))
        for col, text in enumerate(headers):
            label = QtWidgets.QLabel(text)
            label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(label, 0, col)
        grid.addWidget(QtWidgets.QLabel(self.tr("'a'")), 1, 0)
        grid.addWidget(self.spin_a_start, 1, 1)
        grid.addWidget(self.spin_a_stop, 1, 2)
        grid.addWidget(self.spin_a_inc, 1, 3)
        grid.addWidget(self.check_a_anim, 1, 4)
        grid.addWidget(QtWidgets.QLabel(self.tr("'b'")), 2, 0)
        grid.addWidget(self.spin_b_start, 2, 1)
        grid.addWidget(self.spin_b_stop, 2, 2)
        grid.addWidget(self.spin_b_inc, 2, 3)
        grid.addWidget(self.check_b_anim, 2, 4)
        grid.setColumnStretch(0, 1)
        layout.addLayout(grid)

        group_frame = QtWidgets.QGroupBox(self.tr("Frame settings"))
        form = QtWidgets.QFormLayout(group_frame)
        self.spin_plot_interval_anim = self._int_spin(s.plot_interval_anim,
                                                      1, 99999, 1000)
        self.spin_anim_delay = self._int_spin(s.animation_delay, 0, 999, 10)
        self._row(form, self.tr("Iterations per frame"),
                  self.spin_plot_interval_anim,
                  self.tr("Iterations calculated for each animation frame"))
        self._row(form, self.tr("Minimum delay between frames [ms]"),
                  self.spin_anim_delay)
        layout.addWidget(group_frame)

        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Calculation tab
    # ------------------------------------------------------------------
    def _build_calculation_tab(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        s = self._settings

        group_init = QtWidgets.QGroupBox(self.tr("Initial conditions"))
        form = QtWidgets.QFormLayout(group_init)
        self.spin_drop_iter = self._int_spin(s.drop_iter, 0, 99999, 100)
        self.spin_ic_additive = self._double_spin(
            s.initial_conditions_additive, -1.0, 1.0, 0.1, 1)
        self.spin_ic_multiplier = self._double_spin(
            s.initial_conditions_multiplier, 0.0, 10.0, 0.1, 1)
        self._row(form, self.tr("Drop iterations"), self.spin_drop_iter,
                  self.tr("Iterations discarded before drawing begins"))
        self._row(form, self.tr("Initial-condition additive"),
                  self.spin_ic_additive,
                  self.tr("Offset added to the random start (n + r), "
                          "r in (-0.1, 0.1)"))
        self._row(form, self.tr("Initial-condition multiplier"),
                  self.spin_ic_multiplier,
                  self.tr("Multiplier applied to the random start"))
        layout.addWidget(group_init)

        group_threads = QtWidgets.QGroupBox(self.tr("Multithreading"))
        form = QtWidgets.QFormLayout(group_threads)
        self.spin_thread_count = self._int_spin(s.thread_count, 1,
                                                cpu_count(), 1)
        self._row(form, self.tr("Worker count"), self.spin_thread_count,
                  self.tr("Number of parallel CPU calculation workers"))
        layout.addWidget(group_threads)

        # OpenCL section (optional backend) ------------------------------
        group_opencl = QtWidgets.QGroupBox(self.tr("OpenCL (optional)"))
        form = QtWidgets.QFormLayout(group_opencl)
        self.check_opencl = QtWidgets.QCheckBox(self.tr("Enable OpenCL"))
        self.check_opencl.setChecked(s.opencl_enabled)
        self.spin_global_work_size = self._int_spin(s.global_work_size,
                                                    0, 16)
        self.spin_orbit_multiplier = self._int_spin(s.orbit_multiplier,
                                                    0, 16)
        self._row(form, self.tr("Enable OpenCL backend"), self.check_opencl,
                  self.tr("Use OpenCL devices instead of CPU workers"))
        self._row(form, self.tr("Global work size (2^n)"),
                  self.spin_global_work_size,
                  self.tr("Number of OpenCL work items for the attractor "
                          "view"))
        self._row(form, self.tr("Bifurcation map work size (2^n)"),
                  self.spin_orbit_multiplier,
                  self.tr("Extra OpenCL sampling per parameter column"))

        self._device_checks: list[QtWidgets.QCheckBox] = []
        available = calc_opencl.opencl_available()
        devices = []
        if available:
            try:
                devices = calc_opencl.list_devices()
                devices_error = ""
            except calc_opencl.OpenCLBackendError as exc:
                devices_error = str(exc)
        else:
            devices_error = self.tr(
                "pyopencl is not installed; the CPU backend is used "
                "instead.")

        if devices:
            for index, (platform_name, device) in enumerate(devices):
                check = QtWidgets.QCheckBox(
                    f"{device.name}  [{platform_name}]")
                check.setChecked(index in s.device_selection)
                self._device_checks.append(check)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            inner = QtWidgets.QWidget()
            vbox = QtWidgets.QVBoxLayout(inner)
            for check in self._device_checks:
                vbox.addWidget(check)
            vbox.addStretch(1)
            scroll.setWidget(inner)
            scroll.setMinimumHeight(120)
            form.addRow(scroll)
        else:
            label = QtWidgets.QLabel(devices_error or
                                     self.tr("No OpenCL devices found."))
            label.setWordWrap(True)
            form.addRow(label)

        if not devices:
            self.check_opencl.setEnabled(False)
            self.check_opencl.setChecked(False)
            self.spin_global_work_size.setEnabled(False)
            self.spin_orbit_multiplier.setEnabled(False)

        layout.addWidget(group_opencl)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Accept / validate
    # ------------------------------------------------------------------
    def _on_accept(self):
        s = self._settings
        s.hena = self.spin_hena.value()
        s.henb = self.spin_henb.value()
        s.iter_auto_mode = self.check_iter_auto.isChecked()
        s.max_iter = self.spin_max_iter.value()
        s.plot_interval = self.spin_plot_interval.value()
        s.color = self.combo_color.currentIndex()
        s.super_sampling = self.combo_sampling.currentIndex()
        s.enlarge_rare_pixels = self.check_enlarge_rare_pixels.isChecked()

        s.orbit_parameter = self.radio_param_a.isChecked()
        s.orbit_coordinate = self.radio_coord_y.isChecked()
        s.iter_auto_mode_orbit = self.check_orbit_auto.isChecked()
        s.max_iter_orbit = self.spin_max_iter_orbit.value()
        s.plot_interval_orbit = self.spin_plot_interval_orbit.value()

        s.hena_start = self.spin_a_start.value()
        s.hena_stop = self.spin_a_stop.value()
        s.hena_increment = self.spin_a_inc.value()
        s.hena_anim = self.check_a_anim.isChecked()
        s.henb_start = self.spin_b_start.value()
        s.henb_stop = self.spin_b_stop.value()
        s.henb_increment = self.spin_b_inc.value()
        s.henb_anim = self.check_b_anim.isChecked()
        s.plot_interval_anim = self.spin_plot_interval_anim.value()
        s.animation_delay = self.spin_anim_delay.value()

        s.drop_iter = self.spin_drop_iter.value()
        s.initial_conditions_additive = self.spin_ic_additive.value()
        s.initial_conditions_multiplier = self.spin_ic_multiplier.value()
        s.thread_count = self.spin_thread_count.value()

        s.opencl_enabled = bool(self.check_opencl.isChecked() and
                                self.check_opencl.isEnabled())
        s.global_work_size = self.spin_global_work_size.value()
        s.orbit_multiplier = self.spin_orbit_multiplier.value()
        s.device_selection = [i for i, check in
                              enumerate(self._device_checks)
                              if check.isChecked()]

        errors = validate(s)
        if errors:
            QtWidgets.QMessageBox.warning(
                self, self.tr("Invalid settings"),
                self.tr("Please correct the following problems:\n\n") +
                "\n".join(errors))
            return

        self.result = s
        self.accept()

class AxisScaleDialog(QtWidgets.QDialog):
    """Dialog for the visible x/y axis ranges (transactional).

    The spin-box limits adapt to the current mode: in bifurcation map
    mode the horizontal axis is a parameter with a smaller range.
    Axis ordering is validated on accept; the caller receives the new
    values through :attr:`result`.
    """

    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(self.tr("Axis scale"))
        self.result: tuple | None = None
        s = settings

        if not s.orbit_mode:
            x_low, x_high = -10.0, 10.0
            x_left_label = self.tr("Lowest x value on the x-axis")
            x_right_label = self.tr("Highest x value on the x-axis")
        elif s.orbit_parameter:
            x_low, x_high = -4.0, 4.0
            x_left_label = self.tr("Lowest 'a' value on the x-axis")
            x_right_label = self.tr("Highest 'a' value on the x-axis")
        else:
            x_low, x_high = -2.0, 2.0
            x_left_label = self.tr("Lowest 'b' value on the x-axis")
            x_right_label = self.tr("Highest 'b' value on the x-axis")

        if s.orbit_coordinate:
            y_top_label = self.tr("Highest y value on the y-axis")
            y_bottom_label = self.tr("Lowest y value on the y-axis")
        else:
            y_top_label = self.tr("Highest x value on the y-axis")
            y_bottom_label = self.tr("Lowest x value on the y-axis")

        # Keep the useful mode-specific defaults, but do not silently clamp
        # a valid view that is already deeper than those defaults.
        x_low = max(-100.0, min(x_low, s.xleft, s.xright))
        x_high = min(100.0, max(x_high, s.xleft, s.xright))
        y_low = max(-100.0, min(-10.0, s.ybottom, s.ytop))
        y_high = min(100.0, max(10.0, s.ybottom, s.ytop))

        # Preserve narrow views instead of rounding both endpoints to the
        # same four-decimal value.  Normal views keep the compact display.
        spans = [abs(s.xright - s.xleft), abs(s.ytop - s.ybottom)]
        positive_spans = [span for span in spans if span > 0.0]
        decimals = 4
        if (positive_spans and math.isfinite(min(positive_spans)) and
                min(positive_spans) < 1e-4):
            smallest = min(positive_spans)
            decimals = max(5, min(15, 4 + int(math.ceil(
                -math.log10(smallest)))))
        form = QtWidgets.QFormLayout()
        self.spin_xleft = self._double_spin(
            s.xleft, x_low, x_high, decimals=decimals)
        self.spin_xright = self._double_spin(
            s.xright, x_low, x_high, decimals=decimals)
        self.spin_ybottom = self._double_spin(
            s.ybottom, y_low, y_high, decimals=decimals)
        self.spin_ytop = self._double_spin(
            s.ytop, y_low, y_high, decimals=decimals)
        form.addRow(x_left_label, self.spin_xleft)
        form.addRow(x_right_label, self.spin_xright)
        form.addRow(y_bottom_label, self.spin_ybottom)
        form.addRow(y_top_label, self.spin_ytop)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(form)
        button_box = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok |
            QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(self._on_accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)
        self.setMinimumWidth(420)
        layout.activate()

    @staticmethod
    def _double_spin(value, low, high, decimals=4):
        spin = QtWidgets.QDoubleSpinBox()
        spin.setDecimals(decimals)
        spin.setRange(low, high)
        spin.setSingleStep(0.01)
        spin.setValue(value)
        return spin

    def _on_accept(self):
        xleft = self.spin_xleft.value()
        xright = self.spin_xright.value()
        ybottom = self.spin_ybottom.value()
        ytop = self.spin_ytop.value()
        errors = []
        if xleft >= xright:
            errors.append(self.tr("The left x bound must be smaller than "
                                  "the right x bound."))
        if ybottom >= ytop:
            errors.append(self.tr("The bottom y bound must be smaller "
                                  "than the top y bound."))
        if errors:
            QtWidgets.QMessageBox.warning(
                self, self.tr("Invalid axis scale"), "\n".join(errors))
            return
        self.result = (xleft, xright, ybottom, ytop)
        self.accept()