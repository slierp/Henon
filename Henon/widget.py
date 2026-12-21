# -*- coding: utf-8 -*-
"""Rendering widget for the Henon attractor.

Responsibilities:

* own the pixel representation buffer that calculation backends write
  into (``window_representation``, a C-contiguous ``uint8`` array);
* build a complete RGBA image (no partial colour tables, explicit byte
  stride) and display it scaled to the widget;
* rubber-band area selection for zoom-in and right-click zoom-out;
* debounce resize-triggered recalculations.

The QImage wraps the NumPy buffer without copying, so the buffer
reference is kept on the widget for the lifetime of every displayed
image (legacy code risked dangling pointers after resizes).
"""

from __future__ import annotations

import math

import numpy as np
from PyQt6 import QtCore, QtGui, QtWidgets

#: RGB values for the accent colour of each palette entry (index 0 is
#: legacy "white" rendered on the dark background).
COLOR_RGB = (
    (200, 200, 200),
    (79, 129, 189),
    (192, 80, 77),
    (155, 187, 89),
    (247, 150, 70),
    (128, 100, 162),
    (75, 172, 198),
)

BACKGROUND_RGB = (16, 16, 16)

#: Upper bound for the supersampled buffer area (guards against absurd
#: allocations on very large displays with 8x sampling).
MAX_BUFFER_PIXELS = 64 * 1024 * 1024

#: Debounce time for resize-triggered recalculations in milliseconds.
RESIZE_DEBOUNCE_MS = 300


