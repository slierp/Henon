# -*- coding: utf-8 -*-
"""Optional OpenCL calculation backend.

This module is import-safe without pyopencl installed: the ``pyopencl``
import happens lazily inside functions, and every failure (missing
module, no platforms, context creation, kernel build) is converted into a
:class:`OpenCLBackendError` with a human-readable message.  The GUI uses
this to fall back to the CPU backend cleanly.

The OpenCL path cannot be validated in environments without pyopencl or
an OpenCL device; only the no-OpenCL fallback path is covered by the
automated tests.
"""

from __future__ import annotations

import time

import numpy as np
from PyQt6 import QtCore

#: Normal attractor kernel.  int_params: [plot_interval, drop_iter,
#: height, width]; float_params: [a, b, xleft, ybottom, xratio, yratio].
KERNEL_NORMAL = """
__kernel void henon(__global double2 *q, __global uchar *pixels,
                    __global const uint *int_params,
                    __global const double *float_params)
{
    int gid = get_global_id(0);
    double x = q[gid].x;
    double y = q[gid].y;
    double xtemp;

    for (uint i = 0; i < int_params[1]; i++) { // drop initial iterations
        xtemp = x;
        x = 1 + y - float_params[0] * x * x;
        y = float_params[1] * xtemp;
    }
    if (!(fabs(x) < 100.0)) { // diverged
        q[gid].x = NAN;
        q[gid].y = NAN;
        return;
    }

    for (uint i = 0; i < int_params[0]; i++) {
        xtemp = x;
        x = 1 + y - float_params[0] * x * x;
        y = float_params[1] * xtemp;

        double fx = (x - float_params[2]) * float_params[4];
        double fy = (y - float_params[3]) * float_params[5];
        if (fx >= 0.0 && fx < (double)int_params[3] &&
            fy >= 0.0 && fy < (double)int_params[2]) {
            int xd = (int)fx;
            int yd = (int)fy;
            int location = (int_params[2] - 1 - yd) * int_params[3] + xd;
            pixels[location] = 1;
        }
        if (!(fabs(x) < 1e6)) { // diverged or overflowed
            q[gid].x = NAN;
            q[gid].y = NAN;
            return;
        }
    }

    q[gid].x = x;
    q[gid].y = y;
}
"""

#: Bifurcation-map kernel.  Each group of ``orbit_multiplier`` threads
#: samples one parameter column (``gid / orbit_multiplier``); the swept
#: parameter is derived from the column index, the other one is fixed by
#: the host (and animated by the host between frames).
#: int_params: [plot_interval, drop_iter, height, width, orbit_parameter,
#: orbit_coordinate, orbit_multiplier];
#: float_params: [a, b, xleft, ybottom, xratio, yratio].
KERNEL_ORBIT = """
__kernel void henon(__global double2 *q, __global uchar *pixels,
                    __global const uint *int_params,
                    __global const double *float_params)
{
    int gid = get_global_id(0);
    int mult = (int)int_params[6];
    int pos = gid / mult;

    double a = float_params[0];
    double b = float_params[1];
    if (int_params[4] > 0) { // swept parameter is a
        a = float_params[2] + pos / float_params[4];
    } else {                 // swept parameter is b
        b = float_params[2] + pos / float_params[4];
    }

    double x = q[gid].x;
    double y = q[gid].y;
    double xtemp;

    for (uint i = 0; i < int_params[1]; i++) { // drop initial iterations
        xtemp = x;
        x = 1 + y - a * x * x;
        y = b * xtemp;
    }
    if (!(fabs(x) < 100.0)) { // diverged
        q[gid].x = NAN;
        q[gid].y = NAN;
        return;
    }

    for (uint i = 0; i < int_params[0]; i++) {
        xtemp = x;
        x = 1 + y - a * x * x;
        y = b * xtemp;

        double coord = (int_params[5] > 0) ? y : x;
        double fy = (coord - float_params[3]) * float_params[5];
        if (fy >= 0.0 && fy < (double)int_params[2]) {
            int yd = (int)fy;
            int location = (int_params[2] - 1 - yd) * int_params[3] + pos;
            pixels[location] = 1;
        }
        if (!(fabs(x) < 1e6)) { // diverged or overflowed
            q[gid].x = NAN;
            q[gid].y = NAN;
            return;
        }
    }

    q[gid].x = x;
    q[gid].y = y;
}
"""


