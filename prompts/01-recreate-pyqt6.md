# Prompt 01: Recreate Henon with PyQt6

You are starting a new coding session with an empty context window. This prompt is self-contained. Implement a working, maintainable PyQt6 version of the Henon application in the repository; do not merely write another plan.

## Repository and environment

The workspace is C:\git\Henon. The legacy application is in Henon/, with Henon/Main.py as the entry point. MainGui.py owns the main window and settings, HenonWidget.py handles display and zoom selection, HenonCalc.py implements the CPU/multiprocessing backend, HenonCalc2.py implements the optional OpenCL backend, and HenonUpdate.py coordinates updates. Henon/old/ is historical reference code and is not required at runtime.

Use the provided virtual environment, not a system Python. On Windows its interpreter is .venv\Scripts\python.exe; on other platforms it is .venv/bin/python. The inspected environment contains NumPy and PyQt6. pyopencl is not installed in that environment, so do not assume it is available and do not make it a required dependency. Existing run scripts may contain obsolete hard-coded Python paths; update them or document the correct invocation.

## Required behavior

Preserve the useful functionality of the legacy program while modernizing its implementation:

- Render the Henon attractor with the standard recurrence x[n+1] = 1 + y[n] - a*x[n]^2 and y[n+1] = b*x[n].
- Support parameter changes, area-selection zoom, zoom-out/history, reset view, full-screen mode, image export, and settings save/load/default actions.
- Preserve parameter animation, benchmark mode, keyboard controls, bifurcation/orbit-map mode, and the available axis and initial-condition settings.
- Keep a functional CPU backend as the default. Retain an optional OpenCL backend for normal and orbit calculations, including device selection and useful error reporting, but never prevent CPU startup when pyopencl or an OpenCL device is unavailable.
- Use only libraries confirmed in the environment for required functionality: NumPy and PyQt6. Use the standard library for tests or other supporting code. Do not add a mandatory GUI, plotting, or OpenCL dependency.

## Implementation plan

1. Inspect the current code and establish a baseline. Identify active PyQt5 imports, removed Qt APIs, numerical dtype problems, stale worker processes, unsafe shared-state signaling, and settings/rendering edge cases. Keep old/ as reference unless a deliberate cleanup is justified.

2. Migrate to PyQt6 throughout the active application. Update imports and scoped enums, QAction ownership, event-loop methods, desktop geometry, keyboard/mouse enums, dialog button flags, and image formats as needed. Remove runtime dependence on PyQt5, including generated resource modules. Make imports work both from the repository root and through the documented entry point.

3. Introduce a clear settings model with one source of defaults, validation, and serialization. Keep settings changes isolated until OK is accepted. Support Unicode paths and handle malformed or incompatible files with a useful message. Prefer safe serialization such as JSON; if legacy files must remain readable, isolate any legacy import and do not load untrusted pickle data implicitly.

4. Separate the Henon iteration and pixel-mapping logic from GUI and worker orchestration where practical. Use contiguous NumPy arrays, explicit dtypes, reusable buffers, and vectorization where it improves performance without changing the intended stochastic behavior. Audit boundary calculations, zero/invalid dimensions, overflow, and image strides. Replace removed NumPy aliases such as np.bool with appropriate explicit types such as np.bool_.

5. Make calculation lifecycle robust. Use Qt signals for communication to the GUI thread, avoid GUI operations inside worker threads, and provide deterministic cancellation, joining, and cleanup on redraw, stop, mode changes, and window close. Avoid busy waiting and unbounded process/thread accumulation. Ensure repeated starts and stops do not leave orphaned workers.

6. Keep OpenCL truly optional and lazily initialized. Handle missing pyopencl, no platforms/devices, context creation failures, and kernel compilation failures without a traceback or loss of CPU functionality. Reuse OpenCL buffers where safe, use explicit host/device dtypes, and report fallback to CPU clearly. If OpenCL cannot be tested in this environment, test and document the no-OpenCL path rather than claiming GPU validation.

7. Make rendering reliable. Preserve QImage buffer lifetime, initialize the complete color table, use correct byte strides and dimensions, handle high-DPI/resizing and supersampling, and ensure exported images match the displayed view. Debounce expensive resize recalculation.

8. Modernize the main menu and settings interface as part of the rebuild: use a coherent Fusion-based light/dark-friendly palette, consistent spacing and typography, menu separators, standard shortcuts, checkable toggle actions, grouped settings tabs/forms, clear labels and tooltips, and properly connected OK/Cancel controls. A focused follow-up prompt, prompts/02-modernize-ui.md, contains additional UI requirements.

9. Update README.md and launch scripts to describe the PyQt6 entry point and virtualenv usage. Add standard-library unittest coverage where feasible for recurrence/mapping, settings validation and round trips, optional OpenCL import behavior, and CPU smoke tests. Do not require a physical display or an OpenCL device for the automated suite.

## Acceptance criteria

- Active application code imports and runs with PyQt6 and the provided virtualenv; no active PyQt5 dependency remains.
- The application starts, renders an initial attractor, and remains responsive while calculations run.
- CPU redraw, stop, restart, zoom, animation, orbit mode, benchmark, full-screen, settings, and image export work without regression.
- Settings dialogs apply only on acceptance, validate ranges and axis ordering, and save/load Unicode paths safely.
- Missing pyopencl or OpenCL devices produce a clean CPU fallback with an understandable status/message.
- Repeated calculation lifecycle operations and application close do not leave workers running.
- Automated tests pass using the provided interpreter, and the final response lists exact commands and results, including any untested OpenCL behavior.

## Validation commands

From C:\git\Henon, use commands such as:

    & .venv\Scripts\python.exe -m compileall -q Henon
    & .venv\Scripts\python.exe -m unittest discover -s tests -v

Run the documented application entry point for an interactive smoke test, or use an offscreen Qt test harness for non-interactive validation. Do not claim success based only on inspection; execute the checks that are possible and report any limitations.
