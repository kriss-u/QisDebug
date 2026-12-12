# User guide

This guide follows the situations qisdebug was built for, in order: finding
a bug in unchanged code, a bit-order misread, a circuit that is valid but
wrong, a regression after an edit, assertions left in shipped code, and
sharing a run that touched credentials.

## Recording a run

Any of these records one session and writes one run file to
`.qisdebug/runs/` (or `$QISDEBUG_DIR`) when it ends:

```bash
QISDEBUG=1 python script.py        # your usual command
qisdebug run script.py [args]      # also analyses at once and prints the verdict
qisdebug run -m package.module     # as python -m does
qisdebug run --gui script.py       # then opens the run in the window
qisdebug run --tui script.py       # or in the terminal view
```

qisdebug's own options (`--gui`, `--tui`, `--expect`, `--json`, `--dir`,
`--fail-on-findings`) can go before or after the script; every other
argument after the script is passed to it. If your script has an option
with one of those names, put its arguments after `--`, which passes the
rest to the script unchanged:

```bash
qisdebug run sweep.py --tui --shots 100      # --tui is qisdebug's, --shots 100 the script's
qisdebug run sweep.py --tui -- --json        # --json goes to the script
```

```python
import qisdebug

qisdebug.start()                   # record only what follows
...
qisdebug.end()                     # returns the run file's path
```

To see the run without any qisdebug command, name a view in `start()`; the
run opens in it when the script ends (at `end()`, or when the script exits
if there is no `end()`), and `python script.py` is all you type:

```python
qisdebug.start(view="tui")         # or "gui" for the window
```

`QISDEBUG=1 QISDEBUG_VIEW=tui python script.py` does the same without
editing the script. Under `qisdebug run`, its own `--gui`/`--tui` decide
and a `view` in the script is ignored. `examples/plain_python.py` is a
complete script that works this way.

Only one session runs per process: `start()` while recording does nothing.
Nothing is patched by `import qisdebug` alone, and child processes started
by your script are not recorded. When the session ends, your program exits
at once; the checks run in a separate process, and the first command that
reads the run waits for them if they have not finished.

```{image} _static/architecture.svg
:alt: Recording, run file, analysis, findings, views
```

`qisdebug doctor` prints the versions, whether the `QISDEBUG=1` startup hook
fires in this interpreter, and which hook layers attach to the installed
Qiskit.

## A bug in code you did not change

`bench/patterns/p01_compose_not_inplace/buggy.py` builds a Bell pair in a
helper and adds it with `qc.compose(bell_pair())`. The counts come back as
only `00`.

```bash
qisdebug run --gui buggy.py        # or --tui, or plain `qisdebug run` for text
```

The window opens on the finding, with line 16 highlighted and the circuit
missing its Bell pair. Plain `qisdebug run` prints the same verdict:

```text
qisdebug: 3 circuits recorded, 12 checks run, 1 problem(s), 0 warning(s)
PROBLEM  S1  buggy.py:16  compose() returned a new circuit that is never used; the circuit it was
                          called on is unchanged
```

`compose()` returns a new circuit unless `inplace=True`, so `qc` never got
the pair. For an earlier run, `qisdebug show --gui` (or `--tui`) opens the
newest one. Scripts and agents can get the same details as text:
`qisdebug show --finding S1-1` prints the finding with its evidence, the
source around line 16 with that line marked, the circuit around the
instruction and the state there.

### The window

The window has three panes that follow one **cursor**: a circuit and how
many of its instructions have been applied.

- **Findings** (left): open a finding to see its evidence and move to its line. The
  Coverage tab lists every check by name and group with its status (`ok: N
  checked`, `problem`, `n/a` when there was nothing to check, or `skipped:
  reason`); open one to see what it looks for and click the lines it examined.
  The Runs tab lets you open or compare other runs in the same directory
  and choose one as a baseline.
- **Source** (middle): labels beside the code preview the gates and
  measurements recorded at each line and identify their qubits. Hover over a
  line to highlight its gates in the circuit, or click a gate label to jump
  to the corresponding instructions. The source uses the same red and amber
  as the findings and circuit.