class HenonWidget(QtWidgets.QLabel):
    """Displays the attractor and supports zoom selection."""

    #: Emitted (debounced) after the widget size changed and a new
    #: calculation should be started for the new buffer size.
    resize_settled = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMargin(0)
        self.setScaledContents(True)
        # Low minimum size forces a resize event after leaving full-screen.
        self.setMinimumSize(1, 1)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,
                           QtWidgets.QSizePolicy.Policy.Ignored)

        self._pixmap_image: QtGui.QImage | None = None
        self._color_buffer: np.ndarray | None = None
        self._image_backing: np.ndarray | None = None

        self.window_width = 1
        self.window_height = 1
        self.window_representation = np.zeros((1, 1), dtype=np.uint8)

        self._select_begin = None
        self._rubber_band = QtWidgets.QRubberBand(
            QtWidgets.QRubberBand.Shape.Rectangle, self)

        self._resize_timer = QtCore.QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self.resize_settled)

        self._suspend_during_selection = False

    # ------------------------------------------------------------------
    # Geometry / buffer management
    # ------------------------------------------------------------------
    def super_sampling_factor(self, settings) -> int:
        return 1 << int(settings.super_sampling)

    def update_buffer_size(self, settings) -> bool:
        """Recreate the pixel buffer for the current widget size.

        Returns True when the buffer size actually changed.
        """
        dpr = max(1.0, self.devicePixelRatioF())
        sampling = self.super_sampling_factor(settings)
        width = max(1, int(self.geometry().width() * dpr))
        height = max(1, int(self.geometry().height() * dpr))
        # The base image can already exceed the limit on a very large or
        # high-DPI display, even when supersampling is disabled.
        if width * height > MAX_BUFFER_PIXELS:
            scale = math.sqrt(MAX_BUFFER_PIXELS / (width * height))
            width = max(1, int(width * scale))
            height = max(1, int(height * scale))
            while width * height > MAX_BUFFER_PIXELS:
                if width >= height:
                    width -= 1
                else:
                    height -= 1
        # Apply supersampling but keep the buffer bounded.
        while sampling > 1 and width * height * sampling * sampling > \
                MAX_BUFFER_PIXELS:
            sampling //= 2
        width *= sampling
        height *= sampling

        if width == self.window_width and height == self.window_height:
            return False

        self.window_width = width
        self.window_height = height
        self.window_representation = np.zeros((height, width),
                                              dtype=np.uint8)
        self._color_buffer = None
        return True
    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------
    def color_index(self, settings) -> int:
        return int(settings.color)

    def refresh_pixmap(self, settings) -> None:
        """Rebuild the RGBA image from the pixel buffer and display it."""
        if self.window_width <= 0 or self.window_height <= 0:
            return
        rgb = COLOR_RGB[self.color_index(settings) % len(COLOR_RGB)]
        image = self._build_image(rgb, settings)
        if image is not None:
            self.setPixmap(QtGui.QPixmap.fromImage(image))

    def _build_image(self, rgb, settings=None) -> QtGui.QImage | None:
        """Create an RGB32 image with every pixel written explicitly.

        All pixels receive either the background or the accent colour,
        so no palette initialisation is required and the image never
        contains undefined colours.  The NumPy buffer backing the QImage
        is stored on the widget to guarantee its lifetime.
        """
        height, width = self.window_height, self.window_width
        if self._color_buffer is None or self._color_buffer.shape != \
                (height, width, 4):
            self._color_buffer = np.empty((height, width, 4),
                                          dtype=np.uint8)
        buffer = self._color_buffer
        buffer[..., 0] = BACKGROUND_RGB[0]
        buffer[..., 1] = BACKGROUND_RGB[1]
        buffer[..., 2] = BACKGROUND_RGB[2]
        buffer[..., 3] = 255
        mask = self.window_representation != 0
        if settings is not None and settings.enlarge_rare_pixels:
            pixel_count = int(np.count_nonzero(mask))
            if 0 < pixel_count < 17:
                # Preserve the legacy sparse-orbit enhancement without
                # changing the underlying calculation buffer.
                mask = (mask | np.roll(mask, 1, axis=0) |
                        np.roll(mask, -1, axis=0) |
                        np.roll(mask, 1, axis=1) |
                        np.roll(mask, -1, axis=1))
        buffer[mask, 0] = rgb[0]
        buffer[mask, 1] = rgb[1]
        buffer[mask, 2] = rgb[2]

        # RGBA8888 matches the explicit R, G, B, A byte layout on every
        # platform and avoids endian-dependent palette/format behaviour.
        image = QtGui.QImage(buffer.data, width, height, width * 4,
                             QtGui.QImage.Format.Format_RGBA8888)
        self._image_backing = buffer
        return image

    def save_image(self, settings, path) -> bool:
        """Export the current view at full (supersampled) resolution."""
        rgb = COLOR_RGB[self.color_index(settings) % len(COLOR_RGB)]
        image = self._build_image(rgb, settings)
        if image is None:
            return False
        return bool(image.save(str(path), "PNG"))

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Debounce expensive recalculation after resize events settle.
        self._resize_timer.start(RESIZE_DEBOUNCE_MS)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._suspend_during_selection = True
            self._select_begin = event.position().toPoint()
            self._rubber_band.setGeometry(
                QtCore.QRect(self._select_begin, QtCore.QSize()))
            self._rubber_band.show()
        elif event.button() == QtCore.Qt.MouseButton.RightButton:
            # Adding the label to a container reparents it; window() still
            # resolves to the MainWindow that owns the zoom history.
            zoom = self.window()
            if zoom is not None and hasattr(zoom, "previous_view"):
                zoom.previous_view()

    def mouseMoveEvent(self, event):
        if self._select_begin is not None:
            self._rubber_band.setGeometry(
                QtCore.QRect(self._select_begin,
                             event.position().toPoint()).normalized())

    def mouseReleaseEvent(self, event):
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        self._rubber_band.hide()
        begin, self._select_begin = self._select_begin, None
        end = event.position().toPoint()
        self._suspend_during_selection = False
        if begin is None:
            return
        # Avoid accidental zoom-ins with extremely small selections.
        if abs(end.x() - begin.x()) > 10 and abs(end.y() - begin.y()) > 10:
            self.zoom_selected_area(begin, end)

    def zoom_selected_area(self, begin: QtCore.QPoint,
                           end: QtCore.QPoint) -> None:
        """Zoom into the selected widget rectangle via the main window."""
        window = self.window()
        if window is not None and hasattr(window, "zoom_to_widget_rect"):
            window.zoom_to_widget_rect(begin, end)

    def selection_suspended(self) -> bool:
        return self._suspend_during_selection

    def clear_representation(self) -> None:
        self.window_representation[:] = 0
        self._color_buffer = None