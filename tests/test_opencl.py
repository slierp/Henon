# -*- coding: utf-8 -*-
"""Tests for the optional OpenCL backend (works without pyopencl)."""

import sys
import types
import unittest
from unittest import mock

import numpy as np

from Henon import calc_opencl
from Henon.settings import Settings


class OpenclAvailabilityTests(unittest.TestCase):
    def test_opencl_available_returns_bool(self):
        self.assertIsInstance(calc_opencl.opencl_available(), bool)

    def test_import_error_message_when_unavailable(self):
        if not calc_opencl.opencl_available():
            self.assertTrue(calc_opencl.opencl_import_error())
        else:
            self.assertEqual(calc_opencl.opencl_import_error(), "")

    @unittest.skipIf(calc_opencl.opencl_available(),
                     "pyopencl is installed")
    def test_list_devices_raises_without_pyopencl(self):
        with self.assertRaises(calc_opencl.OpenCLBackendError):
            calc_opencl.list_devices()


class OpenCLBufferTests(unittest.TestCase):
    def test_animation_clears_device_pixels_between_frames(self):
        """Exercise host orchestration with a device-free fake PyOpenCL."""
        fake_cl = types.ModuleType("pyopencl")

        class Error(Exception):
            pass

        class Event:
            def wait(self):
                return None

        class Buffer:
            def __init__(self, context, flags, hostbuf):
                self.flags = flags
                self.data = np.array(hostbuf, copy=True)

        class Program:
            def __init__(self):
                self.kernel_calls = 0

            def build(self):
                return self

            def henon(self, queue, global_size, local_size, queue_buffer,
                      array_buffer, int_params_buffer, float_params_buffer):
                # Each kernel invocation marks a different pixel.  If the
                # previous device contents are not cleared, both remain set.
                if self.kernel_calls == 0:
                    # Simulate the kernel's divergence sentinel.  The next
                    # host iteration must replace it before launching again.
                    queue_buffer.data[0] = complex(np.nan, np.nan)
                elif not np.isfinite(queue_buffer.data).all():
                    raise AssertionError("diverged queue was not reset")
                index = self.kernel_calls
                self.kernel_calls += 1
                array_buffer.data[index] = 1

        class Platform:
            name = "fake platform"

            def get_devices(self):
                return [object()]

        fake_cl.Error = Error
        fake_cl.mem_flags = types.SimpleNamespace(
            READ_ONLY=1, WRITE_ONLY=2, READ_WRITE=4, COPY_HOST_PTR=8)
        fake_cl.get_platforms = lambda: [Platform()]
        fake_cl.Context = lambda devices: object()
        fake_cl.CommandQueue = lambda context: object()
        fake_cl.Program = lambda context, source: Program()
        fake_cl.Buffer = Buffer

        def enqueue_copy(queue, destination, source):
            if isinstance(destination, Buffer) and isinstance(source, np.ndarray):
                destination.data[...] = source  # host -> device
            elif isinstance(destination, np.ndarray) and isinstance(source, Buffer):
                destination[...] = source.data  # device -> host
            else:
                raise TypeError("unsupported fake copy")
            return Event()

        fake_cl.enqueue_copy = enqueue_copy
        settings = Settings().to_dict()
        settings.update(
            window_width=2, window_height=1, animation_running=True,
            max_iter_anim=2, plot_interval_anim=1, hena_anim=False,
            henb_anim=False, global_work_size=0, drop_iter=0,
            animation_delay=0, orbit_mode=False, device_selection=[])
        buffer = np.zeros((1, 2), dtype=np.uint8)
        controller = calc_opencl.OpenCLCalcController(settings, buffer)
        with mock.patch.dict(sys.modules, {"pyopencl": fake_cl}):
            controller._run_calculation()
        self.assertEqual(buffer.tolist(), [[0, 1]])

    def test_mixed_platform_selection_is_rejected_before_context(self):
        fake_cl = types.ModuleType("pyopencl")

        class Platform:
            def __init__(self, name):
                self.name = name

            def get_devices(self):
                return [object()]

        def context_must_not_be_called(devices):
            raise AssertionError("mixed-platform context was requested")

        fake_cl.get_platforms = lambda: [Platform("one"), Platform("two")]
        fake_cl.Context = context_must_not_be_called
        settings = Settings().to_dict()
        settings.update(window_width=2, window_height=1,
                        animation_running=False, orbit_mode=False)
        controller = calc_opencl.OpenCLCalcController(
            settings, np.zeros((1, 2), dtype=np.uint8),
            device_selection=[0, 1])
        with mock.patch.dict(sys.modules, {"pyopencl": fake_cl}):
            with self.assertRaisesRegex(calc_opencl.OpenCLBackendError,
                                        "different platforms"):
                controller._run_calculation()


if __name__ == "__main__":
    unittest.main()