- **Circuit and state** (right): the circuit as recorded, drawn from the
  run, with gates after the cursor faded and the finding's gates shaded. A
  named parameter shows the value the run bound it to (`zeta=π/2`).
  Hover over a gate to highlight its visible source line, or click it to move
  the cursor after it. Wires use the register name and local bit index when
  recorded. Each classical register uses a double wire, with each measurement
  showing the destination bit index. When a circuit was built by
  several functions, the bar above it names them; click a name to collapse
  that function's gates into one box. The qubit names stay on the left while
  the circuit scrolls sideways or down. **Enlarge** shows the circuit over
  the whole window, still stepping and clickable; Esc closes it. Below, the
  state after the cursor: probabilities with the qubit order labelled,
  amplitudes, Bloch spheres and Qiskit's own drawing. For a long circuit,
  Qiskit's drawing shows the 40 instructions before the cursor and says
  which.

Open **?** in the header for the keyboard shortcuts. Left and right step one
instruction. Up and down jump between lines with recorded instructions or
findings, switching circuits when needed. **Rerun** runs the script
again with `qisdebug run` and switches to the new run; when a newer run of
the same script appears in the directory, a banner offers to open it. The
window opens before the checks finish ("Analysing the run…") and fills in
when they do. Drag the bars between the panes (and the one between the
circuit and the state) to resize them; double-click a bar to reset it.
On a narrow screen (a phone, a portrait tablet, or the window embedded in
a small frame, as in a browser build of Python) the panes do not fit side
by side: **Findings**, **Source** and **Circuit** buttons under the header
show one at a time, and **Go to line** on a finding switches to the source.

In the window header, **Color mode** offers **System**, **Light**, and
**Dark**. System follows the desktop appearance. The window and terminal
viewer share the preference in `.qisdebug/color-mode` alongside the run
directory. For a run outside a `.qisdebug` directory, the viewers use
`.qisdebug` in the current directory.

Selecting text copies it, as in a terminal: drag over a finding, the source
(the line numbers stay out) or the state, and a note says what was copied.
A drag that selects never moves the cursor. The copy icon in a pane's
corner copies it whole: on a finding's card, the finding as text (where,
what, the next step and the evidence); in the circuit's header, a picture of
Qiskit's drawing of the circuit up to the cursor, on white, ready to paste
into a document or a chat (the last 200 instructions of a longer one); in
the state's tab bar, the top amplitudes and each qubit's P(1) as text.

An E2 or P5 finding compares two circuits, and its card has **Compare
side by side**. That opens both over the whole window: for E2 the
baseline's circuit next to this run's, for P5 the circuit as built next to
the transpiled one. Each side shows its circuit, its exact outcomes and the
state at its cursor, and the top line says how far apart the outcomes are
and whether the two states agree there. Both cursors start just after the
gate the finding points at. For E2 the gates are aligned, so left and right
step both sides together (inside an edit the baseline side waits); for P5
they step the transpiled side, and a click on a gate moves that side. Esc
closes it.
To compare circuits in the same run, click **Compare** beside the circuit
selector and choose the two circuits. The comparison shows recorded shot
counts when available and labels ideal distributions. Each side has its own
instruction controls.
`qisdebug show RUN --finding ID` prints the same comparison in brief: each
side's circuit, the gate the finding points at there, its outcomes and the
state just after it, and the two states' fidelity (`--json` has it as
`comparison`).

### The terminal view

Without a display (an SSH session, a container, a remote cluster), use
`--tui` instead of `--gui`. It has the same three panes, cursor and keys,
drawn in the terminal (the `tui` extra, which needs Textual).

Press `t` to open **Color mode**. Use the arrow keys and Enter to choose
**System**, **Light**, or **Dark**. System uses the terminal's colors.

![The terminal view on examples/bug_1.py: the failed assertion, the source with the cursor's line highlighted, the circuit drawn in text and the state as bars](images/qisdebug-terminal.png)

- In the source, every line with a finding is shaded by severity (red for a
  problem, amber for a warning), the selected finding's line brighter. The
  cursor's line has `▶` in the gutter.
- The circuit is drawn in text, each gate a box around its label with
  three rows per qubit: `●` for a control or CZ target, a boxed `X` for a controlled X target,
  `M0` for a measurement into classical bit 0, angles as multiples of π. A
  named parameter shows the value the run bound it to, `rz(zeta=π/2)` (or
  `zeta=0|π/2` for a few values, `zeta (8 values)` for a sweep).
  The instruction under the cursor is reversed, later ones dimmed, the
  finding's in red. Only the columns that fit are drawn, kept around the
  cursor; `f` folds the function the cursor is in to one block, and `d`
  switches to Qiskit's own text drawing of the circuit up to the cursor
  (and back), cut to its right end for a long circuit.
- Shift+arrows (or the mouse wheel, with Shift for sideways) scroll the
  circuit; the qubit names stay on the left and the function names and `▼`
  stay at the top. Moving the cursor brings its column back into view. `z`
  shows the circuit over the whole terminal; `z` or Esc puts the panes back.
- `c` on an E2 or P5 finding shows its two circuits side by side, as the
  window's **Compare side by side** does: each column a circuit, its
  outcomes and the state at its cursor, the top line saying whether the
  states agree. Left and right step this run's side (for E2 the baseline
  follows); for P5, Shift+left and right step the circuit as built. Esc
  goes back.
