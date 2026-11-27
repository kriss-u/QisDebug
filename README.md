# QisDebug

[![PyPI](https://img.shields.io/pypi/v/qisdebug)](https://pypi.org/project/qisdebug/)
[![Python versions](https://img.shields.io/pypi/pyversions/qisdebug)](https://pypi.org/project/qisdebug/)
[![Release](https://github.com/kriss-u/QisDebug/actions/workflows/release.yml/badge.svg)](https://github.com/kriss-u/QisDebug/actions/workflows/release.yml)
[![Documentation](https://readthedocs.org/projects/qisdebug/badge/?version=stable)](https://qisdebug.readthedocs.io)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23373538.svg)](https://doi.org/10.5281/zenodo.23373538)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/kriss-u/QisDebug/blob/main/LICENSE)

<!-- docs-intro-start -->

A findings-first debugger for [Qiskit](https://www.ibm.com/quantum/qiskit).

> **Status: 1.0 rewrite in progress.** Recording works on this branch:
> `QISDEBUG=1`, `qisdebug run` and `qisdebug.start()`/`end()` write a run file
> holding every circuit, gate (with the source line that added it),
> transpile and execution. Analysis, and so findings, arrive in the next
> stage; until then `qisdebug dump` shows what was recorded. For a released
> version, install `pip install "qisdebug<1"` (0.2), documented in the
> [0.2.0 README](https://github.com/kriss-u/QisDebug/blob/v0.2.0/README.md).

QisDebug 0.2 recorded everything that happened to a circuit (every gate,
transpiler pass and simulator state) and let you replay it. Replay turned out
not to find bugs: the record was complete, but nothing in it said which event
was wrong. QisDebug 1.0 keeps the recording and changes what you get from it:
a short list of **findings**. Each one says what looks wrong, shows the
numbers behind it, and points to the line of your own Python code that caused
it.

<!-- docs-intro-end -->

<!-- docs-guide-start -->

## What 1.0 will do

Recording (the first subsection) is implemented; everything after it is
**planned, not yet implemented**. The full design is in
[`docs/designs/qisdebug_1_0_design.md`](https://github.com/kriss-u/QisDebug/blob/rewrite/1.0/docs/designs/qisdebug_1_0_design.md),
and the brainstorm that led to it is in
[`docs/designs/qisdebug_1_0.md`](https://github.com/kriss-u/QisDebug/blob/rewrite/1.0/docs/designs/qisdebug_1_0.md).

### Recording without changing your code

Three ways to record a run, all leading to the same single session:

```bash
QISDEBUG=1 python script.py        # your normal command, with one variable set
qisdebug run script.py [args]      # or: qisdebug run -m module [args]
```

```python
import qisdebug

qisdebug.start()                   # optional, for part of a script or a notebook
# ... your existing Qiskit code, unchanged ...
qisdebug.end()
```

Recording never changes the circuit, options or job your backend receives,
and never sends extra jobs to hardware. When the script ends, qisdebug writes
one run file under `.qisdebug/runs/` and your program exits. Analysis will run
in a separate process, so it never slows your program down. Add `.qisdebug/`
to your project's `.gitignore`.

```bash
qisdebug dump                      # the newest run, as JSON
qisdebug doctor                    # versions, the startup hook, and which hook layers attach
```

### Findings that point at code

Each recorded gate carries the source line and call path that added it.
After the run, checks look for problems:

- **Structure rules that need run-time facts**, for example: a `compose()`
  result that was never used, `measure_all()` added over existing classical
  bits, a gate after a qubit's final measurement, a measured qubit that no
  gate touched, positional `assign_parameters` in a different order than
  Qiskit binds, or an Estimator observable used without `apply_layout`.
- **Built vs executed**: running an older version of a circuit than the one
  you built, or a circuit transpiled for a different backend.
- **Your own result lookups**: reading a counts key whose ideal probability
  is about zero while the bit-reversed key holds the probability, which points
  to a bit-order mistake.
- **Expectations** from one-line assertions (`qisdebug.assert_state(...)`),
  a saved baseline run, or a coding agent.

```text
qisdebug: 1 problem, 1 warning, 2 checks skipped
PROBLEM  bell.py:27  counts["01"] has ideal probability 0; "10" has 0.50 (bit order?)
WARNING  bell.py:14  qubit 2 is measured but no gate acts on it
skipped  exact vs sampled for 'qft': mid-circuit measurement
```

**What it will not catch on its own:** a circuit that is wrong but valid,
such as `crz` where `cp` was meant. The program does exactly what the code
says, so qisdebug needs an assertion, a known-good baseline, or an agent that
knows the intended algorithm.

### Looking at findings

- `qisdebug show` prints findings and coverage. `--finding N` and
  `--at FILE:LINE` print the source, the circuit around it, and the state at
  that point. Every command takes `--json`.
- `qisdebug show --gui` opens a native window (pywebview) with three panes
  (findings, your source, and the circuit and state) that all follow one
  cursor. No HTML files or browser tabs are involved.
- An MCP server with six findings-first tools, and a skill document, let
  coding agents run scripts, read findings and check expectations.

Run files never contain credentials. Tokens in arguments, environment
variables or service objects are redacted when the file is written.

### Planned install

```bash
pip install qisdebug               # recording, checks, CLI, assertions, pytest plugin
pip install "qisdebug[gui]"        # native window (pywebview, matplotlib, pygments)
pip install "qisdebug[mcp]"        # qisdebug-mcp server for coding agents
pip install "qisdebug[pretty]"     # colour in CLI output (rich)
pip install "qisdebug[aer]"        # Aer as the shadow simulator for wider circuits
pip install "qisdebug[qcec]"       # equivalence checks for large circuits (MQT QCEC)
pip install "qisdebug[all]"
```

<!-- docs-guide-end -->

## Development

```bash
pip install -e ".[dev]"
pre-commit install
pytest
```

Work happens on the `rewrite/1.0` branch, in the stages listed in the design
document's implementation plan. Pushes to `main` and `beta` publish releases,
so the rewrite is merged there only when a stage is ready to release. See
[CONTRIBUTING.md](https://github.com/kriss-u/QisDebug/blob/main/CONTRIBUTING.md).

## Documentation

The documentation is at [qisdebug.readthedocs.io](https://qisdebug.readthedocs.io).
To build it locally:

```bash
pip install -e ".[docs]"
cd docs
make html
```

## Prior art

[Qiskit Trebugger](https://github.com/TheGupta2012/qiskit-timeline-debugger)
logs transpiler passes and requires replacing the `transpile` call.
[MQT Debugger](https://mqt.readthedocs.io/projects/debugger) debugs OpenQASM
programs with assertions and a Debug Adapter Protocol server. CircInspect
provides step-through debugging for PennyLane. QisDebug attaches to
unmodified Python Qiskit code and covers construction, transpilation and
execution together.

## Citing

If QisDebug helps your research, please cite it. The metadata lives in
[`CITATION.cff`](https://github.com/kriss-u/QisDebug/blob/main/CITATION.cff),
so GitHub's "Cite this repository" button gives a ready-made BibTeX or APA
entry. The DOI [10.5281/zenodo.23373538](https://doi.org/10.5281/zenodo.23373538)
always resolves to the latest release.

```bibtex
@software{upadhyay_qisdebug,
  author  = {Upadhyay, Krishna},
  title   = {{QisDebug: Zero-Touch Instrumentation and Timeline Debugging for Qiskit}},
  doi     = {10.5281/zenodo.23373538},
  url     = {https://github.com/kriss-u/QisDebug},
  license = {MIT}
}
```

## License

MIT
