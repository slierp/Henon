Hénon
=====

A Python program for exploring the Hénon attractor. For an explanation of what the Hénon attractor is please see <a href="http://en.wikipedia.org/wiki/H%C3%A9non_map">Wikipedia</a>.

<b>How to use the program</b>

With this program you can draw the Hénon attractor and interact with it in various ways. You can zoom in by selecting an area, vary the Hénon parameters manually (or with the arrow keys) and even make animations with them. The functionality is demonstrated in a <a href="https://youtu.be/42oeboRGqTo">Youtube video</a>. There is a help function included that explains in more detail how to use the program.

<b>Multithreading support</b>

The program uses the Python multiprocessing module for CPU multithreading support. The Hénon calculation is started in several worker processes simultaneously using slightly different starting conditions in order to speed up the overall calculation. When zooming in the program increases the maximum iteration threshold in order to generate the required level of detail.

<b>OpenCL support (optional)</b>

Further multithreading support for CPU and GPU is available through OpenCL. The Python module PyOpenCL is used to enable this feature; it is an optional dependency — without it the application automatically uses the CPU backend. Further details on how to use it are available in the help function of the program.

<b>Running</b>

The application requires Python 3.10+ and the packages in ``requirements.txt``.
Install the full dependency set, including the optional OpenCL backend and
pytest, into the project virtual environment:

    .venv\Scripts\python.exe -m pip install -r requirements.txt  (Windows)
    .venv/bin/python -m pip install -r requirements.txt          (Linux/macOS)

For a CPU-only installation, omit the ``pyopencl`` line from the requirements
file. Using the project virtual environment to launch the application:

    run-win.bat            (Windows)
    ./run                  (Linux/macOS)

or directly:

    .venv\Scripts\python.exe Henon\Main.py     (Windows)
    .venv/bin/python Henon/Main.py             (Linux/macOS)

Settings are stored as JSON (File → Save/Open settings) in UTF-8 ``.henon``
files. Legacy pickle-based ``.conf`` files are not supported.

<b>Tests</b>

    .venv\Scripts\python.exe -m pytest -q

The same tests can be run without pytest:

    .venv\Scripts\python.exe -m unittest discover -s tests -v

<b>Sidenote</b>

This program is a re-implementation of an old Visual C++ program. The installer of that program is still functional up until Windows 7 at least. The old installer is available as the first release.