- `C` chooses a circuit to compare with the current one. In the comparison,
  ← → step the right side and Shift+← → step the left side.
- The state shows the largest amplitudes as bars with the qubit order
  labelled, then each qubit's probability of reading 1. There are no Bloch
  spheres or Qiskit drawing.
- `n` and `N` go to the next and previous finding, `p` and `P` to the next
  and previous circuit, `r` reruns, `o` opens a newer run, `1` `2` `3` switch
  the left tabs (their keys are in the tab names), `q` quits. The mouse works too: click a finding, a tab or a
  marked source line.
- Resize the panes by dragging the bars between them with the mouse
  (including the one between the circuit and the state), or with `<` `>`
  (the left pane) and `-` `+` (the right pane); `0` resets them.
- Selecting text with the mouse copies it, as in Claude Code or Codex: a
  finding's detail, the source (without line numbers) or the state. The
  circuit accepts gate clicks. A **⧉ copy** link copies a whole pane: in the
  circuit's header, the same picture the window copies (or, over SSH or
  without matplotlib, the text drawing); above the finding's detail and
  above the state, their text. A local session uses the system clipboard
  (`pbcopy`, `clip`, `wl-copy` or `xclip`, and `osascript` or PowerShell
  for pictures); over SSH the copy goes through the terminal (OSC 52),
  which most terminals accept but macOS Terminal does not.
- The arrow keys move the cursor. Tab hands them to the open tab's list
  (findings, coverage or runs), which turns amber, and the status bar's key
  line says so. While a list has them, Tab goes to the next tab's list and
  Shift+Tab to the previous one; ↑ ↓ pick an entry and Enter goes there,
  which gives the arrows back to the cursor (Escape does too, without going
  anywhere). In the runs list `c` compares the highlighted run with the open
  one (then `j` moves the cursor to the first difference). Clicking a
  finding, a run or a tab never takes the arrows away from the cursor; the
  tabs switch with `1` `2` `3`.

## A bit-order misread

Qiskit's count keys are **little-endian**: read them right to left. The
rightmost character is classical bit 0, so `"01"` means c[0]=1, c[1]=0. A
script that reads `counts["10"]` meaning "bit 0 is 1" reads the wrong
outcome. qisdebug records the lookup, compares it with the exact
probabilities, and spells out the key you probably meant:

```text
WARNING  C1  buggy.py:10  `counts['10']` can never occur, but `'01'` has ideal probability
                          1.00: did you mean `'01'`? Qiskit count keys are little-endian, read
                          right to left: `'01'` means c[0]=1, c[1]=0
```

C1 is a warning, not a problem: from the lookup alone it cannot tell a
misread from a deliberate check that an impossible outcome never happened.
Code that also reads the reversed key (`'01'` here), such as a loop printing
every outcome, is reading both and gets no warning.

Count keys follow classical bits, not qubits. `measure_all()` measures qubit
i into classical bit i, so there the two agree; measure qubit 0 into
classical bit 2 and it shows up on the left.

The same goes for a Sampler: `result[0].data.meas.get_counts()["10"]`
is checked against register `meas`, and `result[0].join_data().get_counts()`
against every register at once.

Every state view says the same: basis labels put qubit 0 on the right, and
the window's probability chart labels the order (`|q1 q0⟩`).

## A circuit that is valid but wrong

`examples/phase_estimation_bug.py` uses `crz` where phase estimation needs
`cp`. The circuit is valid, so no rule fires:

```text
qisdebug: 1 circuits recorded, 12 checks run, 0 problem(s), 0 warning(s)
qisdebug: no problems found by the checks that ran
```

qisdebug cannot know what you meant. You (or a coding agent) can say it.
First see what a line built and the state after it:

```bash
qisdebug show --at phase_estimation_bug.py:32#1
```

A point is `file:line`, `file:line#k` (the k-th time that line added
instructions, for loops), `file:function` (the state after that function's
last gate) or `file:function#k` (after its k-th call), or `circuit:op`.
Without `#k`, the last time is used. A function point survives edits that
move lines, so an expectations file written with them still holds after the
fix. Calls made back to back from one line, as in a loop, count as one. Then write the states the algorithm should reach in an
expectations file (`examples/phase_estimation_expectations.json`):

