# -*- coding: utf-8 -*-
"""Unit tests for the Qt-free math core."""

import unittest

import numpy as np

from Henon import core


class HenonStepTests(unittest.TestCase):
    def test_recurrence_matches_definition(self):
        # x[n+1] = 1 + y - a*x^2 ; y[n+1] = b*x
        nx, ny = core.henon_step(0.1, 0.2, 1.4, 0.3)
        self.assertAlmostEqual(nx, 1.0 + 0.2 - 1.4 * 0.01)
        self.assertAlmostEqual(ny, 0.3 * 0.1)

    def test_diverges_detects_escape(self):
        self.assertTrue(core.diverges(1.0e5, 1.0e5, 1.4, 0.3))
        self.assertTrue(core.diverges(np.nan, 0.0, 1.4, 0.3))

    def test_bounded_start_does_not_diverge(self):
        rng = np.random.default_rng(42)
        x, y = core.bounded_start(rng, 1.4, 0.3)
        self.assertFalse(core.diverges(x, y, 1.4, 0.3))


class PixelIndicesTests(unittest.TestCase):
    def setUp(self):
        # View: x in [-1.5, 1.5], y in [-0.4, 0.4]; image 6x4.
        self.view = dict(xleft=-1.5, xright=1.5, ytop=0.4, ybottom=-0.4)
        self.width, self.height = 6, 4

    def _map(self, xs, ys):
        return core.pixel_indices(np.asarray(xs, dtype=float),
                                  np.asarray(ys, dtype=float),
                                  width=self.width, height=self.height,
                                  **self.view)

    def test_strict_bounds_and_mapping(self):
        # Row for y=ybottom is height-1 (bottom); px for x=0.0 is 3.
        xs = [-1.5, 1.5 - 1e-9, 1.5, -2.0, 0.0]
        ys = [self.view["ybottom"]] * 5
        indices, mask = self._map(xs, ys)
        bottom_row = (self.height - 1) * self.width
        self.assertEqual(indices.tolist(),
                         [bottom_row, bottom_row + 5, 0, 0, bottom_row + 3])
        self.assertEqual(mask.tolist(), [True, True, False, False, True])

    def test_vertical_flip(self):
        # y = ybottom maps to the bottom image row (height-1),
        # y just below ytop maps to the top row (0); ytop itself is
        # outside the strict bounds.
        ys = [self.view["ybottom"], 0.4 - 1e-9, 0.4]
        indices, mask = self._map([0.0] * 3, ys)
        self.assertEqual(indices.tolist(),
                         [(self.height - 1) * self.width + 3, 3, 0])
        self.assertEqual(mask.tolist(), [True, True, False])

    def test_empty_image(self):
        indices, mask = core.pixel_indices(
            np.array([0.0]), np.array([0.0]), width=0, height=4,
            **self.view)
        self.assertFalse(mask.any())
        self.assertEqual(indices.tolist(), [0])


class AutoSettingsTests(unittest.TestCase):
    def test_auto_plot_settings_sanity(self):
        max_iter, plot_interval = core.auto_plot_settings(
            800, 600, 4, -1.5, 1.5, 0.4, -0.4)
        self.assertGreaterEqual(max_iter, 1)
        self.assertGreaterEqual(plot_interval, 1)
        self.assertLessEqual(plot_interval, max_iter)

    def test_larger_area_fewer_iterations(self):
        small, _ = core.auto_plot_settings(800, 600, 4, -1.5, 1.5, 0.4, -0.4)
        large, _ = core.auto_plot_settings(800, 600, 4, -10, 10, 10, -10)
        self.assertGreater(small, large)

    def test_auto_orbit_iterations_sanity(self):
        max_iter, plot_interval = core.auto_orbit_iterations(
            600, 0, 0.4, -0.4, True)
        self.assertGreaterEqual(max_iter, 1)
        self.assertEqual(max_iter, plot_interval)

    def test_auto_orbit_iterations_handles_nonfinite_span(self):
        max_iter, plot_interval = core.auto_orbit_iterations(
            600, 0, np.nan, -0.4, True)
        self.assertGreaterEqual(max_iter, 1)
        self.assertEqual(max_iter, plot_interval)


class AnimationTests(unittest.TestCase):
    def test_next_animation_value_advances_and_clamps(self):
        value = core.next_animation_value(0.8, 0.01, 0.8, 0.82)
        self.assertAlmostEqual(value, 0.81)
        # Already past the stop value: stays put.
        self.assertAlmostEqual(
            core.next_animation_value(0.82, 0.01, 0.8, 0.82), 0.82)

    def test_next_animation_value_reverse_direction(self):
        value = core.next_animation_value(1.4, -0.01, 1.4, 1.38)
        self.assertAlmostEqual(value, 1.39)
        self.assertAlmostEqual(
            core.next_animation_value(1.38, -0.01, 1.4, 1.38), 1.38)

    def test_animation_frame_count(self):
        frames = core.animation_frame_count(
            0.0, 1.0, 0.5, True, 0.0, 0.0, 0.01, False)
        self.assertEqual(frames, 3)
        # Nothing enabled still yields at least one frame.
        self.assertEqual(core.animation_frame_count(
            0.0, 1.0, 0.5, False, 0.0, 1.0, 0.5, False), 1)


if __name__ == "__main__":
    unittest.main()