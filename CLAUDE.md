# QisDebug: Findings-First Debugger for Qiskit

## Project Overview

QisDebug is a debugging tool for Qiskit. It records what happens to a user's
circuits at run time (construction, transpilation, execution) without
changing their code, then reports **findings**: short statements of what
looks wrong, with the numbers behind them and the line of the user's own
Python code that caused it.

0.2 recorded everything and offered replay. Its author used it on real code
and found that replay "doesn't help me identify any bugs": the record was
complete, but nothing said which event was wrong. 1.0 is a rebuild around
findings. It broke the 0.2 API and shipped as 1.0.0 (2026-11-29), after
four `1.0.0bN` pre-releases.

The audience is anyone writing Qiskit code who suspects a bug in their
circuits, transpilation or simulation, and coding agents asked to find such
a bug. Qiskit is the first SDK; Cirq is the intended second, so the core must
not depend on Qiskit types. The project is meant to be used by other
researchers and to support a thesis and a tool paper, so it has to be a real,
maintained library, not a demo.

## Status

1.0.0 is released; it was built in stages on the `rewrite/1.0` branch.
Stages 0 (pattern corpus), 1 (recording core), 2 (shadow
simulation, analyzer, rules S1-S7, P1-P4, C1), 3a (assertions and E1,
`core.query`, `qisdebug check`/`runs`/`diff`/`show --finding`/`--at`, the
6-tool MCP server, the skill, `pytest --qisdebug`), 3b (the pywebview
window, `show --gui`, colour through `rich`, findings parity tests, ported
examples, the 1.0 docs) and 3c (the Textual terminal view, `run --gui/--tui`,
`run --expect`, `core.viewer`) are done and released as `1.0.0b1`. Stage 4
(P5 transpile equivalence, E2 baseline with `run --save-baseline` /
`--baseline` / `--baseline-run`, the baseline picker in both views)
followed and shipped in `1.0.0`. Work after 1.0 adds checks and fixes on
branches off `main`.
The source of truth for the design is:

- `docs/designs/qisdebug_1_0_design.md`: the design document, including the
  "Interfaces fixed by this plan" section and a per-stage list of every file
  to create, change or delete
- `docs/designs/qisdebug_1_0.md`: the brainstorm brief, holding the full rule
  catalogue, redaction rules, GUI/CLI specification, MCP tools and packaging

When this file and the design document disagree, the design document wins;
update this file to match.

Releases run on pushes to `main` and `beta` only. Work happens on branches
off `main`; it goes to `beta` for a pre-release (bring `beta` up to date
with `main` first) and to `main` for a release.

## Core Design

### Recording starts in one of three ways, all into one session

- `QISDEBUG=1 python script.py`: a one-line `qisdebug.pth` in `site-packages`
  starts a session at interpreter start, only when the variable is set. It
  prints `qisdebug: recording (QISDEBUG=1) -> <path>` to stderr.
- `qisdebug run script.py [args]` / `qisdebug run -m module [args]`: runs the
  script in a child process with `QISDEBUG=1`, then analyses the run in the
  parent and prints the verdict.
- `qisdebug.start()` / `qisdebug.end()` in code: flat calls, optional, for
  part of a script or a notebook. There is no `with` block in the primary
  pattern, because removing one means re-indenting user code.

There is **one session per process**. `start()` while recording does nothing.
Nothing is patched on `import qisdebug`. Leftover assertions must never turn
recording on. Child processes that inherit `QISDEBUG=1` do not record
(`QISDEBUG_PID` marker).

### Recording never changes the user's job

Hooks observe calls and record what they see. They never insert instructions,
change options, or submit extra jobs, and never contact hardware. Reference
results (exact probabilities, the state at an op, equivalence) come from a
**shadow simulation** of the recorded circuit, run outside the user's process.

Every recorded op carries its **source location**: file, line, function, and
up to 4 parent user frames, found by walking `sys._getframe()` and skipping
qiskit, qiskit_aer, qisdebug, numpy and stdlib frames. Circuits get program
ids and versions. `copy`, non-in-place `compose`/`assign_parameters`,
`inverse`, `power` and `transpile` create new program ids linked by lineage
edges.

### One file per run, analysed in a separate process

- At session end the recording is written to one gzip JSON file,
  `.qisdebug/runs/<timestamp>-<script>.qdrun`, written to a temporary name and
  then renamed. The user's program then exits. It never runs checks.
- Analysis (`qisdebug analyze RUN`) runs in a detached process started at
  session end, in the `qisdebug run` parent, or in the first reader (CLI,
  GUI, MCP) that finds no findings yet. Whichever comes first does the work,
  claiming `<run>.analyzing`. Findings are added by atomic replace.
- There is no default time limit. Exact simulation is capped by memory (a
  quarter of available memory unless `max_sim_memory` is set), not by a fixed
  qubit count. Anything over the cap is `skipped: too large`, never passed.

### Checks and findings

