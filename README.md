# QisDebug

[![Qiskit Ecosystem](https://qisk.it/e-27d6b3ce)](https://qisk.it/e)
[![PyPI](https://img.shields.io/pypi/v/qisdebug)](https://pypi.org/project/qisdebug/)
[![Python versions](https://img.shields.io/pypi/pyversions/qisdebug)](https://pypi.org/project/qisdebug/)
[![Release](https://github.com/kriss-u/QisDebug/actions/workflows/release.yml/badge.svg)](https://github.com/kriss-u/QisDebug/actions/workflows/release.yml)
[![Documentation](https://readthedocs.org/projects/qisdebug/badge/?version=stable)](https://qisdebug.nepcodex.com/en/stable/)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23373538.svg)](https://doi.org/10.5281/zenodo.23373538)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/kriss-u/QisDebug/blob/main/LICENSE)

<!-- docs-intro-start -->

A findings-first debugger for [Qiskit](https://www.ibm.com/quantum/qiskit).

QisDebug records what happens to your circuits while your script runs
(construction, transpilation, execution) without changing your code, then
reports **findings**: short statements of what looks wrong, with the numbers
behind them and the line of your own Python code that caused it.

> **1.0 is a breaking release**: it replaces 0.2's API, CLI options and MCP
> tools, and needs Qiskit 2. See
> [what's new in 1.0](https://qisdebug.nepcodex.com/en/stable/whats-new.html)
> and the [migration guide](https://qisdebug.nepcodex.com/en/stable/migration.html);
> 0.2 stays available with `pip install "qisdebug<1"`.

QisDebug 0.2 recorded everything and let you replay it. Replay turned out not
to find bugs: the record was complete, but nothing in it said which event was
wrong. 1.0 keeps the recording and changes what you get from it.

<!-- docs-intro-end -->

<!-- docs-guide-start -->

## Quick start

```bash
pip install "qisdebug[gui]"     # or "qisdebug[tui]" for a terminal without a display
qisdebug run --gui script.py          # record it, then open the findings in a window
qisdebug run --tui script.py          # the same view, in the terminal
qisdebug run script.py                # just the verdict, as text
```

Real output from `qisdebug run buggy.py` on one of the bundled bug patterns
(`bench/patterns/p01_compose_not_inplace`):

```text
qisdebug: 3 circuits recorded, 12 checks run, 1 problem(s), 0 warning(s)
PROBLEM  S1  buggy.py:16  compose() returned a new circuit that is never used; the circuit it was
                          called on is unchanged
run file -> .qisdebug/runs/2026-11-28T07-57-26-897-buggy.qdrun
```

## Try it in your browser

[QisPlay](https://qisplay.nepcodex.com) ([source](https://github.com/kriss-u/QisPlay))
runs Python, Qiskit and Qiskit Aer in the browser, with no install, and
QisDebug runs there too. Before you use it, add **qisdebug** in QisPlay's
**Packages** panel: it is optional and not loaded until you add it. Once it
has installed, a **Debug** menu next to Run records the open file and opens
the findings window, and `qisdebug run main.py` works in QisPlay's console.

## Three ways to record, one session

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

`qisdebug.start(view="tui")` (or `"gui"`) also opens the run when the script
ends, so plain `python script.py` is all it takes; `end()` is then optional.
See [`examples/plain_python.py`](https://github.com/kriss-u/QisDebug/blob/main/examples/plain_python.py).

Recording never changes the circuit, options or job your backend receives,
and never sends extra jobs to hardware. When the script ends, qisdebug writes
one run file under `.qisdebug/runs/` and your program exits; the checks run
in a separate process. Add `.qisdebug/` to your project's `.gitignore`.

## What it finds

Every recorded gate carries the source line and call path that added it.
The checks then look for:

- **Structure mistakes that need run-time facts**: a `compose()` result that
  was never used, `measure_all()` over existing classical bits, a gate after a
  qubit's final measurement, a classical bit overwritten, a measured qubit no
  gate touched, positional `assign_parameters` in a different order than
  Qiskit binds, an Estimator observable used without `apply_layout`.
- **Built vs executed**: running an older version of the circuit than the one
  you built, a circuit transpiled for a different backend, and an ideal
  simulator returning an outcome your circuit cannot produce.
- **Your own result lookups**: reading a counts key that has no probability
  while its bit-reversed twin has it all, the classic bit-order mistake.
- **Your expectations**: assertions in your code, and expected states written
  by you or a coding agent.

A check that could not run says why (`skipped P3 noisy or non-ideal
backend`) instead of passing silently. The
[rule catalogue](https://qisdebug.nepcodex.com/en/stable/rules.html) lists
every rule, the fact it needs and its known false positives.

## What it will not find on its own

A circuit that is wrong but valid, such as `crz` where `cp` was meant, does
exactly what the code says. No rule can know you meant something else.
QisDebug needs to be told what the circuit should do, with an assertion:

```python
qisdebug.assert_state(qc, expected, label="phase kickback")
```

```text
PROBLEM  E1  bug_1.py:36  assert_state 'phase kickback' failed: fidelity with the expected state is
                          0.2134 (needs at least 0.999999)
```

or with expected states at a few lines, which `--expect` narrows down to
the first line where the circuit departs from them:

```bash
qisdebug run --expect examples/phase_estimation_expectations.json examples/phase_estimation_bug.py
```

```text
PASS     _qpe.py:28 (eval in superposition, target |1⟩)  fidelity 1.0000
FAIL     phase_estimation_bug.py:32#1 (phase kicked back onto eval[0])  fidelity 0.8536
...
1 passed, 3 failed, 0 skipped; first failing: phase_estimation_bug.py:32#1
```

An assertion costs one check when nothing is recording, so it can stay in
your code. `#1` names the first turn of the loop on that line.

## Reading a run

![QisDebug showing a failed assertion, its source line, the circuit at that point, and the state probabilities](https://raw.githubusercontent.com/kriss-u/QisDebug/main/docs/images/qisdebug-window.png)

- **The window**, `qisdebug run --gui script.py` (or `qisdebug show --gui`
  for an earlier run), has three panes that follow one cursor: the
  findings, your source, and the circuit with the state after the cursor.
  Click a finding, a source line or a gate to move the cursor; the arrow
  keys step by instruction (left, right), up and down go to the previous or
  next source line with an instruction marker or a finding, and `[` `]` skip
  a whole function's gates at once. The state pane shows probabilities with the bit order
  labelled, the amplitudes, Bloch spheres and Qiskit's own drawing.
  **Rerun** runs the script again and switches to the new run. The window
  opens at once and fills in when the checks finish. It uses your operating
  system's own web view (pywebview); no HTML file or browser tab is
  involved. Selecting text copies it, and the copy icon in each pane's corner
  copies a finding or the state as text, or the circuit as a picture.
  **Compare** beside the circuit picker opens two circuits from the same run.
  Each side shows its recorded outcomes when available and the state at its cursor.
- **The terminal view**, `qisdebug run --tui script.py` (or `qisdebug show
  --tui`), is the same three panes and keys for machines without a display,
  such as an SSH session or a container. The circuit is drawn in text and
  the state as bars and a table; `n` jumps to the next finding, `p` to the
  next circuit, `r` reruns, and Tab moves into the findings or runs list.
  Selecting text with the mouse copies it; the **⧉ copy** links copy the
  circuit (as a picture), the finding and the state. Press `C` to choose
  another circuit to compare with the current one.
- **Text reports**: `qisdebug show` prints the verdict; `--finding S1-1` one
  finding with its evidence, source, circuit and state; `--at file.py:16` the
  same for any line. Every command takes `--json`. These are for scripts,
  CI and agents; the two views above need none of them.
- `qisdebug runs` lists recorded runs. `qisdebug diff RUN_A RUN_B` reports
  changed instructions and sampled outcomes across runs. Use
  `qisdebug compare RUN LEFT RIGHT` to compare two circuits by name or ID
  within one run.
- `pytest --qisdebug` records each test into its own run file; a failing
  test's report lists its problem findings.

## Coding agents

`qisdebug-mcp --root PROJECT` (the `mcp` extra) serves
tools for recording, inspection, and comparison. Use `diff_runs` for two
runs and `compare_circuits` for two circuits in one run. Replies stay under
about 8 KB, never include full statevectors,
and scripts outside the root are refused. The skill that ships with the package teaches an agent the workflow: it
uses these tools when they are connected, and `qisdebug ... --json` from a
shell otherwise. `qisdebug skill install --agent claude` (or `codex`,
`antigravity`; `--global` for all projects) puts it where the agent looks. See the
[agents guide](https://qisdebug.nepcodex.com/en/stable/agents.html).

## Secrets

Run files never contain credentials. Tokens in arguments, environment
variables or service objects are redacted when the file is written, and
source shown by any surface is scrubbed again when it is read. There is no
switch to turn this off.

## Install

```bash
pip install qisdebug           # recording, checks, CLI, assertions, pytest plugin
pip install "qisdebug[gui]"    # the window
pip install "qisdebug[tui]"    # the terminal view
pip install "qisdebug[all]"    # every extra
```

| Extra | Adds |
| --- | --- |
| `gui` | the window (`pywebview`, `pygments`, `matplotlib`, `pylatexenc`) |
| `tui` | the terminal view (`textual`) |
| `mcp` | the `qisdebug-mcp` server for coding agents |
| `pretty` | colour in terminal output (`rich`) |
| `aer` | Qiskit Aer, for scripts that use it |

A command that needs a missing extra prints the `pip install` line and exits
with code 2. See [INSTALL.md](https://github.com/kriss-u/QisDebug/blob/main/INSTALL.md).

<!-- docs-guide-end -->

## How it works

QisDebug does not step through your code or match it against a list of
patterns. It wraps a few Qiskit calls, records what they did while your
script runs as usual, and runs its checks on that record afterwards, in a
separate process.

```mermaid
flowchart LR
    subgraph run["Your script's process"]
        script["Your script, unchanged"] --> hooks["Hooks on Qiskit calls:<br/>building, transpile, run,<br/>result reads"]
        hooks --> recorder["Recorder:<br/>instructions with their source line,<br/>lineage, executions, reads"]
    end
    recorder --> runfile[("Run file (.qdrun),<br/>secrets redacted")]
    subgraph analysis["Analysis, in another process"]
        analyzer["Analyzer"] --> checks["Checks:<br/>S structure, P what ran,<br/>C result reads, E expectations"]
        checks <--> shadow["Shadow simulation<br/>of the recorded circuits"]
    end
    runfile --> analyzer
    checks --> findings[("Findings and coverage,<br/>added to the run file")]
    findings --> surfaces["CLI, window, terminal view,<br/>MCP server for agents"]
    corpus["Pattern corpus<br/>(bench/patterns):<br/>buggy and fixed scripts"] -.->|tests every check| checks
```

- **Hooks** only observe: they never change a circuit or submit an extra
  job. Each recorded instruction keeps the line of your code that added it,
  which is where a finding points.
- **Checks** are plain functions over the record. Some need only recorded
  facts (a counts key your code read); others ask the shadow simulation for
  the exact state or distribution of a recorded circuit. Each one ends as
  ok, a finding, or skipped with a reason.
- **The pattern corpus** is not used at run time. Each pattern is a buggy
  and fixed script pair with the finding it should produce; the tests run
  QisDebug on both.
- **Packages**: `qisdebug.core` (recording, run file, analyzer and the checks
  that need no SDK) never imports Qiskit; `qisdebug.qiskit` is the adapter
  (hooks, simulation, Qiskit-specific checks); the surfaces only read run
  files. A Cirq adapter would plug in beside the Qiskit one.

## Development

```bash
pip install -e ".[dev]"
pre-commit install
pytest
```

Work happens on short-lived branches off `main`. Pushes to `main` and `beta`
publish releases: a change goes to `beta` first when it should be tried as a
pre-release, and to `main` when it is ready. See
[CONTRIBUTING.md](https://github.com/kriss-u/QisDebug/blob/main/CONTRIBUTING.md).

## Documentation

See the [release documentation](https://qisdebug.nepcodex.com/en/stable/) and
[What’s new](https://qisdebug.nepcodex.com/en/stable/whats-new.html).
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
  title   = {{QisDebug: Findings-First Debugging for Qiskit}},
  doi     = {10.5281/zenodo.23373538},
  url     = {https://github.com/kriss-u/QisDebug},
  license = {MIT}
}
```

## License

MIT
