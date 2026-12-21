# Prompt 02: Modernize the Henon menu and settings interface

You are in a new coding session with an empty context window. Work in C:\git\Henon and implement the UI modernization in the existing Henon application. This prompt is self-contained; if any active module still uses PyQt5, migrate it to PyQt6 as part of the work. Use .venv\Scripts\python.exe on Windows or .venv/bin/python elsewhere. NumPy and PyQt6 are already available; pyopencl is optional and is not installed in the inspected environment.

## Goal

Give the main menu, menus, status area, and both settings dialogs a consistent modern desktop appearance without removing or changing the meaning of existing features. The result should look intentional and usable in both light and dark desktop themes, not like a collection of hard-coded black/white widgets.

## Required UI work

1. Audit MainGui.py, HenonSettings.py, HenonSettings2.py, HenonHelp.py, and related style/resource code. Use PyQt6 APIs, including QAction from QtGui and scoped enums. Remove runtime PyQt5 dependencies and obsolete generated resource imports where necessary.

2. Organize the main menu into clear File, Run, View, and Help groups. Preserve actions for loading/saving settings, preferences/defaults, image export, quit, redraw, stop, animation, benchmark, parameter keyboard controls, reset, bifurcation mode, full screen, axis scale, zoom out, help, and about. Add logical separators, checkable state for toggle actions, tooltips/status tips, and standard or documented keyboard shortcuts. Do not leave duplicate or conflicting shortcuts.

3. Use a coherent Qt Fusion application style and a restrained palette derived from the active theme. Provide readable menu, menu-bar, dialog, button, input, and status-bar colors in light and dark modes. Avoid a global font-size stylesheet or a delayed timer that changes menu colors after startup. Use consistent margins, spacing, alignment, and minimum sizes.

4. Rebuild the settings layouts with QFormLayout/QGridLayout or equivalent maintainable layouts and clearly labeled General, Bifurcation map, Animation, and Calculation sections. Use grouped related controls, sensible spin-box ranges and steps, accessible labels/buddies, and useful tooltips. Keep OpenCL controls visibly disabled with an explanation when support is unavailable; provide a scrollable device list when devices exist.

5. Make dialog transaction semantics correct: editing controls must not mutate the parent settings until OK is accepted. Cancel and Escape must discard edits. OK must validate axis ordering and numeric ranges, apply all values atomically where practical, restart/recalculate only when needed, and close. Preserve the separate axis-scale dialog behavior and its validation.

6. Keep the Hénon plot itself visually dominant and avoid unnecessary UI clutter. Do not remove calculation, animation, orbit, or OpenCL functionality to simplify the interface.

## Acceptance criteria

- The application compiles and starts with PyQt6 in the provided virtualenv.
- Every legacy menu action remains reachable and connected to the correct behavior.
- Menus and settings dialogs have consistent spacing, colors, labels, and keyboard behavior in both available desktop themes where practical.
- Cancel leaves settings unchanged; OK applies valid settings; invalid axis ranges are rejected or corrected with feedback.
- Missing OpenCL support is explained without disabling the rest of the settings dialog.
- Run compile/import checks and an offscreen widget smoke test if possible. Report any visual checks that require a physical display as not run.
