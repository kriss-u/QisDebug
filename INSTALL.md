# Installing QisDebug

QisDebug is published on [PyPI](https://pypi.org/project/qisdebug/).

> **1.0 is in beta.** `pip install --pre qisdebug` installs the 1.0
> pre-release; without `--pre`, pip installs the newest stable release. 0.2
> stays available with `pip install "qisdebug<1"`; its install guide is the
> [0.2.0 INSTALL.md](https://github.com/kriss-u/QisDebug/blob/v0.2.0/INSTALL.md).

## Requirements

- Python >= 3.10
- [Qiskit](https://www.ibm.com/quantum/qiskit) >= 2.0

## From PyPI

A virtual environment is strongly recommended:

```bash
python -m venv .venv
source .venv/bin/activate      # .venv\Scripts\activate on Windows
pip install --pre qisdebug
```

### Optional extras

The base install holds everything needed to record a run and get findings:
`qiskit`, `numpy` and `pydantic`. That includes the CLI, assertions and the
`pytest --qisdebug` plugin. Each extra adds one surface or capability:

| Extra | Adds | Enables |
| --- | --- | --- |
| `gui` | `pywebview`, `pygments`, `matplotlib`, `pylatexenc` | `qisdebug run --gui` and `show --gui`: the window, with source highlighting, Bloch spheres and Qiskit's circuit drawing |
| `tui` | `textual` | `qisdebug run --tui` and `show --tui`: the same view in a terminal, for machines without a display |
| `mcp` | `mcp>=2,<3` | The `qisdebug-mcp` server for coding agents |
| `pretty` | `rich` | Colour in terminal output (only on a terminal, and never with `NO_COLOR` set) |
| `aer` | `qiskit-aer` | Scripts that use Aer; qisdebug records Aer runs like any other backend |
| `all` | every extra above | |

Without an extra, the feature that needs it tells you so and nothing else
changes:

| Missing | What happens |
| --- | --- |
| `gui` | `--gui` prints `pip install "qisdebug[gui]"` and exits 2. With pywebview but without matplotlib or pylatexenc, the window opens and its Bloch and drawing tabs say what to install. With no display (Linux without `DISPLAY` or `WAYLAND_DISPLAY`, or an SSH session), `--gui` says so and points to `--tui`. |
| `tui` | `--tui` prints `pip install "qisdebug[tui]"` and exits 2. |
| `mcp` | `qisdebug-mcp` prints `pip install "qisdebug[mcp]"` and exits 2. |
| `pretty` | Output is plain text, sized to the terminal. |
| `aer` | Nothing: qisdebug's own simulation uses Qiskit's `Statevector`. |

On Linux, pywebview needs a GUI toolkit: install its GTK or Qt backend as
described in the [pywebview installation guide](https://pywebview.flowrl.com/guide/installation.html).
On macOS and Windows it uses the system's web view and needs nothing else.

## From source

```bash
git clone https://github.com/kriss-u/QisDebug.git
cd QisDebug
git switch rewrite/1.0
pip install -e ".[dev]"        # test, lint and release toolchain
pip install -e ".[docs]"       # Sphinx toolchain for building documentation
```

## Verifying the install

```bash
qisdebug doctor
```

It prints the installed versions, whether the `QISDEBUG=1` startup hook fires
in this interpreter, and whether each hook layer attaches to the installed
Qiskit. The startup hook is a one-line `qisdebug.pth` file the package places
in `site-packages`; it does nothing unless `QISDEBUG` is set. If it does not
fire, `qisdebug run` still works by starting the session itself.

## Running the test suite

```bash
pip install -e ".[dev]"
pytest
```

## Building the documentation locally

```bash
pip install -e ".[docs]"
cd docs
make html
```

Open `docs/_build/html/index.html` in a browser.

## Uninstalling

```bash
pip uninstall qisdebug
```