```json
{"expectations": [
  {"at": "_qpe.py:28", "state": {"1000": [0.353553, 0], "...": [0, 0]}},
  {"at": "phase_estimation_bug.py:32#1", "state": {"...": [0, 0]}}
]}
```

Each entry has `at` and exactly one of `state` (basis label to `[re, im]`;
global phase is ignored), `distribution` (outcome to probability),
`marginals` (qubit index to the probability of reading 1) or
`equivalent_to` (a QPY or OpenQASM file of the intended circuit so far),
plus an optional `atol` and `label`.

```bash
qisdebug run --expect examples/phase_estimation_expectations.json examples/phase_estimation_bug.py
```

(`qisdebug check --expect FILE [RUN]` does the same on a run you already
recorded, and exits 3 when any point fails.)

```text
PASS     _qpe.py:28 (eval in superposition, target |1⟩)  fidelity 1.0000
FAIL     phase_estimation_bug.py:32#1 (phase kicked back onto eval[0])  fidelity 0.8536
FAIL     phase_estimation_bug.py:32#2 (phase kicked back onto eval[1])  fidelity 0.4268
FAIL     phase_estimation_bug.py:32#3 (phase kicked back onto eval[2])  fidelity 0.0000
1 passed, 3 failed, 0 skipped; first failing: phase_estimation_bug.py:32#1
```

`first_failing` is the earliest failing point in circuit order. The bug is
between the last passing point and that one; add points in between until it
is one line. Changing `crz` to `cp` makes all four pass.

One kind of wrong-but-valid circuit needs no expectations: a helper qubit
left entangled before an `h` or a QFT. Declare scratch qubits as an
`AncillaRegister` instead of a `QuantumRegister`, and S10 reports an
ancilla that was not returned to |0⟩ before a later gate needed the
interference.

## A regression after an edit

Save a run you trust as the script's baseline, then compare later runs
with it:

```bash
qisdebug run --save-baseline grover.py    # the known-good version
# ... edit grover.py or a helper it uses ...
qisdebug run --baseline grover.py         # E2 if any circuit's outcomes changed
```

```text
PROBLEM  E2  grover.py:11  'w_state' gives different outcomes from the baseline run
                           (exact total variation distance 0.667); the state parts from
                           the baseline's at `cx` on qubits 0, 1 here (the baseline had
                           `cx` on qubits 1, 0 at grover.py:11)
```

The baseline is kept in `.qisdebug/runs/baselines/`, under the script's
path in the project (`sub/main.py` saves `baselines/sub/main.qdrun`), so
scripts with the same name in different folders each keep their own;
`--save-baseline` again replaces it. With no baseline saved yet, `--baseline` stops before
running the script and prints the `--save-baseline` command to run first. A change that keeps the outcomes, such as a refactor, is
not a finding. `--baseline-run RUN` compares with any other run instead,
and `qisdebug analyze RUN --baseline-run OTHER` adds the comparison to a
run recorded earlier. In the window, the Runs tab's **Use as baseline**
does the same for the open run; in the terminal view, Tab into the runs
list, highlight the run and press `b`. Either way the baseline is marked
in the list, and **Rerun** keeps comparing with it. See {doc}`rules` for
how circuits are matched.

To see everything that differs between two runs, not only outcomes:

```bash
qisdebug runs
qisdebug diff OLD_RUN NEW_RUN
```

```text
comparing 2026-11-28T07-57-26-897-buggy -> 2026-11-28T07-57-27-935-fixed
  circuit circuit-47 (matched by execution order): size +2, depth +2
    first different op 0: measure at buggy.py:17 -> h at fixed.py:16
    counts total variation: 0.5020
  finding gone: S1 buggy.py:16
```

A run is named by its path, its id (the file name without `.qdrun`) or a
unique prefix of the id. In the window, the Runs tab's **Compare** shows the
same comparison; click the first different instruction to move the cursor
there. In the terminal view, Tab into the runs list, highlight the other run
and press `c`, then `j`. The run diff pairs named circuits by name and
unnamed circuits by execution order. It includes changes to gate parameters
and the largest changes in sampled outcome probabilities.

```sh
qisdebug compare RUN LEFT_CIRCUIT RIGHT_CIRCUIT --json
```

Use circuit IDs for duplicate SDK names. Both `diff` and `compare` also run
inside a Pyodide host using the `wasm` extra.

## Assertions left in shipped code

