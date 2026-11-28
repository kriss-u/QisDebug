# Installing QisDebug

QisDebug is published on [PyPI](https://pypi.org/project/qisdebug/).

> **The 1.0 rewrite is in progress.** The `rewrite/1.0` branch records runs
> and reports findings; the GUI and MCP server are not built yet. To use a released version, install 0.2 with
> `pip install "qisdebug<1"`; its install guide is the
> [0.2.0 INSTALL.md](https://github.com/kriss-u/QisDebug/blob/v0.2.0/INSTALL.md).

## Requirements

- Python >= 3.10
- [Qiskit](https://www.ibm.com/quantum/qiskit) >= 2.0

## From PyPI

A virtual environment is strongly recommended:

```bash
python -m venv .venv
source .venv/bin/activate      # .venv\Scripts\activate on Windows
pip install qisdebug
```

### Optional extras

The base install holds everything needed to record a run and get findings:
`qiskit`, `numpy` and `pydantic`. That includes the CLI, assertions and the
`pytest --qisdebug` plugin. Each extra adds one surface or capability:

| Extra | Adds | Enables | Status |
| --- | --- | --- | --- |
| `mcp` | `mcp>=2,<3` | The `qisdebug-mcp` server for coding agents | available |
| `pretty` | `rich` | Colour and tables in CLI output | defined; output still plain |
| `aer` | `qiskit-aer` | Aer as the shadow simulator for wider circuits | defined; Aer not used yet |
| `gui` | `pywebview`, `matplotlib`, `pygments` | The native findings window | planned |
| `qcec` | `mqt.qcec` | Equivalence checks for large circuits | planned |
| `all` | every defined extra | | available |

A command that needs a missing extra prints the `pip install` line to run and
exits with code 2, instead of failing with a traceback. For example,
`qisdebug-mcp` without the `mcp` extra prints
`pip install "qisdebug[mcp]"`.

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
