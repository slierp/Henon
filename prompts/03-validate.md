# Prompt 03: Validate and finish the PyQt6 Henon rebuild

You are in a new coding session with an empty context window. The task is to audit, test, and finish the PyQt6 Henon application in C:\git\Henon, not to write another implementation plan. Use the provided virtualenv: .venv\Scripts\python.exe on Windows or .venv/bin/python elsewhere. NumPy and PyQt6 are installed. pyopencl is not installed in the inspected environment and must remain optional.

## Starting point and scope

The legacy application was in Henon/, with Main.py as its entry point and separate CPU and optional OpenCL calculation modules. The expected result is a working PyQt6 application with a modern menu/settings interface, preserved Henon features, and a CPU backend that works without pyopencl. Inspect the current diff and source before changing anything; do not revert unrelated user changes.

## Validation and repair plan

1. Review the active modules for remaining PyQt5 imports/APIs, NumPy 2 dtype issues, broken settings transactions, rendering bounds/lifetime errors, and worker shutdown races. Fix confirmed defects rather than merely documenting them.

2. Run syntax and import checks using the provided interpreter, for example:

       & .venv\Scripts\python.exe -m compileall -q Henon
       & .venv\Scripts\python.exe -c "from PyQt6 import QtCore; import numpy; print(QtCore.PYQT_VERSION_STR, numpy.__version__)"

   Run any tests present with unittest discovery. If tests are absent, add focused standard-library tests for the Henon recurrence/pixel mapping, settings validation/round trips, and optional OpenCL import fallback where feasible.

3. Exercise a non-interactive Qt smoke test with QT_QPA_PLATFORM=offscreen when possible. Verify that the main window and settings dialogs can be constructed, actions are connected, and the application can start and close cleanly. Use an interactive smoke test only if a display is available; do not leave a blocking application process running as a test.

4. Test the CPU calculation path through redraw, stop, restart, zoom/reset, animation, orbit-mode switching, and window close. Check for orphaned processes/threads and unresponsive GUI behavior. Test settings save/load with Unicode paths and verify Cancel does not apply edits. Test PNG export and confirm that the exported image is valid and matches the current view.

5. Verify startup and settings behavior when pyopencl is absent. If OpenCL happens to be available in another environment, test device selection and normal/orbit kernels, including context or kernel-build failure fallback; otherwise explicitly mark OpenCL execution as untested. Never install pyopencl or require an OpenCL device just to make the suite pass.

## Acceptance criteria

- Compile/import checks and automated tests pass with the provided interpreter.
- The initial attractor renders and the main UI remains responsive.
- CPU start/stop/restart and close are clean; no workers are left behind.
- Menu/settings actions, Unicode settings paths, axis validation, animation, orbit mode, and image export behave as intended.
- Missing OpenCL support produces a clear CPU fallback rather than an import error or crash.
- Fix any failures found, rerun the affected checks, and report exact commands/results. Clearly list any manual or OpenCL tests that could not be performed.