Checks are plain functions in a registry, returning findings or a skip
reason. They come in four groups, and a check's id starts with its group's
letter: S, circuit structure (rules that need run-time facts); P, what ran
(built vs executed, impossible outcomes, transpile equivalence); C, reading
results (the user's own result lookups, bit order); E, your expectations
(assertions, a baseline run, or an agent). Every surface lists findings and
coverage under these group names. Every check ends as `ok`,
`problem` or `skipped (reason)`. There are no silent gaps. If nothing could
be checked, the verdict says so, never "no problems".

A new check starts with a pattern: a buggy/fixed pair in `bench/patterns/`
with its expected finding. qisdebug does not claim to catch wrong-but-valid
circuits without an expectation, and the docs say so.

### Secrets never reach a run file

The run writer is the only code that writes run files. It never records
environment variables (except `QISDEBUG_*`) or `repr()` of service, backend
or job objects. It redacts values under credential-like key names and
scrubs every string for token patterns. There is no switch to turn redaction
off. Source excerpts read for display are scrubbed again.

### Surfaces are thin readers

- The CLI (`argparse`), the GUI (pywebview, local assets, Preact via `htm`,
  no build step), the terminal view (Textual, the `tui` extra, for machines
  without a display) and the MCP server (6 findings-first tools) only call
  `core.query` (and, for the two interactive ones, `core.viewer`) over run
  files. They never compute findings.
- **Findings parity**: every finding, coverage entry and state view is
  reachable from all four, checked by golden-file tests. Interaction
  (clicking, stepping) is in the GUI and the terminal view only.
- `qisdebug run --gui` / `--tui` record a script and open the view in one
  command; nothing opens a window unless asked.
- No HTML file output of any kind. Some browsers block local HTML files.
- The GUI and the terminal view follow one cursor, a position in the run,
  across three panes: findings, source, and circuit and state. There are no
  watch, mark or breakpoint control rows.

### Package layout and import rules

`qisdebug.core` (SDK-neutral; stdlib, numpy, pydantic, packaging only) ←
`qisdebug.qiskit` (the adapter; the only package importing qiskit) ←
`qisdebug.cli`, `qisdebug.gui`, `qisdebug.tui`, `qisdebug.mcp` (never import
each other or the adapter). These rules are enforced by `import-linter`, and a CI job
imports `core` without qiskit installed.

## Build Order

Stages from the design document's implementation plan:

0. Pattern corpus (`bench/patterns/`) and project rules
1. Recording core: session, startup hook, recorder, source attribution,
   hooks, run file with redaction, `qisdebug run`/`dump`/`doctor`
2. Shadow simulation, analyzer (detached and reader fallback), structure,
   pipeline and read checks
3a. Assertions, `core.query`, the MCP server, skill, pytest plugin
3b. CLI and GUI
3c. Terminal view and one-command viewing → `1.0.0b1`
4. Baseline diff and transpile equivalence → `1.0.0`

Deferred: Cirq adapter, dynamic-circuit checks, ideal vs noisy, live pause,
DAP/SARIF, child-process recording, and a Bugs4Q evaluation for the thesis.

## Engineering Conventions

- Python >= 3.10, `qiskit>=2.0,<3`
- Keep the public API to as few functions as possible
- Never require the user to change their existing circuit building or
  execution code
- Write tests for each hook independently, since these are the most likely
  parts to break across Qiskit updates. Test checks against the pattern
  corpus.
- Every patch must check that the thing it is patching still exists before
  patching it. A missing target goes into the run's coverage record.
- Use Pydantic for anything validated or written to a run file. Use plain
  slotted records on the recording hot path and convert them once.
- All code must pass pylint and pyright clean before being considered done.
  When either flags something, find and fix the actual defect the warning is
  pointing at; do not silence it with a `# pylint: disable`/`# type: ignore`,
  a broadened type, or a rename/rewrite that only exists to dodge the
  checker. A suppression is only acceptable when the warning is a genuine
  false positive, and even then it needs a comment explaining why.
- The docs build runs with `fail_on_warning`; keep `sphinx -W` clean.

## Non Goals

- Live-pause breakpoints and stepping a running program
- Shipping a Cirq adapter in 1.0 (only the seams and a fake test adapter)
- Hardware-specific debugging, and any extra job on remote or hardware
  backends
- Exact checks for dynamic circuits (reported as `skipped: dynamic`)
- Any HTML file output
- Several concurrent sessions in one process, and recording child processes
- Multi-agent coordination features

## Prior Art

Qiskit Trebugger requires replacing the normal transpile call and only covers
the transpiler. MQT Debugger debugs OpenQASM programs (not Python SDK code)
with assertions and a Debug Adapter Protocol server. CircInspect supports
breakpoints for PennyLane. LintQ and QChecker are reported static checkers
for Qiskit (to verify). QisDebug's claim is that it attaches to unmodified
Python Qiskit code, covers construction through execution, and its checks use
run-time facts (resolved indices, lineage, what actually ran, the user's own
result lookups) that static tools cannot see.