class OpenCLBackendError(Exception):
    """Raised with a human-readable message when OpenCL cannot be used."""


def opencl_available() -> bool:
    """Return True if the pyopencl module can be imported."""
    try:
        import pyopencl  # noqa: F401
        return True
    except ImportError:
        return False


def opencl_import_error() -> str:
    """Return why pyopencl is unavailable (empty string if it is)."""
    try:
        import pyopencl  # noqa: F401
        return ""
    except ImportError as exc:
        return str(exc)


def list_devices():
    """Return the list of ``(platform_name, device)`` pairs in stable order.

    Raises :class:`OpenCLBackendError` if pyopencl is missing or no
    platform/device can be enumerated.
    """
    try:
        import pyopencl as cl
    except ImportError as exc:
        raise OpenCLBackendError(
            f"pyopencl is not installed ({exc}).") from exc
    devices = []
    try:
        for platform in cl.get_platforms():
            for device in platform.get_devices():
                devices.append((platform.name, device))
    except Exception as exc:  # noqa: BLE001 - any driver-level failure
        raise OpenCLBackendError(
            f"OpenCL device enumeration failed: {exc}") from exc
    if not devices:
        raise OpenCLBackendError("No OpenCL platforms or devices found.")
    return devices


class OpenCLCalcController(QtCore.QThread):
    """Runs one calculation on OpenCL devices.

    Exposes the same signal interface as :class:`Henon.calc_cpu.
    CpuCalcController` so the main window can treat both backends
    identically.  All OpenCL failures are reported through
    ``calculation_finished`` instead of raising, letting the GUI fall
    back to the CPU backend with a clear message.
    """

    screen_updated = QtCore.pyqtSignal()
    calculation_finished = QtCore.pyqtSignal(str)
    stopped = QtCore.pyqtSignal()

    def __init__(self, settings: dict, window_representation,
                 device_selection=None, parent=None):
        super().__init__(parent)
        self._settings = settings
        self._buffer = window_representation
        self._device_selection = list(device_selection or [])
        self._stop_requested = False
        self._start_time = None
        self._finished_emitted = False
        self._stopped_emitted = False

    # ------------------------------------------------------------------
    @QtCore.pyqtSlot()
    def stop(self):
        self._stop_requested = True

    def shutdown(self):
        """Blocking shutdown for application close (bounded)."""
        self._stop_requested = True
        if self.isRunning():
            self.quit()
            if not self.wait(2000):
                self.terminate()
                self.wait(1000)

    def run(self):
        self._start_time = time.monotonic()
        try:
            self._run_calculation()
        except OpenCLBackendError as exc:
            self._emit_finished(str(exc))
            return
        except Exception as exc:  # noqa: BLE001 - report, never crash GUI
            self._emit_finished(f"Unexpected OpenCL error: {exc}")
            return
        elapsed = time.monotonic() - self._start_time
        if self._settings.get("benchmark"):
            self._emit_finished(f"Computation finished in {elapsed:.2f} "
                                "seconds")
        else:
            self._emit_finished("")

    def _emit_finished(self, message):
        if not self._finished_emitted:
            self._finished_emitted = True
            self.calculation_finished.emit(message)
        if not self._stopped_emitted:
            self._stopped_emitted = True
            self.stopped.emit()

    # ------------------------------------------------------------------
    def _run_calculation(self):
        try:
            import pyopencl as cl
        except ImportError as exc:
            raise OpenCLBackendError(
                f"pyopencl is not installed ({exc}).") from exc

        from Henon import core

        settings = self._settings
        width = settings["window_width"]
        height = settings["window_height"]
        animated = settings["animation_running"]
        orbit_mode = settings["orbit_mode"]

        # Device selection ------------------------------------------------
        devices = list_devices()
        if self._device_selection:
            chosen = []
            for index in self._device_selection:
                if 0 <= index < len(devices):
                    chosen.append(devices[index])
            if not chosen:
                raise OpenCLBackendError(
                    "The selected OpenCL devices are no longer available.")
        else:
            chosen = [devices[0]]
        platform_names = {name for name, _ in chosen}
        if len(platform_names) > 1:
            # Some drivers crash instead of returning an error when a context
            # mixes devices from different platforms.  Reject that selection
            # before entering native code so the GUI can fall back safely.
            raise OpenCLBackendError(
                "Selected OpenCL devices belong to different platforms; "
                "select devices from a single platform.")
        chosen_devices = [device for _, device in chosen]
        try:
            context = cl.Context(devices=chosen_devices)
            command_queue = cl.CommandQueue(context)
        except cl.Error as exc:
            raise OpenCLBackendError(
                f"OpenCL context creation failed: {exc}") from exc

        # Program build ----------------------------------------------------
        source = KERNEL_ORBIT if orbit_mode else KERNEL_NORMAL
        try:
            program = cl.Program(context, source).build()
            # Retrieve the kernel once, not once per animation frame.
            henon_kernel = program.henon
        except cl.Error as exc:
            raise OpenCLBackendError(
                f"OpenCL kernel build failed: {exc}") from exc

        # Parameters -------------------------------------------------------
        hena = settings["hena"]
        henb = settings["henb"]
        xleft, xright = settings["xleft"], settings["xright"]
        ybottom, ytop = settings["ybottom"], settings["ytop"]
        xratio = width / (xright - xleft)
        yratio = height / (ytop - ybottom)

        if animated:
            max_iter = settings["max_iter_anim"]
            if orbit_mode:
                plot_interval = settings["plot_interval_orbit"]
                # The kernel derives the swept parameter from each column;
                # initialize only the other parameter from its animation.
                if settings["orbit_parameter"]:
                    if settings["henb_anim"]:
                        henb = settings["henb_start"]
                elif settings["hena_anim"]:
                    hena = settings["hena_start"]
            else:
                plot_interval = settings["plot_interval_anim"]
                if settings["hena_anim"]:
                    hena = settings["hena_start"]
                if settings["henb_anim"]:
                    henb = settings["henb_start"]
        else:
            max_iter = (settings["max_iter_orbit"] if orbit_mode
                        else settings["max_iter"])
            plot_interval = (settings["plot_interval_orbit"] if orbit_mode
                             else settings["plot_interval"])

        # Work sizes and parameter buffers ---------------------------------
        rng = np.random.default_rng()
        if orbit_mode:
            n_threads = width * pow(2, settings["orbit_multiplier"])
            int_params = np.array(
                [plot_interval, settings["drop_iter"], height, width,
                 int(bool(settings["orbit_parameter"])),
                 int(bool(settings["orbit_coordinate"])),
                 pow(2, settings["orbit_multiplier"])], dtype=np.uint32)
        else:
            n_threads = pow(2, settings["global_work_size"])
            int_params = np.array(
                [plot_interval, settings["drop_iter"], height, width],
                dtype=np.uint32)
        float_params = np.array([hena, henb, xleft, ybottom,
                                 xratio, yratio], dtype=np.float64)

        additive = settings["initial_conditions_additive"]
        multiplier = settings["initial_conditions_multiplier"]
        xs = (((rng.random(n_threads) - 0.5) / 5.0) + additive) * multiplier
        ys = (((rng.random(n_threads) - 0.5) / 5.0) + additive) * multiplier
        queue = xs + 1j * ys  # complex128 maps to OpenCL double2

        scratch = np.zeros(width * height, dtype=np.uint8)
        mem_flags = cl.mem_flags
        int_params_buffer = cl.Buffer(
            context, mem_flags.READ_ONLY | mem_flags.COPY_HOST_PTR,
            hostbuf=int_params)
        float_params_buffer = cl.Buffer(
            context, mem_flags.READ_WRITE | mem_flags.COPY_HOST_PTR,
            hostbuf=float_params)
        queue_buffer = cl.Buffer(
            context, mem_flags.READ_WRITE | mem_flags.COPY_HOST_PTR,
            hostbuf=queue)
        array_buffer = cl.Buffer(
            context, mem_flags.READ_WRITE | mem_flags.COPY_HOST_PTR,
            hostbuf=scratch)

        buffer_2d = self._buffer
        scratch_2d = scratch.reshape(height, width)

        def reset_diverged_queue():
            """Replace NaN sentinels with fresh bounded starting points."""
            bad = ~np.isfinite(queue.real) | ~np.isfinite(queue.imag)
            if not bad.any():
                return
            orbit_factor = pow(2, settings["orbit_multiplier"])
            for index in np.flatnonzero(bad):
                a, b = hena, henb
                if orbit_mode:
                    # Match the swept parameter derived by the kernel for
                    # this work item's parameter column.
                    pos = int(index) // orbit_factor
                    if settings["orbit_parameter"]:
                        a = xleft + pos / xratio
                    else:
                        b = xleft + pos / xratio
                x, y = core.bounded_start(rng, a, b, additive, multiplier)
                queue[index] = complex(x, y)
            # PyOpenCL destination/source order: device buffer, host array.
            cl.enqueue_copy(command_queue, queue_buffer, queue).wait()

        iter_count = 0

        while not self._stop_requested:
            reset_diverged_queue()
            scratch.fill(0)
            # Clear the device allocation too.  The kernel only sets pixels;
            # without this host-to-device copy, old animation frames remain.
            # PyOpenCL uses enqueue_copy(queue, destination, source).
            cl.enqueue_copy(command_queue, array_buffer, scratch).wait()
            henon_kernel(command_queue, (n_threads,), None, queue_buffer,
                         array_buffer, int_params_buffer,
                         float_params_buffer)
            cl.enqueue_copy(command_queue, scratch, array_buffer).wait()
            # Keep the final orbit positions for the next frame.
            cl.enqueue_copy(command_queue, queue, queue_buffer).wait()

            if animated:
                np.copyto(buffer_2d, scratch_2d)   # replace frame
            else:
                np.maximum(buffer_2d, scratch_2d, out=buffer_2d)
            self.screen_updated.emit()

            iter_count += plot_interval
            if iter_count >= max_iter:
                break

            if animated:
                if orbit_mode:
                    # The swept parameter varies across columns; animate
                    # the other one.
                    if settings["orbit_parameter"]:
                        henb = core.next_animation_value(
                            henb, settings["henb_increment"],
                            settings["henb_start"], settings["henb_stop"])
                    else:
                        hena = core.next_animation_value(
                            hena, settings["hena_increment"],
                            settings["hena_start"], settings["hena_stop"])
                else:
                    if settings["hena_anim"]:
                        hena = core.next_animation_value(
                            hena, settings["hena_increment"],
                            settings["hena_start"], settings["hena_stop"])
                    if settings["henb_anim"]:
                        henb = core.next_animation_value(
                            henb, settings["henb_increment"],
                            settings["henb_start"], settings["henb_stop"])
                float_params[:] = [hena, henb, xleft, ybottom,
                                   xratio, yratio]
                cl.enqueue_copy(command_queue, float_params_buffer,
                                float_params).wait()

                delay_s = settings["animation_delay"] / 1000.0
                if delay_s > 0.0:
                    end = time.monotonic() + delay_s
                    while (not self._stop_requested and
                           time.monotonic() < end):
                        time.sleep(0.01)