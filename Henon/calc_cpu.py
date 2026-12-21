# -*- coding: utf-8 -*-
"""CPU calculation backend using multiprocessing workers.

The legacy design used busy-wait loops, unsynchronised shared flags and
never joined its worker processes.  This implementation replaces those with:

* a single stop :class:`multiprocessing.Event` checked by every worker;
* explicit merge locking around writes to the shared pixel buffer;
* ``mp.Barrier`` hand-shakes for animation frames instead of sleep polling;
* bounded shutdown (stop -> join -> terminate) so no orphan workers remain.

All worker functions are module-level so they can be pickled for the
Windows *spawn* start method.
"""

from __future__ import annotations

import ctypes
import multiprocessing as mp
import threading
import time

import numpy as np
from PyQt6 import QtCore

from Henon import core

#: Milliseconds between controller polls of the shared frame counter.
POLL_MS = 25

#: Grace period before terminating stubborn workers during shutdown.
JOIN_TIMEOUT_S = 1.0

#: Timeout for barrier waits inside workers (protects against a crashed
#: peer process causing a permanent deadlock).
BARRIER_TIMEOUT_S = 120.0


def make_shared(width: int, height: int, thread_count: int,
                animated: bool):
    """Create the shared state tuple passed to every worker process.

    Returns ``(pixels, frames, stop_flags, stop_event, lock, barrier)``
    where ``pixels`` is a ``width*height`` byte array (0/1 per pixel),
    ``frames`` counts completed merge operations, ``stop_flags`` records
    worker completion and ``barrier`` synchronises animation frames.
    """
    pixels = mp.Array(ctypes.c_uint8, max(1, width * height))
    frames = mp.Value(ctypes.c_int64, 0)
    stop_flags = mp.Array(ctypes.c_int32, thread_count)
    stop_event = mp.Event()
    lock = mp.Lock()
    barrier = mp.Barrier(thread_count) if animated else None
    return pixels, frames, stop_flags, stop_event, lock, barrier


def _pixels_view(pixels):
    """Return a writable NumPy view of the shared pixel array."""
    return np.frombuffer(pixels.get_obj(), dtype=np.uint8)


def _merge(pixels, frames, local, lock):
    """OR the local pixel buffer into the shared buffer under the lock."""
    with lock:
        view = _pixels_view(pixels)
        view[local == 1] = 1
        frames.value += 1
    local.fill(0)


def _bounded_start(rng, a, b, settings):
    return core.bounded_start(rng, a, b,
                              settings["initial_conditions_additive"],
                              settings["initial_conditions_multiplier"])


def _diverged(x):
    # The strict comparison also catches NaN, which ordinary < / > checks
    # would otherwise let through every iteration.
    return not (-core.DIVERGENCE_LIMIT < x < core.DIVERGENCE_LIMIT)


def _worker_entry(worker_func, run_number, settings, shared):
    """Run a worker and always publish its completion/failure state."""
    stop_flags, stop_event = shared[2], shared[3]
    try:
        worker_func(run_number, settings, shared)
    except Exception:  # noqa: BLE001 - a worker failure must not hang peers
        stop_flags[run_number] = -1
        stop_event.set()
    finally:
        if stop_flags[run_number] == 0:
            stop_flags[run_number] = 1


