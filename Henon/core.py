# -*- coding: utf-8 -*-
"""Core Henon-map computation helpers.

Pure Python/NumPy logic shared by the CPU and OpenCL backends and by the
GUI.  This module deliberately has no Qt dependency so that it can be
unit-tested headlessly.

The Henon map is defined by the recurrence

    x[n+1] = 1 + y[n] - a * x[n]^2
    y[n+1] = b * x[n]

Iterating from random initial conditions inside the basin of the attractor
and marking the visited pixels produces the fractal image rendered by the
application.
"""

from __future__ import annotations

import math

import numpy as np

#: Orbits whose |x| exceeds this limit have diverged to infinity and are
#: discarded instead of being iterated further.
DIVERGENCE_LIMIT = 100.0

#: Number of test iterations used to detect divergence before starting a
#: real orbit (matches the legacy behaviour).
DIVERGENCE_TEST_ITERATIONS = 100


def henon_step(x: float, y: float, a: float, b: float) -> tuple[float, float]:
    """Return one Henon-map step (x[n+1], y[n+1]) for (x, y)."""
    return 1.0 + y - a * x * x, b * x


def random_initial_condition(rng, additive: float = 0.0,
                             multiplier: float = 1.0) -> tuple[float, float]:
    """Generate a random starting point in the (multiplied) (-0.1, 0.1) box.

    ``rng`` must be a :class:`numpy.random.Generator`.  The formula matches
    the legacy application so that statistical behaviour is preserved.
    """
    x = (((rng.random() - 0.5) / 5.0) + additive) * multiplier
    y = (((rng.random() - 0.5) / 5.0) + additive) * multiplier
    return x, y


def diverges(x: float, y: float, a: float, b: float,
             iterations: int = DIVERGENCE_TEST_ITERATIONS) -> bool:
    """Return True if the orbit starting at (x, y) escapes to infinity.

    Mirrors the legacy worker logic: iterate a fixed number of times and
    abort early once |x| exceeds :data:`DIVERGENCE_LIMIT`.
    """
    for _ in range(iterations):
        x, y = henon_step(x, y, a, b)
        if not (-DIVERGENCE_LIMIT < x < DIVERGENCE_LIMIT):
            return True
    return not (-DIVERGENCE_LIMIT < x < DIVERGENCE_LIMIT)


def bounded_start(rng, a: float, b: float, additive: float = 0.0,
                  multiplier: float = 1.0,
                  max_attempts: int = 10) -> tuple[float, float]:
    """Return a random start that does not (apparently) diverge.

    Tries up to ``max_attempts`` random initial conditions; falls back to
    the last generated one, matching the legacy retry loop.
    """
    x, y = random_initial_condition(rng, additive, multiplier)
    for _ in range(max_attempts):
        x, y = random_initial_condition(rng, additive, multiplier)
        if not diverges(x, y, a, b):
            return x, y
    return x, y


def pixel_indices(xs, ys, xleft: float, xright: float, ytop: float,
                  ybottom: float, width: int, height: int):
    """Map coordinate arrays onto flat pixel indices (top-left origin).

    Returns ``(indices, mask)`` where ``indices`` is an int64 array of
    row-major flat positions into a ``height x width`` image and ``mask``
    marks the samples that fall inside the view.  Points outside the view
    receive index 0 with ``mask`` False.  Boundary handling is strict:
    a sample is only drawn when ``0 <= px < width`` and ``0 <= py < height``
    (the legacy code used ``<=`` which wrote one pixel outside the image
    or wrapped into row 0).  Degenerate views and non-finite samples are
    masked out rather than causing invalid integer conversions.
    """
    xs = np.asarray(xs, dtype=np.float64)
    ys = np.asarray(ys, dtype=np.float64)
    xs, ys = np.broadcast_arrays(xs, ys)
    shape = xs.shape
    if width <= 0 or height <= 0:
        return (np.zeros(shape, dtype=np.int64),
                np.zeros(shape, dtype=np.bool_))
    try:
        valid_view = bool(np.isfinite(
            [xleft, xright, ytop, ybottom]).all())
    except (TypeError, ValueError):
        valid_view = False
    if not valid_view or not (xright > xleft and ytop > ybottom):
        return (np.zeros(shape, dtype=np.int64),
                np.zeros(shape, dtype=np.bool_))

    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        xratio = width / (xright - xleft)
        yratio = height / (ytop - ybottom)
        fx = (xs - xleft) * xratio
        fy = (ys - ybottom) * yratio
        mask = (np.isfinite(fx) & np.isfinite(fy) &
                (fx >= 0.0) & (fx < width) &
                (fy >= 0.0) & (fy < height))
        # Select a safe value before casting: casting NaN/inf directly to
        # int64 is undefined and can produce spurious in-bounds indices.
        px = np.where(mask, fx, 0.0).astype(np.int64)
        py = np.where(mask, fy, 0.0).astype(np.int64)
    rows = height - 1 - py  # flip vertically: image row 0 is ytop
    indices = np.where(mask, rows * width + px, 0).astype(np.int64,
                                                            copy=False)
    return indices, mask