```python
qisdebug.assert_state(qc, expected, label="phase kickback")
qisdebug.assert_distribution(qc, {"00": 0.5, "11": 0.5})
qisdebug.assert_equivalent(qc, reference)
```

While recording, an assertion snapshots the circuit as it is at that line;
a failed one becomes an **E1** finding there, with the fidelity or distance.
When nothing is recording, each call is one check and returns: nothing is
imported, patched or written, so the assertions can stay in production
code. A malformed assertion (not a circuit, a vector of the wrong length) is
recorded as a recording error, never raised, so the program behaves the
same with or without qisdebug.

`qisdebug.Config(raise_on_assert=True)` passed to `start()` makes `end()`
analyse the run in your process and raise `qisdebug.AssertionFailedError`
for a failed assertion, for use in tests.

## In tests

```bash
pytest --qisdebug                     # one run file per test
pytest --qisdebug --qisdebug-dir runs/
```

A failing test's report gets a `qisdebug` section listing its problem
findings, and the terminal summary lists every test that had any.

## Silencing a finding

A warning can be right about the code and still not be a bug: a gate you
keep on purpose, a key you read in both orders. Put a comment on the line
the finding names:

```python
qc.x(0)  # qisdebug: ignore[S3]
qc.cx(0, 1)  # qisdebug: ignore[S3, S4]
qc.h(0)  # qisdebug: ignore
```

`ignore[S3]` silences S3 on that statement; a list silences each check it
names, and a bare `ignore` every check. For a call split over several
lines, the comment can go on any of them. A bracket that names no check
(`ignore[typo]`) silences nothing.

A silenced finding is not dropped. It leaves the findings list, the counts
and the exit code, but the verdict says how many were ignored (`0
problem(s), 0 warning(s), 1 ignored by a comment`), the check's coverage reads `ok: 1
measured circuit checked (1 ignored)`, and `qisdebug show --finding ID`
still opens it. The comments are read when the run is recorded, so an edit
after the run changes nothing until you run it again.

## Sharing a run

Run files never hold credentials. The writer records no environment
variables except `QISDEBUG_*`, never the `repr()` of service, backend or job
objects, replaces values under credential-like names (`token`, `api_key`,
`password` and others) with `[REDACTED]`, and scrubs every string for token
patterns (`[REDACTED:<kind>]`). Source excerpts shown by the CLI, the window
and the MCP server are read from disk when shown and scrubbed again. There
is no switch to turn this off; `Config(redact_patterns=[...])` adds patterns
of your own.

## Limits

- **Wrong-but-valid circuits** need an assertion or expectations, as above.
- **Some checks need a recent Qiskit.** A check known not to work on the
  Qiskit version a run used is skipped, and its coverage names the version
  and the reason; see {doc}`rules`.
- **Exact checks are capped by memory**, a quarter of available memory unless
  `Config(max_sim_memory=...)` says otherwise. A circuit too large to
  simulate is `skipped: too large`, never passed.
- **The state at the cursor of a large circuit** takes a moment the first
  time. Each state is reached from the nearest one already computed, so a
  step costs one instruction (under a second at 24 qubits), and a request
  the cursor has left stops and keeps its progress. The first state deep in
  a circuit means simulating every instruction before it: with the `aer`
  extra that is seconds (6 s for 2,000 instructions at 24 qubits), without
  it minutes.
- **Recording costs about 60 µs per instruction appended** (1.0.0, Apple
  M-series, `python bench/overhead.py`: 1.6 µs per gate without recording).
  A script that builds 10,000 gates takes about 0.6 s longer; circuits
  built once and run many times barely notice.
- **Runs are recorded** from Qiskit's `BasicSimulator` and
  `GenericBackendV2`, Qiskit Aer's backends, and the V2 primitives of
  Qiskit, Aer and IBM Runtime (`SamplerV2`, `EstimatorV2`, in local testing
  mode or on a device). Circuits run on another provider's backend are
  recorded as built and transpiled, but not the run itself, so the checks
  that need what ran are skipped. On an IBM device qisdebug never submits
  anything and never asks IBM for backend data, so the device's target is
  recorded only if your code already loaded it, for example by
  transpiling for that device.
- **Dynamic circuits** (mid-circuit measurement, reset, control flow) and
  **noisy backends** are skipped by the exact checks, with the reason.
- **Notebooks**: a finding's location is the kernel's temporary file for the
  cell, with lines counted from the top of the cell. That file is deleted
  when the kernel stops, so the source excerpt is only shown while it runs.
- **Child processes** your script starts are not recorded.