def cpu_worker_normal(run_number: int, settings: dict, shared) -> None:
    """Worker body for the standard attractor view.

    Iterates orbits from random initial conditions and marks visited
    pixels.  In animation mode each frame is computed by all workers,
    cleared once by worker 0 and merged under a barrier hand-shake.
    """
    pixels, frames, stop_flags, stop_event, lock, barrier = shared
    width = settings["window_width"]
    height = settings["window_height"]
    xleft, xright = settings["xleft"], settings["xright"]
    ybottom, ytop = settings["ybottom"], settings["ytop"]
    hena = settings["hena"]
    henb = settings["henb"]
    drop_iter = settings["drop_iter"]
    plot_interval = settings["plot_interval"]
    max_iter = settings["max_iter"]
    animated = settings["animation_running"]

    if animated:
        plot_interval = settings["plot_interval_anim"]
        max_iter = settings["max_iter_anim"]
        if settings["hena_anim"]:
            hena = settings["hena_start"]
        if settings["henb_anim"]:
            henb = settings["henb_start"]
        if settings["hena_stop"] < settings["hena_start"]:
            settings = dict(settings,
                            hena_increment=-settings["hena_increment"])
        if settings["henb_stop"] < settings["henb_start"]:
            settings = dict(settings,
                            henb_increment=-settings["henb_increment"])

    xratio = width / (xright - xleft)
    yratio = height / (ytop - ybottom)
    local = np.zeros(width * height, dtype=np.uint8)
    rng = np.random.default_rng()

    def run_chunk(x, y, iterations):
        """Iterate and mark pixels; returns (x, y) after the chunk."""
        for _ in range(iterations):
            x, y = 1.0 + y - hena * x * x, henb * x
            # Float comparisons are safe for inf/nan: out-of-view samples
            # are simply never converted to integer pixel coordinates.
            fx = (x - xleft) * xratio
            fy = (y - ybottom) * yratio
            if 0.0 <= fx < width and 0.0 <= fy < height:
                local[(height - 1 - int(fy)) * width + int(fx)] = 1
            if _diverged(x):
                break
        return x, y

    x, y = _bounded_start(rng, hena, henb, settings)
    if _diverged(x):
        x, y = _bounded_start(rng, hena, henb, settings)

    # Drop initial iterations so the transient is not drawn.
    for _ in range(drop_iter):
        x, y = 1.0 + y - hena * x * x, henb * x
        if _diverged(x):
            x, y = _bounded_start(rng, hena, henb, settings)
            break

    iter_count = 0
    while not stop_event.is_set():
        x, y = run_chunk(x, y, plot_interval)

        if animated:
            try:
                barrier.wait(timeout=BARRIER_TIMEOUT_S)  # all computed
                if run_number == 0:
                    with lock:
                        _pixels_view(pixels)[:] = 0
                barrier.wait(timeout=BARRIER_TIMEOUT_S)  # cleared
                _merge(pixels, frames, local, lock)
                barrier.wait(timeout=BARRIER_TIMEOUT_S)  # all merged
            except mp.BrokenBarrierError:
                break

            iter_count += plot_interval
            if iter_count >= max_iter:
                break

            if settings["hena_anim"]:
                hena = core.next_animation_value(
                    hena, settings["hena_increment"],
                    settings["hena_start"], settings["hena_stop"])
            if settings["henb_anim"]:
                henb = core.next_animation_value(
                    henb, settings["henb_increment"],
                    settings["henb_start"], settings["henb_stop"])

            # Throttle frames so the animation runs at a visible pace and
            # computation does not race far ahead of the display.
            delay_s = settings["animation_delay"] / 1000.0
            if delay_s > 0.0:
                stop_event.wait(delay_s)
            if stop_event.is_set():
                break
            x, y = _bounded_start(rng, hena, henb, settings)
        else:
            _merge(pixels, frames, local, lock)
            iter_count += plot_interval
            if iter_count >= max_iter:
                break
            if _diverged(x):
                x, y = _bounded_start(rng, hena, henb, settings)

    stop_flags[run_number] = 1