def next_animation_value(value: float, increment: float, start: float,
                         stop: float) -> float:
    """Advance an animation parameter by ``increment`` with clamping.

    The direction is determined by ``start`` and ``stop``; the sign of
    ``increment`` does not matter.  An overshooting step lands exactly on
    ``stop`` instead of leaving the parameter one step short.  Rounding to
    4 decimals preserves the legacy behaviour where every worker computes
    the identical parameter sequence.
    """
    if not all(math.isfinite(v) for v in
               (value, increment, start, stop)):
        return value
    if start == stop or increment == 0:
        return value
    direction = 1 if stop > start else -1
    new = round(value + direction * abs(increment), 4)
    if direction > 0:
        if value >= stop or new >= stop:
            return stop
    elif value <= stop or new <= stop:
        return stop
    return new


def auto_plot_settings(window_width: int, window_height: int, threads: int,
                       xleft: float, xright: float, ytop: float,
                       ybottom: float) -> tuple[int, int]:
    """Return ``(max_iter, plot_interval)`` for the auto iteration mode.

    Reproduces the heavily optimised legacy heuristic: the maximum number
    of iterations scales with the pixel count and shrinks with the covered
    area; the plot interval keeps intermediate updates flowing but is kept
    above 10000 iterations for high thread counts.
    """
    threads = max(1, int(threads))
    window_width = max(1, int(window_width))
    window_height = max(1, int(window_height))
    area = abs((xright - xleft) * (ytop - ybottom))
    if math.isnan(area) or area <= 0.0:
        area = 1e-12
    try:
        max_iter = int(window_width * window_height /
                       (threads * (area / 2.4) ** 0.4))
    except (OverflowError, ValueError, ZeroDivisionError):
        max_iter = 1
    # Clamp max_iter before using it to cap plot_interval.  Otherwise a
    # tiny image/large worker count can return (1, 0), which makes a CPU
    # worker perform a zero-iteration chunk and never make progress.
    max_iter = max(1, max_iter)
    plot_interval = max(10000, int(200000 / threads))
    plot_interval = min(plot_interval, max_iter)
    return max_iter, max(1, plot_interval)


def auto_orbit_iterations(window_height: int, orbit_multiplier: int,
                          ytop: float, ybottom: float,
                          orbit_coordinate: bool) -> tuple[int, int]:
    """Return ``(max_iter_orbit, plot_interval_orbit)`` for auto mode.

    ``orbit_multiplier`` is the exponent n of the OpenCL work-size factor
    2**n used by the bifurcation map.
    """
    window_height = max(1, int(window_height))
    span = abs(ytop - ybottom)
    if not math.isfinite(span) or span <= 0.0:
        span = 1e-12
    range_factor = span / (0.8 if orbit_coordinate else 3.0)
    max_iter = int(window_height / (pow(2, orbit_multiplier) *
                                    range_factor ** 0.5))
    if max_iter < 1:
        max_iter = 1
    return max_iter, max_iter


def animation_frame_count(a_start: float, a_stop: float, a_increment: float,
                          a_anim: bool, b_start: float, b_stop: float,
                          b_increment: float, b_anim: bool) -> int:
    """Number of frames in a parameter animation (legacy formula).

    Both forward and reverse animations are supported; the increment's
    sign does not affect the distance or the number of frames.
    """
    frames = 1
    for start, stop, increment, enabled in (
            (a_start, a_stop, a_increment, a_anim),
            (b_start, b_stop, b_increment, b_anim)):
        if enabled and increment != 0:
            frames = max(frames, math.ceil(
                abs(stop - start) / abs(increment)) + 1)
    return frames