# -*- coding: utf-8 -*-
"""Application settings model.

One source of defaults, validation and (de)serialization for all persistent
settings.  The on-disk format is JSON (``.henon`` files) so that saving and
loading works with Unicode paths and never executes untrusted code.
Legacy pickle-based ``.conf`` files are not supported.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field, fields, asdict
from multiprocessing import cpu_count
from numbers import Integral, Real
from pathlib import Path

SETTINGS_VERSION = 1
SETTINGS_FILTER = "Henon settings (*.henon)"

#: Colour palette entries shared with the rendering widget.
COLOR_OPTIONS = ("white", "blue", "red", "green", "orange", "purple",
                 "light blue")
SUPER_SAMPLING_OPTIONS = ("1x", "2x", "4x", "8x")


@dataclass
class Settings:
    """All persistent application settings with their default values."""

    # Henon map parameters
    hena: float = 1.4
    henb: float = 0.3

    # Visible view (axis ranges); x is horizontal, y vertical
    xleft: float = -1.5
    xright: float = 1.5
    ybottom: float = -0.4
    ytop: float = 0.4

    # Appearance
    color: int = 0
    super_sampling: int = 0

    # Calculation
    opencl_enabled: bool = False
    device_selection: list = field(default_factory=list)
    thread_count: int = cpu_count()
    global_work_size: int = 8          # OpenCL: 2**n work items
    plot_interval: int = 1             # iterations between screen updates
    max_iter: int = 1                  # iterations per worker
    drop_iter: int = 1000              # discarded iterations at start
    iter_auto_mode: bool = True
    enlarge_rare_pixels: bool = False
    benchmark: bool = False
    initial_conditions_multiplier: float = 1.0
    initial_conditions_additive: float = 0.0

    # Parameter animation
    hena_start: float = 0.8
    hena_stop: float = 1.4
    hena_increment: float = 0.01
    hena_anim: bool = True
    henb_start: float = 0.0
    henb_stop: float = 0.3
    henb_increment: float = 0.01
    henb_anim: bool = False
    plot_interval_anim: int = 30000    # iterations per animation frame
    animation_delay: int = 20          # minimum ms between frames

    # Bifurcation (orbit) map mode
    orbit_mode: bool = False
    orbit_parameter: bool = True       # True: x-axis is 'a', False: 'b'
    orbit_coordinate: bool = True      # True: y-axis is y, False: x
    max_iter_orbit: int = 500
    plot_interval_orbit: int = 100
    iter_auto_mode_orbit: bool = True
    orbit_multiplier: int = 0          # OpenCL orbit work-size factor 2**n

    # ------------------------------------------------------------------
    def copy(self) -> "Settings":
        """Return an independent copy (used for dialog transaction edits)."""
        return Settings(**asdict(self))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        """Build a Settings instance from a mapping, ignoring unknown keys."""
        if not isinstance(data, dict):
            raise SettingsError("The settings section must be a mapping.")
        known = {f.name for f in fields(cls)}
        kwargs = {k: v for k, v in data.items() if k in known}
        return cls(**kwargs)


def validate(settings: Settings) -> list:
    """Return human-readable errors without raising on malformed input."""
    errors = []

    def check_range(name, value, low, high):
        valid = (isinstance(value, Real) and not isinstance(value, bool) and
                 math.isfinite(float(value)))
        if not valid:
            errors.append(f"{name} must be a finite number (got {value!r}).")
            return False
        if not low <= float(value) <= high:
            errors.append(f"{name} must be between {low} and {high} "
                          f"(got {value}).")
        return True

    def check_positive_int(name, value, low=0):
        valid = (isinstance(value, Integral) and
                 not isinstance(value, bool) and value >= low)
        if not valid:
            errors.append(f"{name} must be an integer >= {low} (got {value!r}).")
        return valid

    check_range("Parameter a", settings.hena, -4.0, 4.0)
    check_range("Parameter b", settings.henb, -2.0, 2.0)

    axis_valid = {}
    for name in ("xleft", "xright", "ybottom", "ytop"):
        axis_valid[name] = check_range(name, getattr(settings, name),
                                       -100.0, 100.0)
    if (axis_valid["xleft"] and axis_valid["xright"] and
            settings.xleft >= settings.xright):
        errors.append("Left x bound must be smaller than right x bound "
                      f"({settings.xleft} >= {settings.xright}).")
    if (axis_valid["ybottom"] and axis_valid["ytop"] and
            settings.ybottom >= settings.ytop):
        errors.append("Bottom y bound must be smaller than top y bound "
                      f"({settings.ybottom} >= {settings.ytop}).")

    color_valid = check_positive_int("colour index", settings.color, 0)
    if color_valid and settings.color >= len(COLOR_OPTIONS):
        errors.append(f"colour index out of range (got {settings.color}).")
    sampling_valid = check_positive_int("super sampling",
                                        settings.super_sampling, 0)
    if sampling_valid and settings.super_sampling >= len(SUPER_SAMPLING_OPTIONS):
        errors.append("super sampling out of range "
                      f"(got {settings.super_sampling}).")

    check_positive_int("thread count", settings.thread_count, 1)
    check_positive_int("drop iterations", settings.drop_iter, 0)
    check_positive_int("plot interval", settings.plot_interval, 1)
    check_positive_int("max iterations", settings.max_iter, 1)
    work_valid = check_positive_int("OpenCL global work size exponent",
                                    settings.global_work_size, 0)
    if work_valid and settings.global_work_size > 16:
        errors.append("OpenCL global work size exponent must be <= 16.")
    orbit_work_valid = check_positive_int(
        "OpenCL orbit multiplier exponent", settings.orbit_multiplier, 0)
    if orbit_work_valid and settings.orbit_multiplier > 16:
        errors.append("OpenCL orbit multiplier exponent must be <= 16.")

    check_range("Initial-condition multiplier",
                settings.initial_conditions_multiplier, 0.0, 10.0)
    check_range("Initial-condition additive",
                settings.initial_conditions_additive, -1.0, 1.0)

    for name in ("hena_start", "hena_stop"):
        check_range(name, getattr(settings, name), -4.0, 4.0)
    for name in ("henb_start", "henb_stop"):
        check_range(name, getattr(settings, name), -2.0, 2.0)
    check_range("a increment", settings.hena_increment, 0.0001, 0.5)
    check_range("b increment", settings.henb_increment, 0.0001, 0.5)
    check_positive_int("animation plot interval",
                       settings.plot_interval_anim, 1)
    check_positive_int("animation delay [ms]", settings.animation_delay, 0)
    check_positive_int("orbit max iterations", settings.max_iter_orbit, 1)
    check_positive_int("orbit plot interval", settings.plot_interval_orbit, 1)

    for name in ("opencl_enabled", "iter_auto_mode", "enlarge_rare_pixels",
                 "benchmark", "hena_anim", "henb_anim", "orbit_mode",
                 "orbit_parameter", "orbit_coordinate",
                 "iter_auto_mode_orbit"):
        if not isinstance(getattr(settings, name), bool):
            errors.append(f"{name} must be a boolean.")

    if not isinstance(settings.device_selection, list) or any(
            isinstance(d, bool) or not isinstance(d, Integral) or d < 0
            for d in settings.device_selection):
        errors.append("Device selection must be a list of non-negative "
                      "integers.")
    return errors


class SettingsError(Exception):
    """Raised when settings cannot be loaded or validated."""


def save_settings_json(settings: Settings, path) -> None:
    """Write settings as JSON to *path* (Unicode-safe, UTF-8 encoded)."""
    errors = validate(settings)
    if errors:
        raise SettingsError("Refusing to save invalid settings:\n" +
                            "\n".join(errors))
    document = {"version": SETTINGS_VERSION, "settings": settings.to_dict()}
    with open(Path(path), "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=2, sort_keys=True)


def load_settings_json(path) -> Settings:
    """Read settings from a JSON file and validate them.

    Raises :class:`SettingsError` with a useful message for malformed,
    incompatible or invalid files.
    """
    path = Path(path)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            document = json.load(handle)
    except OSError as exc:
        raise SettingsError(f"Cannot read settings file: {exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise SettingsError(
            f"The file {path.name} is not a valid Henon JSON settings "
            f"file: {exc}") from exc

    if not isinstance(document, dict) or "settings" not in document:
        raise SettingsError(
            f"The file {path.name} is not a Henon settings file "
            "(missing 'settings' section).")
    version = document.get("version")
    if isinstance(version, bool) or version != SETTINGS_VERSION:
        raise SettingsError(
            f"Unsupported settings file version {version!r}; this build "
            f"expects version {SETTINGS_VERSION}.")
    if not isinstance(document["settings"], dict):
        raise SettingsError("The 'settings' section must be a mapping.")

    try:
        settings = Settings.from_dict(document["settings"])
        errors = validate(settings)
    except SettingsError:
        raise
    except (TypeError, ValueError, AttributeError) as exc:
        raise SettingsError(f"The loaded settings are invalid: {exc}") from exc
    if errors:
        raise SettingsError("The loaded settings are invalid:\n" +
                            "\n".join(errors))
    return settings