def cpu_worker_orbit(run_number: int, settings: dict, shared) -> None:
    """Worker body for bifurcation (orbit map) mode.

    Each worker owns the parameter columns ``run_number, run_number +
    thread_count, ...`` along the screen width; every column is one orbit
    plotted against a parameter value.  A full sweep across the width is
    merged into the shared buffer, with a barrier hand-shake in animation
    mode.
    """
    pixels, frames, stop_flags, stop_event, lock, barrier = shared
    width = settings["window_width"]
    height = settings["window_height"]
    xleft, xright = settings["xleft"], settings["xright"]
    ybottom, ytop = settings["ybottom"], settings["ytop"]
    hena = settings["hena"]
    henb = settings["henb"]
    drop_iter = settings["drop_iter"]
    thread_count = max(1, int(settings["thread_count"]))
    orbit_parameter = settings["orbit_parameter"]
    orbit_coordinate = settings["orbit_coordinate"]
    plot_interval = settings["plot_interval_orbit"]
    max_iter = settings["max_iter_orbit"]
    animated = settings["animation_running"]

    if animated:
        max_iter = settings["max_iter_anim"]
        if settings["hena_stop"] < settings["hena_start"]:
            settings = dict(settings,
                            hena_increment=-settings["hena_increment"])
        if settings["henb_stop"] < settings["henb_start"]:
            settings = dict(settings,
                            henb_increment=-settings["henb_increment"])

    xratio = width / (xright - xleft)
    yratio = height / (ytop - ybottom)

    def base_params():
        """Parameter values for this worker's first column."""
        a, b = hena, henb
        if orbit_parameter:
            a = xleft + run_number / xratio
        else:
            b = xleft + run_number / xratio
        return a, b

    if animated:
        # Start with the swept parameter anchored to this worker's columns.
        # Only the non-swept parameter is animated by the orbit UI; do not
        # replace its current value with an unrelated animation start value.
        hena, henb = base_params()
        if orbit_parameter:
            if settings["henb_anim"]:
                henb = settings["henb_start"]
        elif settings["hena_anim"]:
            hena = settings["hena_start"]
    else:
        hena, henb = base_params()

    local = np.zeros(width * height, dtype=np.uint8)
    rng = np.random.default_rng()
    x_draw = run_number
    iter_count = 0

    def run_column(x, y, a, b):
        """Iterate one column's orbit and mark its pixels."""
        for _ in range(drop_iter):
            x, y = 1.0 + y - a * x * x, b * x
            if _diverged(x):
                break
        for _ in range(plot_interval):
            x, y = 1.0 + y - a * x * x, b * x
            coord = y if orbit_coordinate else x
            fy = (coord - ybottom) * yratio
            if 0.0 <= fy < height and 0 <= x_draw < width:
                local[(height - 1 - int(fy)) * width + x_draw] = 1
            if _diverged(x):
                break
        return x, y

    while not stop_event.is_set():
        x, y = _bounded_start(rng, hena, henb, settings)
        if _diverged(x):
            x, y = _bounded_start(rng, hena, henb, settings)
        run_column(x, y, hena, henb)

        x_draw += thread_count
        if orbit_parameter:
            hena += thread_count / xratio
        else:
            henb += thread_count / xratio

        if x_draw < width:
            continue  # sweep not finished yet

        # One full sweep of the image is complete: merge it.
        if animated:
            try:
                barrier.wait(timeout=BARRIER_TIMEOUT_S)  # all computed
                if run_number == 0:
                    with lock:
                        _pixels_view(pixels)[:] = 0
                barrier.wait(timeout=BARRIER_TIMEOUT_S)  # cleared
                _merge(pixels, frames, local, lock)
                barrier.wait(timeout=BARRIER_TIMEOUT_S)  # all merged
            except mp.BrokenBarrierError:
                break

            iter_count += plot_interval
            if iter_count >= max_iter:
                break

            # Advance the non-swept parameter; re-anchor the swept one.
            if orbit_parameter:
                henb = core.next_animation_value(
                    henb, settings["henb_increment"],
                    settings["henb_start"], settings["henb_stop"])
            else:
                hena = core.next_animation_value(
                    hena, settings["hena_increment"],
                    settings["hena_start"], settings["hena_stop"])
            hena, henb = base_params()

            delay_s = settings["animation_delay"] / 1000.0
            if delay_s > 0.0:
                stop_event.wait(delay_s)
            if stop_event.is_set():
                break
        else:
            _merge(pixels, frames, local, lock)
            iter_count += plot_interval
            hena, henb = base_params()
            if iter_count >= max_iter:
                break

        x_draw = run_number

    stop_flags[run_number] = 1


class CpuCalcController(QtCore.QThread):
    """Owns the worker processes for one calculation run.

    Signals (delivered to the GUI thread via queued connections):

    ``screen_updated``
        emitted after the shared pixel buffer has been copied into the
        widget's representation and should be displayed;
    ``calculation_finished(str)``
        emitted once all workers stopped; the string is a benchmark
        timing description or an empty value;
    ``stopped()``
        emitted after every worker process has been joined or
        terminated, i.e. the calculation lifecycle is fully cleaned up.
    """

    screen_updated = QtCore.pyqtSignal()
    calculation_finished = QtCore.pyqtSignal(str)
    stopped = QtCore.pyqtSignal()

    #: Seconds after a stop request before stubborn workers are terminated.
    FORCE_REAP_S = 3.0

    def __init__(self, settings: dict, window_representation,
                 parent=None):
        super().__init__(parent)
        self._settings = settings
        self._buffer = window_representation  # np.uint8 (H, W), C-contiguous
        self._workers = []
        self._cleanup_lock = threading.Lock()
        self._shared = None
        self._last_frames = -1
        self._start_time = None
        self._stop_requested_at = None
        self._finished_emitted = False
        self._stopped_emitted = False
        self._start_error = ""

    # ------------------------------------------------------------------
    # QThread lifecycle
    # ------------------------------------------------------------------
    def run(self):
        try:
            self._run()
        except Exception as exc:  # noqa: BLE001 - report controller failures
            try:
                self._cleanup_workers(force=True)
            except Exception:  # noqa: BLE001 - preserve the original error
                pass
            self._emit_finished(f"Calculation controller error: {exc}")

    def _run(self):
        # Keep the worker snapshot consistent even for direct callers that
        # bypass Settings.validate().  Orbit workers use this count to sweep
        # columns, so a zero value must not result in an infinite loop.
        settings = dict(self._settings)
        thread_count = max(1, int(settings.get("thread_count", 1)))
        settings["thread_count"] = thread_count
        width = settings["window_width"]
        height = settings["window_height"]
        animated = settings["animation_running"]
        self._start_time = time.monotonic()

        try:
            self._shared = make_shared(width, height, thread_count, animated)
        except (OSError, ValueError, RuntimeError) as exc:
            self._emit_finished(f"Could not allocate shared calculation "
                                f"memory: {exc}")
            return

        pixels, frames, stop_flags, stop_event, lock, barrier = self._shared
        worker_func = (cpu_worker_orbit if settings["orbit_mode"]
                       else cpu_worker_normal)
        started = 0
        for run_number in range(thread_count):
            try:
                worker = mp.Process(
                    target=_worker_entry,
                    args=(worker_func, run_number, settings, self._shared),
                    name=f"HenonWorker-{run_number}")
                worker.start()
                self._workers.append(worker)
                started += 1
            except (OSError, ValueError, RuntimeError) as exc:
                # Mark the missing worker as done so completion detection
                # still works; the error is reported when the run ends.
                with lock:
                    stop_flags[run_number] = 1
                self._start_error = (f"Failed to start calculation worker "
                                     f"{run_number}: {exc}")

        if started != thread_count:
            # A barrier expects every worker.  Abort the whole run instead of
            # leaving the remaining processes waiting for a missing peer.
            self._shared[3].set()
            self._cleanup_workers(force=True)
            self._emit_finished(self._start_error or
                                "Failed to start all calculation workers.")
            return

        # Poll directly from this thread: a QTimer would never fire
        # because the QThread does not run an event loop.
        while not (self._finished_emitted or self._stopped_emitted):
            self._poll()
            time.sleep(POLL_MS / 1000.0)

    def _poll(self):
        """Periodically copy fresh results and detect completion."""
        if self._shared is None:
            return
        pixels, frames, stop_flags, stop_event, lock, barrier = self._shared

        try:
            current_frames = frames.value
        except (OSError, ValueError):
            current_frames = self._last_frames

        if current_frames != self._last_frames:
            self._last_frames = current_frames
            self._copy_buffer()
            self.screen_updated.emit()

        # A process can die without executing the worker's normal cleanup.
        # Publish its exit state so the controller cannot poll forever.
        for i, worker in enumerate(self._workers):
            if (not worker.is_alive() and worker.exitcode is not None and
                    not stop_flags[i]):
                stop_flags[i] = 1 if worker.exitcode == 0 else -1
        failed = [i for i in range(len(stop_flags)) if stop_flags[i] < 0]
        if failed:
            self._copy_buffer()
            self.screen_updated.emit()
            self._cleanup_workers(force=True)
            self._emit_finished(
                f"Calculation worker {failed[0]} failed; calculation stopped.")
            return

        all_done = all(stop_flags[i] for i in range(len(stop_flags)))
        if all_done:
            self._copy_buffer()
            self.screen_updated.emit()
            elapsed = time.monotonic() - self._start_time
            if self._settings.get("benchmark"):
                message = (f"Computation finished in {elapsed:.2f} seconds")
            else:
                message = ""
            self._cleanup_workers()
            if getattr(self, "_start_error", None):
                message = self._start_error
            self._emit_finished(message)
            return

        if (self._stop_requested_at is not None and
                time.monotonic() - self._stop_requested_at >
                self.FORCE_REAP_S):
            # A worker is not responding; terminate it so shutdown is
            # deterministic.
            self._cleanup_workers(force=True)
            self._emit_finished("")
            return

    def _copy_buffer(self):
        """Copy the shared pixel buffer into the widget representation."""
        pixels, frames, stop_flags, stop_event, lock, barrier = self._shared
        with lock:
            source = _pixels_view(pixels).reshape(
                self._settings["window_height"],
                self._settings["window_width"])
            np.copyto(self._buffer, source)

    # ------------------------------------------------------------------
    # Stopping / cleanup
    # ------------------------------------------------------------------
    @QtCore.pyqtSlot()
    def stop(self):
        """Request a stop without blocking the GUI thread.

        Sets the shared stop event; the polling loop in this thread then
        waits for the workers to finish (or terminates them after
        :data:`FORCE_REAP_S` seconds).
        """
        if self._shared is not None:
            self._shared[3].set()  # stop_event
        if self._stop_requested_at is None:
            self._stop_requested_at = time.monotonic()

    def _cleanup_workers(self, force=False):
        """Join workers, optionally terminating them immediately."""
        with self._cleanup_lock:
            workers = list(self._workers)
            if force:
                for worker in workers:
                    if worker.is_alive():
                        worker.terminate()
                for worker in workers:
                    worker.join(timeout=JOIN_TIMEOUT_S)
            else:
                for worker in workers:
                    worker.join(timeout=JOIN_TIMEOUT_S)
                for worker in workers:
                    if worker.is_alive():
                        worker.terminate()
                        worker.join(timeout=JOIN_TIMEOUT_S)
            self._workers = []

    def _emit_finished(self, message):
        if not self._finished_emitted:
            self._finished_emitted = True
            self.calculation_finished.emit(message)
        if not self._stopped_emitted:
            self._stopped_emitted = True
            self.stopped.emit()

    def shutdown(self):
        """Stop workers and wait for this thread with a bounded fallback."""
        if self._shared is not None:
            self._shared[3].set()
        if self._stop_requested_at is None:
            self._stop_requested_at = time.monotonic()
        if self.isRunning() and not self.wait(5000):
            # The polling thread normally reaps workers itself.  If it is
            # stuck in a process call, stop it before cleaning up here.
            self.terminate()
            self.wait(1000)
        self._cleanup_workers(force=True)