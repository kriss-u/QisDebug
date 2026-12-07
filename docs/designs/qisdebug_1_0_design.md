# QisDebug 1.0: Findings-First Debugger for Qiskit

*   **Author:** Krishna Upadhyay
*   **Status:** Proposed
*   **Date:** 2026-11-27
*   **Predecessor:** [qisdebug_1_0.md](qisdebug_1_0.md) (brainstorm brief)

--------------------------------------------------------------------------------

## Overview

QisDebug 1.0 is a rebuild of qisdebug 0.2, a library that records what happens to Qiskit circuits at run time. 0.2 records every gate appended, every transpiler pass and the simulator state after each gate, and lets the user replay that record in a GUI or terminal viewer. 1.0 keeps the recording and changes what the tool is for. Instead of a replay to step through, it gives the user a short list of **findings**. A finding says what looks wrong, shows the numbers behind it, and points to the line of the user's own Python code that caused it.

The audience is anyone writing Qiskit code who suspects a bug in their circuits, transpilation or simulation, and coding agents asked to find such a bug. Qiskit is the first supported SDK. Cirq is the intended second one, so the core data model and checks do not depend on Qiskit types, though no Cirq support ships in 1.0.

1.0 breaks the 0.2 API, the MCP tools and the export format. It ships as version 1.0.0, with `1.0.0bN` pre-releases first.

## The Problem

**Replay does not find bugs.** The author of 0.2 has used it on their own code and reports that it "doesn't help me identify any bugs". The record is complete, but nothing in it says which of the hundreds of events is the wrong one. For a three-gate Bell circuit, 0.2 records 42 events, and 31 of them are transpiler passes. The user has to already know what the correct state should be at each step and compare it by eye. A user who knew that would not need the tool.

**The record is not tied to the user's code.** A recorded gate says `cx q[0, 1]`. It does not say that line 22 of `_qpe.py`, inside `inverse_qft_and_measure`, added it. Every classical debugger is built around source code. Without that link, the user cannot ask "what was the state after my QFT?" or "which line put this gate here?".

**The GUI is a control panel, not an answer.** The 0.2 window shows Qiskit's text drawing of the circuit and four stacked rows of controls (Watch, Mark, Break, Hits) over one slider. Each control moves its own state. The author describes it as "too compact and everything is in the same place". The UI has been rebuilt four times (browser, tkinter, Qt, pywebview) without fixing this, because the missing piece was never layout. It was having something worth showing.

**Recording changes what the user runs.** To capture states, 0.2 inserts a `save_statevector` instruction after every gate of the user's actual job. That changes what Aer executes, ignores noise settings, and can make a job fail only because qisdebug is active. It also never covers the Sampler and Estimator primitives, which is how most Qiskit 2.x code runs circuits.

**Silent gaps.** Every hook in 0.2 catches its own errors and logs them at debug level. A user is never told that a layer failed to record. A tool whose job is "where did it go wrong" cannot have holes the user cannot see.

**Proposed solution, in one paragraph.** Record the run without modifying it, attaching each recorded operation to the user's source line and call path. After the run, compute reference results in a separate simulation instead of inside the user's job. Run a fixed set of checks over the recording and turn their results into findings. The checks are: rules about circuit structure that need run-time facts, comparisons between what was built and what ran, and comparisons against expectations supplied by the user's code, an assertion, a saved run, or an agent. Write everything to one versioned run file, and build the CLI, GUI and MCP server as thin readers of that file.

## Goals

*   **G1. Every problem points at code.** Each finding reported as a problem cites a `file:line` and the call path that led there. For transpiler findings it cites the pass and the `transpile()` call site. Each finding also gives the evidence in numbers and a next step.
*   **G2. Accepted on an in-repo bug-pattern corpus.** The repository holds 13 buggy/fixed script pairs written for Qiskit 2.x, plus 2 negative controls. Every buggy pattern produces its expected finding at its expected `file:line`. Every fixed pattern and both negative controls produce no problem finding. Results are reported per check tier.
*   **G3. Removable and passive.**
    *   With qisdebug not recording, or not installed, the user's program output is identical for the same seeds.
    *   qisdebug never changes the circuit, options or job a backend receives, and never submits extra jobs to a remote or hardware backend.
    *   An assertion call costs one flag check when recording is off.
*   **G4. No silent gaps.** Every check ends as `ok`, `problem` or `skipped (reason)`. If every applicable check was skipped, the verdict says "nothing could be checked", never "no problems". Every run records which hooks attached, every hook error, and whether the recorded op count matches `len(circuit.data)`.
*   **G5. One artifact, thin surfaces.** One versioned run file is the only source for the CLI (text and `--json`), the GUI, the MCP server and run-to-run comparison. No surface computes findings of its own.
*   **G6. Minimal base install.** `pip install qisdebug` installs only `qiskit>=2.0`, `numpy`, `pydantic` and `packaging`, and is enough to record a run and produce findings. The GUI, MCP server, terminal styling, Aer and large-circuit equivalence are optional extras.
*   **G7. No secrets in output.** No run file and no MCP response contains a credential. A test plants a fake token in arguments, environment, a `QiskitRuntimeService` call and a flagged source line, then searches all output for it.
*   **G8. Zero-edit recording.** A user can record an unmodified script either by setting `QISDEBUG=1` on their normal `python script.py` command or by running `qisdebug run script.py`.

## Non-Goals

*   **Live-pause breakpoints and stepping a running program.** On a simulator every step is already recorded, so stepping happens over the recording. The 0.2 live-pause code is removed.
*   **Shipping a Cirq adapter.** 1.0 keeps Qiskit types out of the core and proves it with a fake test adapter, but supports only Qiskit.
*   **Hardware-specific debugging, and any extra job on remote or hardware backends.**
*   **Line-level attribution of gates the transpiler created.** Transpiler findings are attributed to a pass, not to a user line.
*   **Exact checks for dynamic circuits** (mid-circuit measurement, reset, control flow). These are reported as `skipped: dynamic`.
*   **Detecting bugs no check has an oracle for.** If a circuit is wrong but valid (for example `crz` where `cp` was meant), qisdebug reports nothing unless an assertion, a saved run or an agent supplies the intended behaviour. The documentation says so.
*   **Any HTML file output**, including a static report and notebook HTML rendering. Some browsers block opening local HTML files.
*   **Several concurrent recording sessions in one process.**
*   **Recording child processes** (for example `multiprocessing` workers).
*   **Reproducing the Bugs4Q benchmark**, which targets older Qiskit releases. It is an optional evaluation for the thesis phase.
*   **Multi-agent coordination features.**

## Open Questions

*   **Recording overhead budget.** The brief suggested at most about 2 µs per appended instruction for source attribution, measured on a 10,000-gate build loop. This has not been measured or confirmed. Until it is, 1.0 measures and publishes the overhead, and does not commit to a number.
*   **Detached analyzer on Windows and in sandboxes.** To verify: that a process started with `DETACHED_PROCESS` survives the parent's exit on Windows, and how macOS app sandboxes and CI runners treat it. The reader fallback keeps findings correct either way; this only affects how often the user waits.
*   **Startup hook packaging (resolved in stage 1).** The build backend is now hatchling. `[tool.hatch.build.targets.wheel.force-include]` places `qisdebug.pth` at the root of `site-packages` for both wheel and editable installs, verified in a clean virtual environment. `qisdebug run` still probes the hook and falls back to `python -m qisdebug._startup` where it does not fire.
*   **Qiskit 2.x construction path (checked on 2.6.2).** Standard-gate methods reach `_append` through `_append_standard_gate` and Qiskit's `_OuterCircuitScopeInterface`, whose `.circuit` is the circuit; `measure`, `reset` and `unitary` go through `append` first; `compose` reaches neither and has its own wrapper. `qisdebug doctor` and the coverage record report whether gate methods reach the patch. Still to repeat on each new Qiskit minor version.
*   **Prior art to verify: LintQ and QChecker.** Both are reported to be static checkers for Qiskit, and QChecker is reportedly evaluated on Bugs4Q. If confirmed, they are the baseline, and qisdebug's claim rests on the rules that need run-time facts (section 9 of the brief).
*   **Thesis contribution (author, later).** Is the thesis claim passive full-lifecycle capture, or measured bug localization? The second needs an outside bug corpus, which brings back the Bugs4Q protocol questions.
*   **Warnings and `--fail-on-findings`.** Default: only problems make the exit code non-zero, and warnings do not. This needs confirming once users have tried it.

## Critical User Journeys (CUJs)

### CUJ 1: A user finds a bug without changing their code

*   **Given**: A Qiskit script that builds a circuit with `qc.compose(sub)` and no `inplace=True`, so the subroutine is silently dropped. The user only sees that the counts look wrong. qisdebug is installed with the `gui` extra.
*   **When**: The user runs `qisdebug run --gui script.py` (or `--tui` in a terminal without a display; or `QISDEBUG=1 python script.py`, then `qisdebug show --gui`).
*   **Then**: stderr shows one line when recording starts and one when the script exits, saying the run was recorded and is being analysed in the background. The script exits without waiting for analysis. `qisdebug show --gui` opens on one problem finding at the `compose` line, with the source line highlighted and the Built circuit showing the subroutine missing. If the background analysis has not finished, the window shows "analysing…" and updates when it does.

### CUJ 2: A bit-order misread is caught from the user's own lookup

*   **Given**: A script that reads `counts["01"]` expecting qubit 0 = 0 and qubit 1 = 1. Qiskit's keys are little-endian, so the user is reading the wrong outcome.
*   **When**: The user runs `qisdebug run script.py`.
*   **Then**: A problem finding names the line with the lookup. It says the key has ideal probability about 0 while the bit-reversed key holds the probability mass, and suggests a bit-order error. The probability chart in the GUI labels its axis `q1 q0`.

### CUJ 3: An agent localizes a wrong-but-valid circuit

*   **Given**: A phase-estimation script that uses `crz` where `cp` is needed. No rule fires, because the circuit is valid. A coding agent is asked to find out why the estimated phase is wrong.
*   **When**: The agent calls the MCP `run` tool and gets no problem findings. It then calls `check_expectation` with the states the algorithm should reach after the superposition step and after the controlled rotations.
*   **Then**: The first expectation passes and the second fails, so the reply names the line range with the controlled rotations, with fidelity and the basis states that differ most. The agent never receives a full statevector. Responses stay under the size cap.

### CUJ 4: A regression after an edit

*   **Given**: A user has a known-good run saved as a baseline (`qisdebug run script.py --save-baseline`), then edits a helper function.
*   **When**: The user clicks Rerun in the GUI, or runs `qisdebug run script.py --baseline <path>`.
*   **Then**: The comparison opens at the first op that differs from the baseline, showing the source line on both sides and the change in counts.

### CUJ 5: Assertions left in production code

*   **Given**: A script with `qisdebug.assert_state(...)` calls, deployed where `QISDEBUG` is not set and `start()` is never called.
*   **When**: The script runs.
*   **Then**: Nothing is patched and no run file is written. Each assertion costs one flag check, and the program's output is identical to a run without qisdebug installed.

### CUJ 6: Sharing a run file that touched IBM credentials

*   **Given**: A script that creates `QiskitRuntimeService(token=...)` and receives `--token` on its command line.
*   **When**: The user records it and attaches the run file to a bug report, or an agent reads it through MCP.
*   **Then**: Neither the run file nor any MCP response contains the token. Where a value was removed, it reads `[REDACTED]` or `[REDACTED:<kind>]`.

--------------------------------------------------------------------------------

## Technical Plan (Architecture)

### Shape of a run

qisdebug 1.0 follows the pattern of VizTracer and coverage.py: record in memory while the script runs, write one file when it ends, and analyse that file in a separate process so the user's program exits immediately. Viewers load the file.

```text
 user script process                                           viewer processes
 ───────────────────                                           ────────────────
 start() / QISDEBUG=1 / qisdebug run
        │
        ▼
 ┌──────────────┐   ops, programs,   ┌───────────┐  at end   ┌────────────┐
 │ Qiskit hooks │──transpiles, runs──▶│ Recorder  │──────────▶│ Run writer │──▶ .qisdebug/runs/<ts>.qdrun
 │ (adapter)    │   + source locs    │ (memory)  │           │ (redaction)│        │  (recording, no findings yet)
 └──────────────┘                    └───────────┘           └────────────┘        │
        user program exits here ◀─────────────────────────────────────────────────┤
                                                                                   ▼
                                          analyzer process: `qisdebug analyze <run>`
                                          (detached, or the `qisdebug run` parent,
                                           or the first reader if neither finished)
                                                                                   │
                                                          findings + coverage added by atomic replace
                                                                                   ▼
                                                      ┌──────────────── core.query ───────────────┐
                                                      │  load run into memory, look up findings,  │
                                                      │  ops by file:line, state at an op         │
                                                      └───────┬──────────────┬──────────────┬─────┘
                                                              ▼              ▼              ▼
                                                        qisdebug CLI     GUI window     MCP server
```

Four rules hold throughout:

1. **The user's job is never changed, and the user's process does no analysis.** The hooks observe calls and record what they see. All reference results (exact probabilities, state at a given op, equivalence) come from a separate shadow simulation of the recorded circuit, run by the analyzer process or by a viewer.
2. **One file per run.** Everything a viewer needs is in the `.qdrun` file. No viewer talks to the user's process.
3. **Viewers compute nothing new about correctness.** Findings are written by the analyzer. Viewers only compute display data, such as the state at the cursor, through the same `core.query` functions.
4. **Qiskit types stay in the adapter.** The core sees plain data: op names, integer qubit and clbit indices, parameter values, source locations, and opaque circuit bytes.

### Package layout

One distribution, `qisdebug`, with these subpackages. Import direction only goes downward in this list: `core` imports nothing else from qisdebug, and the surfaces never import each other.

| Package | Holds | May import |
| --- | --- | --- |
| `qisdebug` (top level) | The public API: `start`, `end`, `assert_state`, `assert_distribution`, `assert_equivalent`, `load_run`, and the `Run` and `Finding` models | `core` (and the adapter, only inside `start()`) |
| `qisdebug.core` | Session lifecycle, the run model, the recorder, source attribution, the check registry and budget, the analyzer, redaction, the run-file reader and writer, the `query` facade, and the `Adapter` protocol | stdlib, `numpy`, `pydantic`, `packaging` (version bounds) |
| `qisdebug.qiskit` | The Qiskit adapter: hooks, conversion of circuits to ops, QPY bytes, the shadow simulator, and checks that need Qiskit semantics (layout, targets) | `core`, `qiskit`, optional `qiskit_aer`, optional `mqt.qcec` |
| `qisdebug.cli` | The `qisdebug` console script (`argparse`) and text rendering | `core.query`, optional `rich` |
| `qisdebug.gui` | The pywebview window, its bridge and the web assets | `core.query`, `webview`, `matplotlib`, `pygments` |
| `qisdebug.mcp` | The `qisdebug-mcp` server and its 6 tools | `core.query`, `mcp` |
| `qisdebug.pytest_plugin` | `pytest --qisdebug` | the top-level API |

Checks that need SDK semantics register themselves from the adapter, so the core's check registry is SDK-neutral. A test adapter in `tests/` registers a fake SDK, and a CI job imports `qisdebug.core` with qiskit uninstalled to show the core really doesn't need it. Import rules are enforced with `import-linter` contracts.

### Starting and ending a session

There is at most one session per process. All three ways in lead to the same `core.session` object:

| Route | How it starts | How it ends |
| --- | --- | --- |
| In code | `qisdebug.start()` | `qisdebug.end()`, or the exit handler if `end()` is never called |
| `QISDEBUG=1 python script.py` | A one-line `qisdebug.pth` in `site-packages` runs at interpreter start. It reads `os.environ.get("QISDEBUG")` and, only if the value is set, imports `qisdebug._startup`, which calls `start()` and prints `qisdebug: recording (QISDEBUG=1) -> <path>` to stderr | The exit handler |
| `qisdebug run script.py [args]` or `qisdebug run -m module [args]` | Sets `QISDEBUG=1` and `QISDEBUG_ANALYZE=parent` and runs `python script.py [args]` (or `python -m module [args]`) as a child process with the same interpreter. If the startup hook did not fire (the child never reports a session), it reruns with `python -m qisdebug._startup script.py` (or `python -m qisdebug._startup -m module`) instead, which starts the session itself | The child's exit handler writes the recording and starts no analyzer. The parent then analyses the file in its own process and prints the verdict |

Details:

- `start()` while a session is active does nothing and returns the active session. `end()` without an active session does nothing.
- `start()` installs the adapter's patches. Each patch first checks that its target exists. A missing target is recorded in the coverage record and skipped, never raised.
- **Ending a session**, whether by `end()`, the exit handler or `SIGTERM`, runs these steps once:
  1. remove the patches
  2. write the recording to the run file, with no findings yet
  3. start the analyzer (see "Analysis" below), except under `qisdebug run`, whose parent process analyses instead
  4. print one stderr line: `qisdebug: recorded -> <path>; analysing in background (qisdebug show)`

  None of these steps runs checks, so ending takes about as long as writing a few megabytes.
- **`SIGTERM`:** the session installs a handler only if the program has none of its own. The handler ends the session, then exits with the usual signal status. That way an MCP timeout, which sends `SIGTERM` and then `SIGKILL` after 5 seconds, still produces a run file. A hard kill (`SIGKILL`, power loss) produces nothing. That is a documented limitation.
- **Child processes:** the startup hook sets `QISDEBUG_PID` to its own process id. A child that inherits `QISDEBUG=1` with a different `QISDEBUG_PID` does not record.

### Recording

The recorder keeps plain, compact records in memory: small slotted records, not pydantic models, since one is made per appended gate. Conversion to validated pydantic models happens once, when the run is built for analysis and writing. A lock guards the record lists, because user code may build circuits on several threads.

**What is recorded:**

- **Programs and versions.**
  - Each circuit object gets a hidden id the first time a hook sees it, as in 0.2 (`_qisdebug_id`), plus a version counter that goes up with every recorded mutation.
  - `copy()`, `assign_parameters()` (not in place), `compose()` (not in place), `inverse()`, `power()` and `transpile()` each create a **new program id**, linked to its source by a lineage edge labelled with the operation.
  - This replaces 0.2's shared id and name adoption, which merged copies and same-named circuits into one timeline.
- **Ops.** One record per appended instruction:
  - program id, op index, name, qubit and clbit indices after broadcasting, and parameter values (numbers, or the parameter's name if unbound)
  - the **source location**: file, line, function, plus up to 4 parent user frames
  - the creation site of a `compose`d or library circuit is recorded once, with its child ops listed under it
- **Transpiles.** For each `transpile()`/`PassManager.run` call:
  - input and output program ids, the call site's source location, and the target name
  - one record per pass, with name, duration, depth, size, whether it changed the circuit, and the property-set changes, using 0.2's existing pass callback and fingerprinting
  - circuit bytes (QPY) only for passes that changed the circuit, so first-bad-pass bisection can rebuild them
  - the final `TranspileLayout`
- **Executions.** For each `backend.run`, `Sampler.run` or `Estimator.run`:
  - the executed program id and version, backend name, class and target name, and an allowlist of options (`shots`, `seed_simulator`, `method`, whether a noise model is set)
  - parameter values per PUB, and the results: counts per classical register, or `evs` and `stds` for Estimator, plus timing
  - the submitting source location
  - no instructions are added to the job
- **Result reads.** The adapter wraps `Counts.__getitem__`/`get` and `BitArray.get_counts`. Each key a user's code reads is recorded with its source location. Rule C1 needs this.
- **Assertions.** Each `assert_*` call records the target program, the op index at the time of the call, the expected value, the tolerance and the source location. It is not evaluated during the run.
- **Coverage.** Which patches attached, every exception a hook caught (with the hook's name and a scrubbed message), and per program whether the recorded op count matched `len(circuit.data)` at the end.

**Source attribution.**
- The recorder walks frames up from `sys._getframe()`.
- It skips frames whose code file is inside the qiskit, qiskit_aer, qisdebug, numpy or standard library directories. Those directory prefixes are computed once at `start()`, and the skip decision is cached per code object, so a given frame type is checked once.
- Notebook cells are recorded with their cell filename.
- `QISDEBUG_INCLUDE` and `QISDEBUG_EXCLUDE` (path globs) let users adjust which frames count as theirs.
- The overhead is measured on a 10,000-gate build loop and published (an open question).

### The run file

- One gzip-compressed JSON document: `.qisdebug/runs/<YYYY-MM-DDTHH-MM-SS>-<script>.qdrun`. The directory can be changed with `QISDEBUG_DIR` or `start(run_dir=...)`.
- The top level holds:
  - `schema` (an integer, starting at 1)
  - `manifest`: tool and Python versions, script, arguments (redacted), seeds, start and end time, and how the session started
  - `programs`, `ops`, `lineage`, `transpiles`, `executions`, `reads`, `assertions`, `findings` and `coverage`
- Circuit bytes are QPY, base64-encoded, with the QPY version recorded.
- The file is written to a temporary name in the same directory and then renamed, so a reader never sees a half-written file. The analyzer adds `findings` and `coverage` the same way: it writes the complete updated run to a temporary name and renames it over the original. A reader that loaded the old version keeps a consistent copy.
- `manifest.analysis` records the state: `pending`, `running` (with the analyzer's process id and start time), `done` (with the qisdebug version that analysed it), or `failed` (with a scrubbed error).
- The reader accepts schema N and N−1 and refuses newer schemas with a message to upgrade.
- `qisdebug dump RUN` prints the file as readable JSON, for grepping and inspection.
- A run of 10,000 ops is expected to be a few megabytes uncompressed. Viewers load the whole file. If runs much larger than that turn up in practice, the reader can switch to streaming then.

### Analysis

The analyzer is `qisdebug analyze RUN`, and it always runs in a process other than the user's program. Three things can start it, and whichever gets there first does the work:

1. **A detached process started at session end.** The exit handler starts `python -m qisdebug analyze RUN` in a new process session (`start_new_session=True` on POSIX, `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` on Windows), with output sent to `.qisdebug/runs/<run>.analyze.log`, then returns at once. Closing the terminal does not stop it.
2. **The `qisdebug run` parent**, after the script's child process exits. No detached process is started on this route.
3. **The first reader.** `qisdebug show`, the GUI and every MCP tool check `manifest.analysis`:
   - `done`: use the findings.
   - `running` with a live process id: wait for it, showing "analysing…" (the GUI and CLI) or returning `analysis: running` with a retry hint (MCP).
   - `pending`, `failed`, or `running` with a dead process id: run the analysis in the reader's process.

   This fallback is why the detached process is only a speed-up. CI runners and containers often kill every process when the job ends. That can stop the detached analyzer, but the findings are not lost, because the next read produces them.

The analyzer claims a run by atomically creating `<run>.analyzing` (exclusive create), holding its process id. A second analyzer that finds the claim with a live process id waits instead of duplicating the work. The claim file is removed when the analyzer finishes or fails.

**Limits.**
- **Time:** there is no time limit by default, because the user's program is no longer waiting. `analysis_timeout` (seconds) can set one.
- **Width:** exact simulation is capped by memory, not by a fixed qubit count. A statevector for n qubits takes 16·2ⁿ bytes, and a direct equivalence check takes 16·4ⁿ. The analyzer allows a computation only if it fits in a quarter of the machine's available memory at the time, which is about 28 qubits for statevector checks on a machine with 32 GB free, and about 13 qubits for direct equivalence. `max_sim_memory` overrides the quarter. Equivalence above the memory cap uses `mqt.qcec` when the `qcec` extra is installed.
- Anything still too large is recorded as `skipped: too large (needs N GB)`, never as passed. A check stopped by `analysis_timeout` is recorded as `skipped (timeout)`.

`qisdebug analyze RUN --force` re-runs the checks on a run that is already `done`, for example after upgrading qisdebug with new rules.

**Checks** are plain functions registered in a list. Each takes the run model and a shadow-simulation helper, and returns findings or a skip reason. There is no plugin framework. The 1.0 set is the catalogue in brief section 9:

| Group | Checks | Needs |
| --- | --- | --- |
| Structure (tier B) | S1 unused circuit result, S2 `measure_all` over existing clbits, S3 gate after final measurement, S4 clbit overwritten before read, S5 measured qubit never acted on, S6 positional `assign_parameters` order mismatch | ops, lineage, executions |
| Pipeline (tier A) | P1 executed version older than latest, P2 transpile target differs from execution backend, P3 impossible outcome on an ideal backend, then a G-test of counts against exact probabilities (alpha 1e-3, Holm correction across executions) | lineage, executions, shadow simulation |
| Layout (tier B, adapter) | S7 Estimator observable without `apply_layout` | the transpile layout, observable width |
| Reads (tier C) | C1 counts key with ideal probability about 0 while its bit-reversed key holds the mass | reads, shadow simulation |
| Expectations (tier D) | recorded assertions, and baseline comparison when `--baseline` is given | assertions, a second run |

**The shadow simulator** (in the adapter):
1. Rebuild a circuit prefix from the recorded ops, or from QPY bytes for executed and transpiled versions.
2. Remove idle wires, then remove final measurements, keeping the measurement map.
3. Compute the exact state with `qiskit.quantum_info.Statevector`, or with Aer's statevector method when the `aer` extra is installed and the circuit is wider.

Executions on a backend outside the ideal-backend allowlist (any noise model, any hardware or remote backend) get `skipped: noisy or non-ideal backend` for checks that need exact probabilities. Mid-circuit measurement, reset and control flow get `skipped: dynamic`. Equivalence above the cap uses `mqt.qcec` when the `qcec` extra is installed, and is skipped otherwise.

**A finding** (a pydantic model) has:
- a stable id within the run, and the rule id
- severity (`problem` or `warning`) and tier
- a one-line message with numbers
- an evidence dict: the statistic, the threshold, shots, the seed, and the values compared
- the primary source location plus related locations
- what it points at in the circuit (program id, op index range, stage)
- a next-step sentence

**The verdict** is printed by `qisdebug run` once its analysis finishes, and by `qisdebug show`. It shows counts by severity, the top 5 findings with `file:line`, skipped checks with reasons, and the run file path. On the `QISDEBUG=1` and in-code routes the user's program prints only the one-line "recorded" message, since analysis happens after it exits. The exit code of the user's program is never changed. `qisdebug run --fail-on-findings` sets its own exit code (3) when any problem is found.

### Redaction

The run writer is the only code that writes run files, and it applies brief section 10:

1. **Allowlists for what is recorded.** No environment variables except `QISDEBUG_*`. No `repr()` of service, backend or job objects. Source is stored as path, line, function and content hash, never as text.
2. **Key-name redaction** of dict keys, keyword arguments and `--flag` values matching `token|secret|password|passwd|api[_-]?key|apikey|credential|auth|bearer|private[_-]?key`.
3. **Pattern scrubbing of every string**: long hex tokens, IBM Cloud API keys, `Bearer` headers, `user:pass@` in URLs, and common provider key formats. User patterns can be added with `redact_patterns`. There is no switch to turn redaction off.

`core.query` scrubs source excerpts again when it reads them from disk for the CLI, GUI or MCP.

### Surfaces

All four surfaces are thin readers over `core.query`; the two interactive ones also share `core.viewer` (an overview that can be shown before analysis ends, newer runs of the same script, and rerun). That module loads a run into memory and offers these functions:

- `runs()`
- `load(run)`
- `findings(run)`
- `coverage(run)`
- `source(path, around=None)`
- `program(run, program_id)`, which returns ops, layers for drawing, and groups by calling function
- `ops_at(run, file, line, iteration=None)`
- `state(run, program_id, op_index, top_k)`, which uses the shadow simulator and an in-memory cache
- `transpile(run, program_id)`
- `compare(run_a, run_b)`
- `check_expectations(run, expectations)`

The surfaces use them like this:

- **CLI.** Commands follow brief sections 11 and 12, with `--json` on each: `qisdebug run`, `show` (with `--finding` and `--at`), `diff`, `check`, `analyze`, `runs`, `dump` and `doctor`. Colour comes from the `pretty` extra when installed.
- **GUI.** The pywebview window from brief section 11:
  - one cursor and three panes
  - the circuit drawn as SVG from `program()`, with a Qiskit matplotlib drawing as a toggle
  - state tabs drawn from `state()`, with matplotlib images in the window theme
  - stepping by op, line and function
  - comparisons opened from findings, and Rerun, which runs the same `qisdebug run` command again and switches to the new file

  The bridge exposes only `core.query` calls and keeps no debugging state. The page uses vendored Preact with `htm`, with no build step.
- **Terminal view (TUI).** The window's three panes and cursor in Textual, for terminals with no display (SSH, containers), as the `tui` extra. The circuit is drawn in text from `program()`, the state as probability bars, amplitudes and per-qubit P(1) (no Bloch spheres or Qiskit drawing). Same stepping keys; Tab moves into the findings and runs lists.
- **MCP.** The 6 tools from brief section 12:
  - `run` starts `qisdebug run --json` as a child process, with a timeout that sends `SIGTERM` and then `SIGKILL`.
  - The other five tools are `core.query` calls on files.
  - Responses are capped at about 8 KB, and scripts outside `--root` are refused.
- **Skill.** `skills/qisdebug/` describes the same workflow, through the MCP tools when they are connected and the CLI otherwise. The wheel ships it as `qisdebug/skill`, and `qisdebug skill install --agent claude|codex|antigravity [--global]` copies it to where that agent looks (added after 1.4.0).

### What carries over from 0.2

| 0.2 module | In 1.0 |
| --- | --- |
| `_hooks/construction.py`, `_hooks/transpile.py`, `_hooks/execution.py` | Moved into `qisdebug/qiskit/hooks/` and reworked. They feed the recorder instead of a store. Construction adds source attribution and program versions. Execution keeps result interception and primitive counts, adds Estimator values and PUB parameters, and **removes** snapshot insertion. Transpile keeps the pass callback, fingerprinting and property-set diff. |
| `_dispatcher.py` | Shrinks to a patch table: check the target exists, install, restore. No refcounts and no fan-out to several instances. |
| `_store.py`, `_events.py`, `_debug.py` | Replaced by `core.session`, `core.model` and `core.recorder`. |
| `_breakpoints.py`, `_frontends/_breakpoints.py`, the pause gate | Removed. |
| `_analysis.py` | `compare_statevector`, `compare_counts` and the gate-alignment diff move into `core.checks` and `core.compare`. The fixed `atol=0.02` count comparison is replaced by the impossible-outcome check plus the G-test. |
| `_frontends/` | Replaced by `qisdebug.cli` and `qisdebug.gui`. Reused: the pywebview window setup, the matplotlib histogram and Bloch renderers, and the image lightbox. |
| `_mcp/` | Replaced by the 6-tool server. |
| `_compat.py` | Kept for `resolve()` and version helpers. |


--------------------------------------------------------------------------------

## Alternatives Considered

Alternatives came from the brainstorm (brief "Alternatives Weighed") and from this drafting session. "Rejected by author" marks a decision the author made. "Rejected in review" marks a recommendation from the brainstorm's review lenses that the author did not overrule. They are grouped by the part of the design they affect.

### Detection

| Alternative | Pros | Cons | Reason for rejection |
| --- | --- | --- | --- |
| The four expectation-free cross-checks (transpiled vs source, exact vs sampled, ideal vs noisy, run vs saved run) as the main detection mechanism | Needs nothing from the user | They compare Qiskit with itself. A wrong qubit, angle, control or bit-order reading passes all four, because Qiskit reproduces the mistake faithfully | Rejected in review. Kept as one tier (A) beside structure rules, harvested result reads and expectations |
| Ideal vs noisy as a pass/fail check | Shows noise impact | Noisy output always differs from ideal, so any threshold is a hidden expectation | Rejected in review. Deferred, at most a warning against a predicted success rate |
| Fixed tolerance for counts comparison (0.2's `atol=0.02`) | Simple | Ignores shot count, so it raises routine false alarms on uniform distributions over 3 or more qubits at 1024 shots | Rejected in review. Replaced by the impossible-outcome check plus a G-test with Holm correction |
| An SDK-neutral equivalence check over the neutral op list | No adapter code | Correct equivalence needs initial and final layout, ancillas and global phase. A neutral version flags every routed circuit | Rejected in review. The check interface is neutral; the implementation lives in the Qiskit adapter |
| Assertions that insert instructions into the user's circuit, as MQT Debugger does | Assertions run on real devices | They change the circuit and can't be removed without editing code | Rejected in review. Assertions record an expectation that is evaluated later against the recorded prefix |
| Assertions that raise by default when they fail | Failure is impossible to miss | Changes program behaviour while debugging | Rejected by author (default kept): assertions record a finding; `raise_on_assert=True` raises |

### Recording

| Alternative | Pros | Cons | Reason for rejection |
| --- | --- | --- | --- |
| Keep inserting `save_statevector` after every gate of the user's job (0.2) | Exact states from the real run | Changes what runs, ignores noise settings, can fail the user's job, never covers primitives, impossible on hardware | Rejected in review. Replaced by shadow simulation of the recorded circuit |
| Map state snapshots to gates by position (0.2's `snapshot_at_seq`) | No extra bookkeeping | Barriers, measurements, truncation and transpilation shift the mapping, so the shown state belongs to another gate | Rejected in review. States are computed for a named op of a named program version |
| Circuit identity through an inherited hidden id plus adoption by name (0.2) | Few ids to track | Copies share ids, same-named circuits built in a loop merge, and source and transpiled circuits share one timeline | Rejected in review. Replaced by program versions with lineage edges |
| Several concurrent sessions per process (0.2's independent `QisDebug` instances) | Scope one region and the whole script at once | Forces refcounted patches, fan-out to several stores and a "widest requirement" capture policy. No known user needs it | Rejected by author. One session per process |
| Live-pause breakpoints, kept or parked behind a flag | Can stop a running program | Most complex concurrency code in 0.2. It runs on every event and can deadlock (`_store.py:99` waits with no timeout). The author has never used it | Rejected by author. Removed; the recording supports stepping |
| A rich neutral circuit model plus Cirq adapter interfaces designed now | Looks ready for Cirq | Interfaces designed without a second implementation tend to be wrong; Cirq has `Qid`s, Moments and no pass-manager hook | Rejected in review. A data-only op model, an adapter protocol, a fake test adapter and import contracts |

### Run file and analysis

| Alternative | Pros | Cons | Reason for rejection |
| --- | --- | --- | --- |
| A single SQLite file per run | One file, indexed lookups, consistent after a crash | Needs batched commits, a writer thread and schema migrations. Its main benefit, fast lookups, disappears when viewers load the whole run into memory. One process writes, so SQLite's multi-writer strengths don't apply | Rejected by author after comparing with coverage.py, cProfile, VizTracer and Playwright traces. One compressed JSON file is enough for 1.0 |
| A directory of JSON Lines and binary files | Easy to grep; a crash keeps what was written | Has to be zipped to share; no atomic update across files | Rejected by author. One file is simpler to share and replace |
| A zip archive of that directory | One file of plain files | A crash before zipping leaves only a temporary directory; every update rewrites the archive | Rejected by author. Same cost as one gzip JSON file, more moving parts |
| Analysis at session end inside the user's process, with a 30-second limit and a 12-qubit cap | Verdict printed immediately on every route | Delays the user's exit, uses their process memory, and the limits skip real checks | Rejected by author: the program should exit as soon as it finishes. Analysis moved to a separate process with no default time limit and a memory-sized cap |
| A detached background analyzer as the only way findings are produced | Program exits at once; findings usually ready | CI runners and containers often kill all processes at job end, so findings would silently never appear | Rejected in drafting. The detached analyzer is kept as a speed-up; readers produce findings themselves if it didn't finish |
| Starting recording as a side effect of `import qisdebug` | No code or command change | A leftover assertion imports qisdebug, which would turn recording on in production | Rejected in review. The `QISDEBUG` startup hook records only when the variable is set |
| `qisdebug run` executing the script in its own process with `runpy` | No child process | Stale `sys.modules` across reruns, script output mixed with the tool's, `SystemExit` escaping, shared state | Rejected in review. `qisdebug run` runs a child process through the same startup hook |
| `with QisDebug():` as the main pattern | Clear scope | Forces re-indenting user code, so removing qisdebug means re-indenting it back | Rejected by author. Flat `start()`/`end()` and zero-edit routes |

### User interface

| Alternative | Pros | Cons | Reason for rejection |
| --- | --- | --- | --- |
| Static HTML report as the first GUI | Shareable, no window toolkit | Some browsers block opening local HTML files | Rejected by author. No HTML file output of any kind |
| Build a GUI only after the findings model is validated (report-only first release) | Avoids a fifth UI rebuild before the content is known | The author needs a GUI in the first release | Rejected by author. The GUI ships in 1.0 on the existing pywebview stack, over the run file |
| Debug Adapter Protocol / VS Code as the main UI | Source-centred UI for free; MQT Debugger has one | Built around stopped threads and stepping, which mostly doesn't apply without live pause; ties the best experience to one editor family | Rejected in review for 1.0. A later replay adapter over the run file |
| Perfetto or another generic trace viewer | Mature timeline UI | Knows nothing about circuits, states or counts | Rejected in review. At most an optional export for pass timing |
| Qiskit's text or matplotlib drawing as the main circuit view | No drawing code to write | Can't be clicked or linked to source lines | Rejected in drafting. SVG drawn from the run's ops is the main view; the matplotlib drawing is a toggle |
| Keep vanilla JavaScript for the new GUI | No dependency | A three-pane app sharing one cursor needs components and state; the 0.2 `app.js` became hard to change this way | Rejected in drafting. Vendored Preact with `htm`, about 10 KB, no build step |
| Opening a GUI window automatically after every run | One less command | Wrong for terminals, CI and agents | Rejected in review. It opens on request: `qisdebug run --gui` (or `--tui`), or `qisdebug show --gui` for an earlier run |
| Keep the Textual TUI and the print/input loop | Interactive terminal debugging | Two more surfaces, about 2,200 lines, and the only reason `textual` was a core dependency | Rejected in review for 0.2's TUI. **Reversed in part by author in stage 3c:** without a display (SSH to a cluster, a container) the window cannot open, and the report CLI made a person chain `show --finding`/`--at` commands. A new terminal view mirrors the window over `core.query` as the `tui` extra; 0.2's replay TUI stays deleted |
| Every feature lands in GUI, CLI and MCP together (0.2 rule) | Surfaces stay equal | Triples the cost of every check and blocks staged releases | Rejected in review. Replaced by findings parity: every finding is reachable from all three, through `core.query` |

### Agent interface

| Alternative | Pros | Cons | Reason for rejection |
| --- | --- | --- | --- |
| Skills only, no MCP | No server to install | Agents without a shell can't use it | Rejected by author. Both ship, over the same query functions |
| Keep 0.2's 26 MCP tools returning raw events and statevectors | Maximum detail | High token cost and no ranking; the agent has to find the bug itself | Rejected in review. 6 findings-first tools with an 8 KB response cap |
| Run MCP scripts inside the server process | Fast | Same `runpy` hazards as above, no timeout, global state | Rejected in review. A child process per run, with a timeout |

### Packaging, release and evaluation

| Alternative | Pros | Cons | Reason for rejection |
| --- | --- | --- | --- |
| Move qiskit out of the base install (`qisdebug-core` distribution) | Core usable without Qiskit | pip has no default extras, so a plain install could debug nothing | Rejected in review. Deferred until a Cirq adapter ships |
| Release as 0.3.0 | Signals "not stable yet" | The change breaks the 0.2 API | Rejected by author. 1.0.0, with `1.0.0bN` pre-releases first |
| Gate the release on a ported subset of Bugs4Q | Real bugs from real users | Bugs4Q targets older Qiskit; porting needs a separate environment and can erase or change bugs | Rejected by author. An in-repo pattern corpus for acceptance; Bugs4Q optional in the thesis phase |
| Use a bug's fixed version as the "saved run" baseline when scoring | Easy to automate | Real users never have the fixed version, so it leaks the answer | Rejected in review. Fixed versions are used only to score |

--------------------------------------------------------------------------------

## Non-Functional Requirements

*   **Security and privacy.**
    *   Redaction happens in the run writer and again when `core.query` reads source from disk (Technical Plan, "Redaction"). There is no switch to turn it off.
    *   The MCP server refuses scripts outside `--root`.
    *   The detached analyzer and `qisdebug run` start only `sys.executable` with qisdebug's own module. They never run a command taken from a run file.
*   **Performance.**
    *   **Recording.** Recording overhead per appended instruction is measured by `bench/overhead.py` on a 10,000-gate build loop, and published in the docs for each release. The release does not wait on a target number (open question).
    *   **Analysis.** Analysis never runs in the user's process. Its memory use is capped at a quarter of available memory unless `max_sim_memory` says otherwise.
    *   **Viewers.** Viewers keep one run in memory, plus a cache of computed states that is cleared when the cursor moves to another program.
*   **Rollout and rollback.**
    *   Pre-releases `1.0.0bN` go to the beta channel, and 0.2.x stays the latest stable release until 1.0.0. `docs/migration.md` lists every removed 0.2 name and its replacement, with no deprecation shims, since this is a major version.
    *   Users roll back with `pip install "qisdebug<1"`.
    *   A run file records its schema version, and the 1.0 reader refuses 0.2 exports with a message saying they can't be loaded.

--------------------------------------------------------------------------------

### Additional Resources

*   Brainstorm brief: [qisdebug_1_0.md](qisdebug_1_0.md). It holds the full rule catalogue (section 9), redaction (10), the GUI and CLI specification (11), the MCP tools and skill (12) and packaging (13). This document refers to it where it would otherwise repeat those sections.
*   Prior art: MQT Debugger (OpenQASM, assertions, DAP), Qiskit Trebugger, Cirquo, CircInspect, LintQ and QChecker (to verify), Bugs4Q (Zenodo v1.0.0, 2023).
*   Tools whose run-file pattern this design follows: coverage.py, cProfile, VizTracer, Playwright traces, pytest.

### Future Improvements

*   **Cirq adapter.** The second adapter, using `simulate_moment_steps` for the shadow simulator and `Qid` labels for qubits.
*   **Dynamic circuits.** Exact branch enumeration under a size cap, or density-matrix simulation, instead of `skipped: dynamic`.
*   **Ideal vs noisy.** A warning against a predicted success probability, or per-line noise attribution.
*   **Live pause.** Live-pause breakpoints, built on the recorder's subscriber hook.
*   **Editor integration.** A DAP replay adapter over the run file, and SARIF export of findings to editors.
*   **Child-process recording**, with one run file per process merged by `qisdebug combine`, like coverage.py.
*   **Bugs4Q evaluation** in a pinned old-Qiskit environment, for the thesis.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

The work lands in six stages on one branch line, with a pre-release after stage 3c:

| Stage | Content | Release |
| --- | --- | --- |
| 0 | Pattern corpus and project rules | none |
| 1 | Recording core | none |
| 2 | Shadow simulation and the first checks | none |
| 3a | Assertions and the agent interface | none |
| 3b | CLI and GUI | none |
| 3c | Terminal view and one-command viewing | `1.0.0b1` |
| 4 | Baseline diff and transpile equivalence | `1.0.0` |

Every file the plan touches is listed below in the stage where it changes. "Delete" means removed from the tree; git history keeps it.

### Interfaces fixed by this plan

These are the contracts the files below implement. Names and signatures are final for 1.0. Internals may differ.

**Public API (`qisdebug/__init__.py`):**

```text
start(*, run_dir: str | Path | None = None, config: Config | None = None) -> Session
end() -> Path | None                      # path of the written run file, or None if not recording
recording() -> bool
assert_state(circuit, expected, *, atol=1e-6, label=None) -> None
assert_distribution(circuit, expected: Mapping[str, float], *, label=None) -> None
assert_equivalent(circuit, reference, *, label=None) -> None
load_run(path: str | Path) -> Run         # validated model, findings included if analysed
Config, Run, Finding, Severity, QisDebugError, RunNotFoundError, RunSchemaError, ExtraMissingError
__version__
```

**Adapter protocol (`qisdebug/core/adapter.py`):**

```text
class Adapter(Protocol):
    name: str                                        # "qiskit"
    def install(self, recorder: Recorder) -> InstallReport
    def uninstall(self) -> None
    def circuit_from_bytes(self, data: bytes, fmt: str) -> object
    def simulate(self, run: Run, program_id: str, upto_op: int | None) -> Amplitudes   # numpy array + qubit labels
    def exact_distribution(self, run: Run, execution_id: str) -> dict[str, float] | Skip
    def equivalent(self, a: object, b: object, budget: Budget) -> bool | Skip
    def checks(self) -> list[Check]                  # SDK-specific checks (S7, P2, transpile equivalence)
```

**Check (`qisdebug/core/checks/__init__.py`):**

```text
Check = Callable[[Run, CheckContext], list[Finding] | Skip]
CheckContext: adapter, budget, baseline: Run | None
Skip(reason: str)
```

**Run file (`.qdrun`, gzip JSON, schema 1):**

```text
{
  "schema": 1,
  "manifest": { qisdebug, python, qiskit, qiskit_aer, script, argv (redacted), cwd, started, ended,
                started_by: "start" | "env" | "run", seeds, analysis: {state, pid, started, version, error} },
  "programs":   [ {id, name, num_qubits, num_clbits, registers, created_at: SourceLoc, bytes_b64?, bytes_fmt?} ],
  "lineage":    [ {child, parent, via: "copy"|"assign_parameters"|"compose"|"inverse"|"power"|"transpile", at: SourceLoc} ],
  "ops":        [ {program, index, name, qubits, clbits, params, at: SourceLoc, callers: [SourceLoc]} ],
  "transpiles": [ {id, input, output, at, target, passes: [{name, duration, depth, size, changed, props_changed, bytes_b64?}], layout} ],
  "executions": [ {id, program, version, at, backend: {name, cls, target, ideal: bool}, options, pubs: [{params, counts_by_register | evs, stds}], duration} ],
  "reads":      [ {execution, register, key, at} ],
  "assertions": [ {id, program, upto_op, kind, expected, atol, label, at} ],
  "findings":   [ Finding ],
  "coverage":   { hooks: {name: attached}, hook_errors: [...], op_count_match: {program: bool}, checks: {id: "ok"|"problem"|"skipped: reason"} }
}
SourceLoc = {file (project-relative where possible), line, function, sha256 of file content}
```

**Finding:**

```text
{id, rule, severity: "problem"|"warning", tier: "A"|"B"|"C"|"D", message, evidence: {...},
 at: SourceLoc, related: [SourceLoc], target: {program, op_start, op_end, stage: "built"|"transpiled"|"executed"}, next_step}
```

**`core.query` functions** are as listed in the Technical Plan ("Surfaces"). Each returns pydantic models with `.model_dump(mode="json")` for `--json` and MCP.

**Configuration (`Config`, pydantic, frozen):**
- `run_dir` (default `.qisdebug/runs`)
- `analysis_timeout` (default `None`)
- `max_sim_memory` (default `None`, meaning a quarter of available memory)
- `redact_patterns` (default empty)
- `raise_on_assert` (default `False`)
- `include` and `exclude` path globs
- `transpile_snapshots` (`"changed"`)
- `capture_property_set` (`"changed"`)

Environment overrides are `QISDEBUG_DIR`, `QISDEBUG_INCLUDE` and `QISDEBUG_EXCLUDE`.

### Stage 0: pattern corpus and project rules

| File | Action | What and why |
| --- | --- | --- |
| `CLAUDE.md` | Modify | Rewrite to the 1.0 design: one session per process, three ways to start, findings first, the run file as the only interface between processes, findings parity in place of "both frontends", no HTML output, no live pause, the `core`/adapter import rule. The current text describes 0.2 and would steer contributors wrong. |
| `bench/patterns/README.md` | Create | Explains the corpus format, the rule that patterns target Qiskit 2.x, and that the corpus is not shipped in the wheel. |
| `bench/patterns/p01_compose_not_inplace/{buggy.py,fixed.py,expected.json}` | Create | P1, rule S1. `expected.json` names the rule, file and line that must fire on `buggy.py` and requires no problem findings on `fixed.py`. |
| `bench/patterns/p02_positional_parameters/…` | Create | P2, S6. |
| `bench/patterns/p03_measure_all_existing_clbits/…` | Create | P3, S2. |
| `bench/patterns/p04_bit_order_read/…` | Create | P4, C1. |
| `bench/patterns/p05_untouched_measured_qubit/…` | Create | P5, S5. |
| `bench/patterns/p06_gate_after_measure/…` | Create | P6, S3. |
| `bench/patterns/p07_clbit_overwritten/…` | Create | P7, S4. |
| `bench/patterns/p08_stale_transpiled_circuit/…` | Create | P8, P1. |
| `bench/patterns/p09_target_mismatch/…` | Create | P9, P2. |
| `bench/patterns/p10_estimator_layout/…` | Create | P10, S7. |
| `bench/patterns/p11_qpe_crz_vs_cp/{buggy.py,fixed.py,_qpe.py,expected.json,expectations.json}` | Create | P11, from `examples/bug_1.py`. No rule fires on it. `expectations.json` holds the states an agent or `qisdebug check` would supply (computed from `fixed.py` with `Statevector`), and `expected.json` names the first one that must fail. The expectations live in a file rather than an `assert_state` call so the script runs before stage 3a; assertions are tested in stage 3a. |
| `bench/patterns/p12_swapped_control/…` | Create | P12, tier D, same form as P11. |
| `bench/patterns/p13_iqft_missing_swaps/…` | Create | P13, tier D, same form as P11. |
| `bench/patterns/n01_noisy_backend/script.py, expected.json` | Create | Negative control N1: a correct circuit on `AerSimulator.from_backend(...)` must give `skipped: noisy or non-ideal backend`, never a problem. |
| `bench/patterns/n02_qubit_reuse/…` | Create | Negative control N2: intentional mid-circuit measure and reset must stay quiet or report `skipped: dynamic`. |
| `bench/patterns/s01_secrets/script.py, expected.json` | Create | S1: a fake token in `argv`, in `QISKIT_IBM_TOKEN`, in a `QiskitRuntimeService(token=...)` call that fails offline, and on a flagged source line. The test fails if the token appears anywhere in the output. |
| `bench/overhead.py` | Create | Measures per-op recording overhead on a 10,000-gate loop with and without recording. Prints microseconds per op for the docs. Until `qisdebug.start` exists it measures only the baseline. |
| `tests/test_pattern_corpus.py` | Create | Checks the corpus itself, without QisDebug code: every `expected.json` validates against a Pydantic schema, every expected line still holds its `line_contains` text, every script runs, buggy and fixed outputs differ where `symptom_kind` says so, and on tier D patterns the first failing expectation on `buggy.py` is the stated one while all pass on `fixed.py`. This is the stage 0 exit check. `tests/test_corpus.py` (stage 2) adds the check that QisDebug reports the expected findings. |

### Stage 1: recording core

| File | Action | What and why |
| --- | --- | --- |
| `pyproject.toml` | Modify | Switches the build backend to hatchling, with `force-include` placing `src/qisdebug.pth` at the root of `site-packages` (open question to verify on a built wheel). Sets `version = "1.0.0b0"`. Dependencies become `qiskit>=2.0`, `numpy`, `pydantic>=2.5`. Extras: `gui` (pywebview, matplotlib, pygments), `mcp` (`mcp>=2,<3`), `pretty` (rich), `aer`, `qcec` (`mqt.qcec`), `all`, `dev`, `docs`; `viz` is removed. Scripts: `qisdebug = qisdebug.cli.main:main`, `qisdebug-mcp = qisdebug.mcp:main`. Entry point `pytest11: qisdebug = qisdebug.pytest_plugin`. Package data for `qisdebug/gui/assets/**`. `[tool.semantic_release] major_on_zero = true`, so the first breaking commit produces 1.0.0. An `[tool.importlinter]` contract enforces the import direction. |
| `src/qisdebug.pth` | Create | One line, run by Python at start-up: imports `qisdebug._startup` only when `QISDEBUG` is set. It costs one environment lookup when the variable is unset. |
| `src/qisdebug/__init__.py` | Modify (rewrite) | The public API listed above. It imports only `core` modules that don't pull in qiskit. The adapter is imported inside `start()`. |
| `src/qisdebug/__main__.py` | Create | `python -m qisdebug script.py [args]` behaves like `qisdebug run`. |
| `src/qisdebug/_startup.py` | Create | Called from the `.pth` line or as `python -m qisdebug._startup script.py`. It checks `QISDEBUG_PID`, sets it if unset, calls `start()`, and prints the stderr line. In module form it runs the script with `runpy.run_path`, or a module with `runpy.run_module` when given `-m module`, after starting the session. |
| `src/qisdebug/core/__init__.py` | Create | Package marker. Re-exports nothing. |
| `src/qisdebug/core/config.py` | Create | `Config` (pydantic, frozen), with the fields listed above and environment overrides. Replaces `_config.py`. |
| `src/qisdebug/core/errors.py` | Create | `QisDebugError`, `RunNotFoundError`, `RunSchemaError`, `ExtraMissingError` (carries the extra name and a `pip install` line). Replaces `_errors.py`. |
| `src/qisdebug/core/session.py` | Create | The single `Session`: start (idempotent), end (idempotent), `atexit` registration, the `SIGTERM` handler (only if none is installed), and the end sequence from the Technical Plan. It starts the detached analyzer unless `QISDEBUG_ANALYZE=parent`. |
| `src/qisdebug/core/patches.py` | Create | The patch table: `patch(owner, attr, factory) -> bool` checks that the target exists, installs and remembers the original. `restore_all()` puts originals back. It replaces `_dispatcher.py` without refcounts or fan-out. |
| `src/qisdebug/core/recorder.py` | Create | Thread-safe in-memory record lists (slotted records), program-id and version assignment, lineage edges, the coverage record, and `build_run() -> Run`, which converts records to pydantic models once. It also offers a subscriber hook (`subscribe(callback)`) for future live features. Nothing uses it in 1.0. |
| `src/qisdebug/core/source.py` | Create | Frame walking from `sys._getframe()`, the cached per-code-object skip decision, the directory prefixes computed at `start()`, `include`/`exclude` globs, notebook cell names, and file content hashing (cached per file). |
| `src/qisdebug/core/model.py` | Create | Pydantic models for every entity in the run file schema above, plus `Finding`, `Severity` and `AnalysisState`. These replace `_events.py`. |
| `src/qisdebug/core/redact.py` | Create | Key-name redaction, value-pattern scrubbing, user patterns, and `scrub(obj)`, applied recursively to strings. |
| `src/qisdebug/core/runfile.py` | Create | `write(run, path)`: redaction, gzip JSON, write to a temporary name then rename. `read(path) -> Run`: schema N and N−1, refuses newer, refuses 0.2 exports. `replace(run, path)`: atomic update for the analyzer. |
| `src/qisdebug/core/adapter.py` | Create | The `Adapter` protocol, `InstallReport`, `Amplitudes` and `Skip`. |
| `src/qisdebug/qiskit/__init__.py` | Create | `QiskitAdapter` export. |
| `src/qisdebug/qiskit/adapter.py` | Create | `QiskitAdapter`: install and uninstall all hooks through `core.patches`, and implement the protocol methods. `simulate` and `exact_distribution` are completed in stage 2. |
| `src/qisdebug/qiskit/compat.py` | Create | Moved from `_compat.py`: `resolve()`, `qiskit_version()`, the logger. It adds a check that standard-gate methods (`qc.h`, `qc.cx`) still reach a patched path on the installed Qiskit, which feeds `coverage` and `qisdebug doctor`. |
| `src/qisdebug/qiskit/convert.py` | Create | Circuit to op records (indices after broadcasting, parameter values or names), QPY bytes to and from base64, register descriptions, and `TranspileLayout` to plain data. |
| `src/qisdebug/qiskit/hooks/__init__.py` | Create | Package marker. |
| `src/qisdebug/qiskit/hooks/construction.py` | Create | Rework of `_hooks/construction.py`. It wraps `append`/`_append`/`compose` and records ops with source locations. It wraps `copy`, `assign_parameters`, `inverse` and `power` to mint new program ids with lineage. Hook errors go to `coverage.hook_errors`. |
| `src/qisdebug/qiskit/hooks/transpile.py` | Create | Rework of `_hooks/transpile.py`. It keeps the pass callback, `_fingerprint` and the property-set diff. It records input, output, call site, target and layout, mints the output program id with a `transpile` lineage edge, and stores QPY only for changed passes. |
| `src/qisdebug/qiskit/hooks/execution.py` | Create | Rework of `_hooks/execution.py`. It wraps `AerBackend.run`, `BasicSimulator.run` and the Sampler/Estimator primitives, and records program version, backend, an option allowlist, PUB parameters, counts per register, `evs`/`stds`, timing and the submit site. **No snapshot insertion.** It marks a backend `ideal` only when it is on the allowlist and has no noise model. |
| `src/qisdebug/qiskit/hooks/results.py` | Create | Wraps `Counts.__getitem__`/`get` and `BitArray.get_counts` to record which keys user code reads, and where (for C1). |
| `src/qisdebug/cli/__init__.py` | Create | Package marker. |
| `src/qisdebug/cli/main.py` | Create | The `argparse` entry point. Stage 1 implements `run` (`script.py` or `-m module`; qisdebug's own flags go before the script and everything after it goes to the script; child process with `QISDEBUG=1`, the startup-hook fallback, `--json`, `--save`, `--fail-on-findings`), `dump` and `doctor`. Later stages add the rest. |
| `src/qisdebug/_analysis.py` | Delete | Parts move to `core/compare.py` and `core/stats.py` in stage 2. |
| `src/qisdebug/_breakpoints.py` | Delete | Live pause is removed. |
| `src/qisdebug/_compat.py` | Delete | Moved to `qiskit/compat.py`. |
| `src/qisdebug/_config.py` | Delete | Replaced by `core/config.py`. |
| `src/qisdebug/_debug.py` | Delete | Replaced by `core/session.py` and the module-level API. |
| `src/qisdebug/_dispatcher.py` | Delete | Replaced by `core/patches.py`. |
| `src/qisdebug/_errors.py` | Delete | Replaced by `core/errors.py`. |
| `src/qisdebug/_events.py` | Delete | Replaced by `core/model.py`. |
| `src/qisdebug/_store.py` | Delete | Replaced by `core/recorder.py`. |
| `src/qisdebug/_hooks/__init__.py`, `construction.py`, `execution.py`, `transpile.py` | Delete | Moved to `qiskit/hooks/`. |
| `src/qisdebug/_cli/__init__.py`, `app.py`, `commands.py` | Delete | Replaced by `cli/`. |
| `src/qisdebug/visualizer.py` | Delete | Leftover re-export. |
| `tests/conftest.py` | Modify | Fixtures: a fresh session per test that always ends, a temporary run directory, an `aer` marker that skips without Aer, and `QISDEBUG*` variables cleared. |
| `tests/_helpers.py` | Modify | Helpers to record a snippet in-process and return the built `Run`, and to run a script in a child process and load its file. |
| `tests/fake_adapter.py` | Create | A minimal non-Qiskit adapter, to prove `core` works without qiskit. |
| `tests/test_session.py` | Create | Idempotent start and end, one session per process, the exit handler writing a file, `SIGTERM` writing a file, an existing user `SIGTERM` handler left alone, and `QISDEBUG_PID` blocking child recording. |
| `tests/test_startup_hook.py` | Create | In a subprocess: `QISDEBUG=1 python script.py` writes a run file and prints the stderr line; without the variable nothing is imported (checked through `sys.modules`); `python -m qisdebug._startup` gives the same result. |
| `tests/test_source.py` | Create | The `file:line:function` and callers of ops added inside helpers, loops, `compose`, library circuits and notebook-style filenames; `include`/`exclude`. |
| `tests/test_recorder_construction.py` | Create | Replaces `test_construction.py`. Every append path, broadcasting, parameters, lineage for copy, bind, compose and inverse, and a hypothesis test that the recorded op count equals `len(circuit.data)` for random gate sequences. |
| `tests/test_recorder_transpile.py` | Create | Replaces `test_transpile.py`. Pass records, QPY only for changed passes, layout capture, a `transpile` lineage edge, and start and finish only for batched transpiles. |
| `tests/test_recorder_execution.py` | Create | Replaces `test_execution.py`. Backend and primitive records, PUB parameters, counts per register, Estimator values, the ideal flag, and a check that the backend received a circuit identical to the user's (no inserted instructions). |
| `tests/test_results_reads.py` | Create | Key reads recorded with their location for `Counts` and `BitArray`. |
| `tests/test_runfile.py` | Create | Round trip, atomic write, reading schema N−1, refusing newer schemas and 0.2 exports, and that `dump` output is valid JSON. |
| `tests/test_redaction.py` | Create | Each redaction layer, and the S1 corpus entry. |
| `tests/test_core_no_qiskit.py` | Create | Runs `core` with `fake_adapter` and fails if any `qiskit` module was imported. CI also runs it in an environment without qiskit installed. |
| `tests/test_activation.py`, `test_construction.py`, `test_execution.py`, `test_transpile.py`, `test_store.py`, `test_breakpoints.py`, `test_watch.py` | Delete | Replaced by the tests above, or features removed. |
| `.github/workflows/test.yml` | Modify | Install `.[dev]` (`viz` is gone). New jobs: `lint-imports`; a bare-wheel job that installs only the wheel, runs `QISDEBUG=1 python bench/patterns/p01_*/buggy.py`, then `qisdebug show --json`, and checks the expected finding; and a core-without-qiskit job. The smoke step also checks `qisdebug doctor` reports the startup hook. |
| `.pre-commit-config.yaml` | Modify | Add a `lint-imports` hook beside pylint and pyright. |

#### Stage 1 as built (2026-11-27)

Stage 1 landed with these differences from the table above. Each is either a decision the code forced or a smaller detail the plan left open:

- **Version.** `pyproject.toml` keeps the version semantic-release owns (`0.2.0`) instead of a hand-set `1.0.0b0`. `major_on_zero = true` is set, so the first breaking release from `main` or `beta` is numbered 1.0.0 or a 1.0.0 pre-release.
- **Shared hook state** lives in `src/qisdebug/qiskit/hooks/__init__.py` (`HookContext`), not only a package marker. It holds the active session, program creation and the append attribution rule. An append is recorded only when every frame between the user's code and `_append` is qisdebug's wrapper, a method of the same circuit, a scope object whose `.circuit` is that circuit (`_OuterCircuitScopeInterface`, which Qiskit 2.x uses for standard gates), or Qiskit's control-flow builder. Any other library frame means Qiskit is building a circuit for itself (gate definitions inside `Statevector`, `to_gate`, `copy`), which is not recorded.
- **`ProgramSpec`** is in `core/model.py`, and `Program` extends it, so `Recorder.add_program` takes one spec instead of nine arguments. Op records are an immutable `NamedTuple`; their position is set by `Recorder.add_ops` (the field is `position`, because a namedtuple field named `index` would shadow `tuple.index`).
- **Program baselines.** A program created on its first append uses the length from before that append as its baseline, so the op-count check (`coverage.op_count_match`) compares like with like.
- **Source classification is cached per filename**, not per code object. Code objects compare equal across files when their bytecode and name match.
- **`qisdebug run --dir DIR`** sets the run directory (the plan's `--save`). `qisdebug run` probes the startup hook with `QISDEBUG=probe` before choosing between `python script.py` and `python -m qisdebug._startup script.py`.
- **`src/qisdebug/cli/__main__.py`** adds `python -m qisdebug.cli`, for environments without the console script. Tests use it.
- **Session end** writes the run with `manifest.analysis.state = "pending"`. Starting the detached analyzer is stage 2.
- **Counts reads** through `BitArray.get_counts` (the Sampler path) return plain dicts and are not recorded. `Result.get_counts` and `Counts` lookups are.
- **`GenericBackendV2`** is marked noisy (not ideal), since it simulates with a noise model when Aer is installed. Its `run` is recorded as the device call; the inner simulator call is not recorded separately.
- **Import contracts** cover `qisdebug.core` and `qisdebug.cli` now; contracts for `qisdebug.gui` and `qisdebug.mcp` are added when those packages exist.

### Stage 2: shadow simulation and the first checks

| File | Action | What and why |
| --- | --- | --- |
| `src/qisdebug/core/budget.py` | Create | Memory sizing from available memory (read with `os.sysconf` on POSIX and `GlobalMemoryStatusEx` through `ctypes` on Windows, so no new dependency), `max_sim_memory`, `analysis_timeout`, and `fits(statevector_qubits=…)` / `fits(operator_qubits=…)`. |
| `src/qisdebug/core/analyzer.py` | Create | `analyze(path, *, force=False)`: claim `<run>.analyzing` with an exclusive create, set the state to `running`, run every registered check and adapter check under the budget, write findings and coverage with `runfile.replace`, set `done` or `failed`, and remove the claim. `ensure_analyzed(path)` is the reader fallback (wait for a live claim, otherwise analyse). `spawn_detached(path)` starts the platform-specific detached process. |
| `src/qisdebug/core/checks/__init__.py` | Create | The check registry, `CheckContext` and `Skip`. |
| `src/qisdebug/core/checks/structure.py` | Create | S1 to S6, each one function returning findings with source locations. |
| `src/qisdebug/core/checks/pipeline.py` | Create | P1 (executed version older than latest), P3 (impossible outcome on an ideal backend), and the G-test of counts against exact probabilities, using `adapter.exact_distribution`. |
| `src/qisdebug/core/checks/reads.py` | Create | C1, using reads and exact probabilities. |
| `src/qisdebug/core/stats.py` | Create | The G-test, the Holm correction, and impossible-outcome detection at a 1e-12 cutoff. |
| `src/qisdebug/core/compare.py` | Create | Moved from `_analysis.py`: `compare_statevector` (fixed so a global phase difference counts as a match when fidelity is 1), `compare_counts`, and the gate-alignment diff used later for baselines. |
| `src/qisdebug/qiskit/shadow.py` | Create | Rebuild a prefix or an executed version, remove idle wires and final measurements, then simulate with `Statevector`, or with Aer when installed and wider, inside the budget. Rebuild count keys per register in Qiskit's order. |
| `src/qisdebug/qiskit/checks.py` | Create | S7 (observable without `apply_layout`) and P2 (transpile target differs from execution backend). |
| `src/qisdebug/cli/main.py` | Modify | Add `analyze RUN [--force]` and `show RUN` (summary and `--json`). Readers call `ensure_analyzed`. |
| `tests/test_budget.py` | Create | Memory sizing, overrides, and `skipped: too large` with the GB figure. |
| `tests/test_analyzer.py` | Create | Claim exclusivity, a dead-process claim taken over, reader fallback after a killed detached analyzer, `--force`, the `failed` state with a scrubbed error, and atomic replace while a reader holds the old copy. |
| `tests/test_checks_structure.py`, `test_checks_pipeline.py`, `test_checks_reads.py` | Create | Each rule on minimal positive and negative cases. |
| `tests/test_stats.py`, `test_compare.py` | Create | Statistical helpers. `test_compare.py` ports the useful cases from `test_analysis.py`. |
| `tests/test_shadow.py` | Create | Prefix states against hand-computed states, key order per register, and idle-wire stripping. |
| `tests/test_corpus.py` | Create | Parametrized over `bench/patterns/`: runs each script in a child process and compares findings with `expected.json`. This is the G2 acceptance test. |
| `tests/test_analysis.py` | Delete | Ported into `test_compare.py`. |

#### Stage 2 as built (2026-11-27)

All 29 corpus cases pass: each buggy pattern gets exactly its expected rule, severity and line, every fixed pattern is clean (no warnings either), n01 and n02 report P3 as skipped for the stated reasons, and the tier D patterns produce nothing without expectations. Differences from the table above:

- **Run model additions** (schema 1, unreleased): `ExecItem.source_version` (the transpile source's op count when the run was submitted), `ExecItem.observables_layout_applied`, `Transpile.input_b64`, `Manifest.adapter`. P1 needs the first: comparing with the source's final version would flag the legitimate loop "transpile, run, extend, transpile, run". S7 needs the second: an unmapped observable cannot be told from a hand-mapped one by its contents, so the hook tags observables returned by `SparsePauliOp.apply_layout` / `SparseObservable.apply_layout`.
- **P3 compares with the built circuit.** For a transpiled circuit the reference distribution is the circuit as it was when transpiled (`input_b64`), not the executed circuit, which on an ideal backend would always agree with itself. P4 (G-test) is reported by the same check and shares its coverage entry.
- **S5 is narrow** to keep false positives down: it fires only when the qubits measured on the same line as the untouched one were all set by one shared line, the shape of a loop one short. Measuring an untouched ancilla on its own is not flagged.
- **P2 compares targets, not names**, and reports a problem only when the executed circuit uses qubit pairs or gates the backend lacks; targets that merely differ are a warning.
- **Check types live in `core/checks/base.py`**, so rule modules don't import the registry that imports them.
- **`QISDEBUG_ANALYZE`**: `background` (default, the detached analyzer), `parent` (`qisdebug run`), `off` (no automatic analysis; readers analyse on demand; used by the test suite).
- **The G-test's chi-square tail** is computed with the regularized incomplete gamma function in pure Python, so the core needs no scipy.
- **Memory cap on macOS** uses total physical memory, since macOS does not report available pages.

### Stage 3a: assertions and the agent interface

| File | Action | What and why |
| --- | --- | --- |
| `src/qisdebug/core/assertions.py` | Create | `assert_state`, `assert_distribution` and `assert_equivalent`. Each returns after one flag check when no session is recording. Otherwise it records the program, the current op count, the expectation and the source location. |
| `src/qisdebug/core/checks/expectations.py` | Create | Evaluates recorded assertions against the shadow state at their prefix, and raises at the end of analysis when `raise_on_assert` is set. It also evaluates the `check_expectations` input used by MCP and `qisdebug check`. |
| `src/qisdebug/core/query.py` | Create | The `core.query` functions from the Technical Plan. Each calls `ensure_analyzed` before returning findings. Response helpers apply top-k limits and paging. |
| `src/qisdebug/mcp/__init__.py` | Create | `main()`: prints the `pip install "qisdebug[mcp]"` line and exits 2 if `mcp` is missing, otherwise starts the server. |
| `src/qisdebug/mcp/server.py` | Create | The only module importing `mcp`. It registers the 6 tools with `MCPServer`, plus `--root`. |
| `src/qisdebug/mcp/tools.py` | Create | `run`, `list_runs`, `get_finding`, `inspect`, `check_expectation` and `diff_runs`, as plain functions over `core.query`, with the 8 KB cap. `run` uses a child process with a timeout (`SIGTERM`, then `SIGKILL` after 5 seconds). |
| `src/qisdebug/_mcp/__init__.py`, `server.py`, `tools.py` | Delete | Replaced by `mcp/`. |
| `src/qisdebug/pytest_plugin.py` | Create | The `--qisdebug` option: one run file per test, named after the test id, analysed in the pytest process after the session. A failing test's report lists the run file and its problem findings. |
| `src/qisdebug/cli/main.py` | Modify | Add `check RUN --expect FILE`, `runs` and `show --finding N`. |
| `skills/qisdebug/SKILL.md` | Create | The agent workflow from brief section 12, using only CLI commands with `--json`. |
| `tests/test_assertions.py` | Create | The cost when inactive (no recording, no imports), recording when active, evaluation, and `raise_on_assert`. |
| `tests/test_query.py` | Create | Each query function on a recorded corpus run. |
| `tests/test_mcp_tools.py` | Modify (rewrite) | The 6 tools: response size cap, root boundary, timeout, and redaction of responses. |
| `tests/test_pytest_plugin.py` | Create | Through `pytester`: one run file per test, and findings shown in the failure report. |

#### Stage 3a as built (2026-11-27)

Expectations localize every tier D pattern: `qisdebug check` names `first_failing` exactly as each `expected.json` says (p11 `buggy.py:20`, p12 `buggy.py:8`, p13 `buggy.py:27`), and every fixed script passes all its points (`tests/test_corpus.py::test_expectations_localize_tier_d`). Differences from the table above:

- **Assertions snapshot the circuit.** `Assertion` gains `circuit_b64` (the circuit's QPY bytes when the call ran) and `reference_b64` (for `assert_equivalent`), so the analyzer evaluates exactly what the assertion saw; `expected` holds `[re, im]` pairs or probabilities and is no longer a string. `assert_distribution` takes `atol` (default 1e-3, total variation). A failed assertion is finding **E1** (tier D, problem). A malformed assertion (a non-circuit, a vector whose length is not a power of two) is recorded as a recording error in coverage instead of raising, so code behaves the same with and without recording.
- **`raise_on_assert` raises from `end()`.** Analysis normally never runs in the user's process; with `raise_on_assert` set and assertions recorded, `end()` analyses in-process and raises `AssertionFailedError` (a `QisDebugError` and an `AssertionError`). A session ended by the exit handler can only print that exception.
- **Points (`core/locate.py`).** `file:line`, `file:line#k` and `circuit:op` resolve to a program prefix. Ops gain `call` (one number per hook call), so each turn of a loop on one line is its own hit; ops added inside a helper called once from the line form one hit. Without `#k`, the line's last hit is used. A prefix is simulated from recorded bytes that hold it (an assertion snapshot, an executed or transpiled copy, or a copy or binding made late enough), else rebuilt from the recorded ops when they are all standard gates.
- **Adapter protocol.** `simulate(run, program_id, upto_op)` became `prefix_state(circuit_b64, upto, budget)`, joined by `prefix_distribution`, `circuit_length`, `rebuild`, `track`, `serialize`, `load_circuit_file`, and `equivalent(a, b, budget, upto)`. Circuits still cross the boundary only as bytes or op lists.
- **Expectations** accept `state`, `distribution`, `marginals` (qubit to P(1)) or `equivalent_to` (a QPY or OpenQASM file), with default tolerances 1e-6 (fidelity), 1e-3 (total variation) and 1e-3 (marginals). `first_failing` is the earliest failing point in circuit order, not list order.
- **CLI.** `show --at` and `diff` (listed under stage 3b) landed here, since the MCP `inspect` and `diff_runs` tools need CLI equivalents for the skill. `diff` pairs the n-th execution of each run and compares the circuits as built when they ran (first divergent op with its line on each side, size, depth, counts total variation). Stage 4 replaces the pairing with matching by name, then creation `file:line` plus hit count, and adds the two-sample test. `RUN` arguments accept a path, a run id or a unique id prefix.
- **MCP.** `inspect` supports `stage="built"` only. `run(baseline=...)` adds a `baseline_diff` to the reply. Every reply is scrubbed again and cut to about 8 KB by `query.fit`, which halves the largest list until the reply fits and names what it cut. The docs build mocks `mcp` (`autodoc_mock_imports`), because the SDK cannot be imported with `TYPE_CHECKING` set, which sphinx-autodoc-typehints does.
- **pytest plugin.** A failing test's run is analysed at once for its report section; the others are analysed at session finish, and the terminal summary lists every test with problem findings. A test that runs its own session, or a `QISDEBUG=1` session, is left alone. Run files are named after the test id through an internal `start(name=...)`, and the plugin ends sessions with the internal `session.stop("off")` so no detached analyzer starts.
- **Extras.** `mcp`, `pretty`, `aer` and `all` are defined; `gui` and `qcec` are added with the stages that use them. `qisdebug-mcp` and the `pytest11` entry point are registered. Import contracts now also keep `qisdebug.mcp` away from the adapter, the CLI and Qiskit, and only `qisdebug.mcp.server` may import `mcp`.

### Stage 3b: CLI and GUI (pre-release `1.0.0b1`)

| File | Action | What and why |
| --- | --- | --- |
| `src/qisdebug/cli/render.py` | Create | Text rendering of verdicts, findings, coverage, source excerpts with the line marked, circuit excerpts and state top-k with bit order labelled. Uses `rich` when installed, otherwise plain text sized by `shutil.get_terminal_size()`. |
| `src/qisdebug/cli/main.py` | Modify | Add `show --at FILE:LINE[#iteration]`, `show --gui`, and `diff RUN_A RUN_B`. All commands are complete. |
| `src/qisdebug/gui/__init__.py` | Create | `open_window(run_path)`. It raises `ExtraMissingError("gui")` when pywebview is missing. |
| `src/qisdebug/gui/window.py` | Create | Creates the pywebview window (bootstrapping reused from `_frontends/gui.py`) and serves the assets. |
| `src/qisdebug/gui/bridge.py` | Create | The `js_api` object: one method per `core.query` call, plus `rerun(run)` (runs the same `qisdebug run` command in a child process and returns the new path) and `watch_runs()` (reports newer files in the run directory). It holds no debugging state. |
| `src/qisdebug/gui/images.py` | Create | The matplotlib histogram, Bloch and Qiskit-drawing renderers (moved from `_frontends/_render.py`), with light and dark styles. |
| `src/qisdebug/gui/highlight.py` | Create | Pygments highlighting of scrubbed source to HTML spans, for the source pane. |
| `src/qisdebug/gui/assets/index.html` | Create | The page shell for the three-pane layout. |
| `src/qisdebug/gui/assets/app.js` | Create | Preact app state: the single cursor, findings and coverage tabs, the source pane, stepping keys, comparison view and rerun banner. |
| `src/qisdebug/gui/assets/circuit.js` | Create | SVG circuit renderer from `program()` layers: gates, controls, measurements, barriers, function groups that collapse, column virtualization, click-to-cursor and highlighting. |
| `src/qisdebug/gui/assets/state.js` | Create | Probability bars with bit order labelled, the amplitude table, and image tabs. |
| `src/qisdebug/gui/assets/style.css` | Create | Layout and theme through CSS custom properties following `prefers-color-scheme`. |
| `src/qisdebug/gui/assets/vendor/preact.module.js`, `htm.module.js`, `LICENSES.txt` | Create | Vendored Preact and htm (MIT), no build step. |
| `src/qisdebug/_frontends/` (all files, including `_web/`) | Delete | Replaced by `cli/` and `gui/`. |
| `tests/test_cli.py` | Modify (rewrite) | Every command in text and `--json`, exit codes 0, 2 (missing extra) and 3 (`--fail-on-findings`), and `doctor` output. |
| `tests/test_gui_bridge.py` | Create | Bridge methods without opening a window, `rerun` through a stub, and that the bridge only calls `core.query`. |
| `tests/test_parity.py` | Create | Golden files: each corpus finding renders in the CLI text, the CLI JSON, the bridge payload and the MCP `get_finding` reply, with the same ids and locations. |
| `tests/test_frontends.py`, `test_tui.py`, `test_tui_layout.py`, `test_visualizer.py`, `test_ascii_charts.py`, `_tui_helpers.py` | Delete | Replaced or removed with their features. |
| `examples/quickstart.py`, `multi_circuit.py`, `cross_talk.py`, `phase_estimation_bug.py`, `teleport_noisy_hardware.py`, `_circuits.py`, `_qpe.py` | Modify | Ported to the 1.0 API (`qisdebug.start()`/`end()`, or no qisdebug lines at all, with a comment showing `QISDEBUG=1`). |
| `examples/bug_1.py`, `bug_1_fixed.py` | Modify | Kept as the README walkthrough of the tier D path, with an `assert_state` line in the buggy version. |
| `examples/breakpoints.py` | Delete | Live pause is removed. |
| `examples/demo.ipynb` | Modify | Ported to in-code `start()`/`end()` and `qisdebug show` in a cell. |
| `README.md` | Modify | New introduction (findings, not replay), the three ways to record, a verdict example, the GUI screenshot, the honest limits (wrong-but-valid circuits need an expectation), the extras table, and the agent section. |
| `INSTALL.md`, `docs/install.md` | Modify | The new extras and what each missing extra does. |
| `docs/index.md`, `docs/guide.md` | Modify (rewrite) | The user guide in the order of the CUJs. |
| `docs/api.md` | Modify (rewrite) | The 1.0 public API. |
| `docs/conf.py` | Modify | `PUBLIC_MODULES = {"qisdebug"}`, since `qisdebug.visualizer` is gone. |
| `docs/rules.md` | Create | The rule catalogue: what each rule detects, why it needs run-time facts, examples, and false-positive notes. |
| `docs/agents.md` | Create | MCP setup, the 6 tools, and the skill. |
| `docs/migration.md` | Create | Every 0.2 name and its 1.0 replacement or removal, and the rollback command. |
| `CONTRIBUTING.md`, `docs/contributing.md` | Modify | Corpus-first workflow for new rules (add a pattern, then the rule), the import contract, and the parity tests. |

#### Stage 3b as built (2026-11-28)

The window opens on a run, follows one cursor across the three panes, steps by instruction, line and function, compares runs and reruns the script. Every corpus finding reads the same in the CLI text, the CLI JSON, the bridge and the MCP `get_finding` reply (`tests/test_parity.py`, golden data from each pattern's `expected.json`). Differences from the table above:

- **`show --gui` starts a child.** The CLI runs `python -m qisdebug.gui RUN` (new `gui/__main__.py`) and waits for it, so the CLI never imports the GUI package. A missing pywebview is `ExtraMissingError("gui")`, exit 2. A fifth import contract keeps `qisdebug.gui` away from the adapter, Qiskit, the MCP SDK and the other surfaces, and the core, CLI and MCP contracts now forbid `qisdebug.gui`.
- **The page is served by pywebview's local server.** `index.html` loads ES modules through an import map, which some web views refuse from `file://`; pywebview serves `assets/` on 127.0.0.1 at a random port for its own window. Nothing is written as an HTML file.
- **Vendored files.** `preact.module.js` and `hooks.module.js` (Preact 11.2.0; hooks are a separate module) and `htm.module.js` (htm 3.1.1), unchanged. htm is Apache-2.0, not MIT; both licence texts are in `vendor/LICENSES.txt`.
- **Images.** `gui/images.py` draws only the Bloch spheres. The probability histogram is drawn by the page as bars, with the qubit order labelled (`|q1 q0⟩`). Qiskit's own drawing comes through a new adapter method, `draw(circuit_b64, upto, dark) -> bytes | Skip`, and `core.query.drawing`, because the GUI may not import Qiskit; it builds the figure without pyplot so it can run on pywebview's worker threads. `StateView` gains `bloch` (per-qubit Bloch vectors from the reduced density matrices).
- **New query functions.** `query.source_file(run, file)` returns a whole source file, scrubbed, with the lines that added instructions marked; it refuses any file the run attributes nothing to, so the bridge cannot be used to read arbitrary files. `RunSummary` gains `cwd`, so "a newer run of this script" means the same script in the same directory.
- **Circuit layout.** `circuit.js` lays out gates per function group, fencing groups so that a collapsed function is one box; `program().layers` is still returned and used for `depth`. Only columns in view are drawn.
- **Loading waits for analysis.** CUJ 1 has the window show "analysing" and update; the bridge's first `overview()` goes through `ensure_analyzed`, so the window shows "Loading the run…" until the findings exist. (Fixed in stage 3c.)
- **Rerun** runs `python -m qisdebug run --dir RUN_DIR SCRIPT ARGS` in the recorded `cwd` and switches to the new file. It is refused when the run had no script, when the script is gone, or when an argument was redacted (the run file no longer holds the real value). The page polls `watch_runs()` every 3 seconds and offers a newer run of the same script in a banner.
- **Comparisons** open from the Runs tab (Compare with any run in the directory), using the stage 3a `diff`; clicking the first different instruction moves the cursor. Opening comparisons from findings arrives with the stage 4 findings that carry one (baseline and failing-pass).
- **Rich output.** Renderers still return plain text (what pipes, files and tests see); `render.emit` colours it with regexes through `rich`, only on a terminal and never with `NO_COLOR` set.
- **Extras.** `gui = pywebview, pygments, matplotlib, pylatexenc` (Qiskit's matplotlib drawer needs pylatexenc). `dev` gains rich, pygments, matplotlib, pylatexenc and pywebview, the last except on Windows, where pywebview pulls pythonnet, which lags new Python releases.
- **Files.** `_frontends/` and the 0.2 tests were already deleted with the 0.2 code; `tests/test_cli.py` is new rather than rewritten. `docs/conf.py` needed no change. New: `docs/images/qisdebug-window.png` (rendered from the window's DOM with headless Chrome, since screen capture was unavailable), `examples/phase_estimation_expectations.json`, and `tests/test_gui_window.py`, which drives the real window through `evaluate_js` and runs only with `QISDEBUG_TEST_GUI=1`, since it needs a display.
- **Examples** use `BasicSimulator` so they run on a plain install; `teleport_noisy_hardware.py` uses `GenericBackendV2` with noise instead of `qiskit-ibm-runtime`'s `FakeManilaV2`. `bug_1_fixed.py` keeps the same `assert_state` as `bug_1.py`, so the walkthrough shows it pass.
- **Known gaps.** In a notebook, a finding's location is the kernel's temporary file for the cell, deleted when the kernel stops, so its source excerpt is unavailable afterwards. P3 and P4 have no corpus pattern that makes them fire, only unit tests of their statistics. The page's JavaScript is tested only by the opt-in window test.

### Stage 3c: terminal view and one-command viewing (pre-release `1.0.0b1`)

Added after stage 3b, when testing showed that a person without a display had only report commands, and that seeing a run took two commands. The design above is updated to match.

| File | Action | What and why |
| --- | --- | --- |
| `src/qisdebug/core/viewer.py` | Create | What the window and the terminal view share: `Overview` (shown before analysis has finished, with `analysing`), `analysed_overview`, `newer_runs`, `rerun_refusal`, `rerun`, and the `python -m` entry both use. Moved out of `gui/bridge.py` so the two cannot drift. |
| `src/qisdebug/tui/__init__.py`, `__main__.py` | Create | `available()`, `open_tui(run)`, and `python -m qisdebug.tui RUN`, which `qisdebug show --tui` starts as a child, like the window. |
| `src/qisdebug/tui/app.py`, `app.tcss` | Create | The Textual app: top bar, banner, findings/coverage/runs tabs, source pane (drawn a line at a time, click a marked line to move the cursor), circuit and state, status line and key footer. Reading, analysing and states run on worker threads. |
| `src/qisdebug/tui/cursor.py` | Create | The cursor and the stepping rules, the same as the page's `stepLine`/`stepFunction`. |
| `src/qisdebug/tui/diagram.py` | Create | The circuit in text: columns packed within function groups (as the SVG is), `■`/`⊕` for controls and targets, angles as multiples of π, folding a group to one block, and only the columns that fit, kept around the cursor. |
| `src/qisdebug/tui/views.py` | Create | Each pane's text from query models, testable without a terminal. |
| `src/qisdebug/gui/bridge.py`, `assets/app.js` | Modify | The bridge delegates to `core.viewer`; `overview()` no longer waits for analysis and a new `analyse()` does, so the window opens at once with "Analysing the run…" and fills in (CUJ 1 as written). The Coverage tab printed recording errors from a field that does not exist (`error`; it is `message`). |
| `src/qisdebug/cli/main.py` | Modify | `show --tui`; `run --gui`/`--tui` open the view on the new run while it is analysed, then print the verdict; `run --expect FILE` evaluates expectations in the same command (in `--json` as `expectations`; failures count for `--fail-on-findings`). `--gui` with no display (Linux without `DISPLAY`/`WAYLAND_DISPLAY`, macOS over SSH without one) says to use `--tui`. `doctor` lists textual. |
| `src/qisdebug/qiskit/shadow.py`, `checks.py` | Modify | Every shadow function runs on one long-lived thread. With the viewers calling from short-lived worker threads, Qiskit 2.6.2 crashed the interpreter in `qpy.load` (inside its Rust allocator) on a new thread once earlier threads that had used it were gone; it did not reproduce in a plain thread loop, so the fix keeps all of qisdebug's reader-side Qiskit work on a single thread instead of depending on the trigger. P2's circuit load goes through `shadow` for the same reason. |
| `pyproject.toml` | Modify | `tui = ["textual>=1.0"]`, in `all` and `dev`. A sixth import contract keeps `qisdebug.tui` away from the adapter, Qiskit, the MCP SDK and the other surfaces; the others forbid `qisdebug.tui`, and core and the CLI forbid `textual`. |
| `tests/test_tui.py` | Create | Stepping, cells, packing and folding, the window kept around the cursor, and the real app through Textual's `run_test` (no terminal needed, so it runs in CI): opens on S1 at `buggy.py:16`, keys step, runs tab compares and opens, a run nobody analysed opens and fills in, rerun switches. |
| `tests/test_parity.py` | Modify | The terminal view is a fifth surface: its finding entries and Coverage tab match the CLI for every corpus pattern. |
| `tests/test_cli.py`, `tests/test_gui_window.py` | Modify | The new flags and the display check; the window test also opens an unanalysed run. |

Fixed after first use: Rerun (in both views, from stage 3b) ran `python -m qisdebug run …`, but `python -m qisdebug` is the recorder's own entry and took `run` for the script, so the rerun recorded nothing and the next one was refused; it now runs `python -m qisdebug.cli run …`, and `tests/test_tui.py` reruns for real, twice. The terminal view shades every finding's source line by severity (the selected one brighter) and marks the cursor with `▶`, so the cursor no longer hides a finding's colour.

`qisdebug run`'s own options may also follow the script (`qisdebug run script.py --tui`): a second argparse parser over the same option definitions, with abbreviations off, reads them from the script's arguments up to a `--`, and everything after `--` goes to the script unchanged. The window now shades every finding's source line by severity, like the terminal view, and drops a cursor move whose circuit arrives after a newer overview (it had moved the cursor back to the first circuit when the analysis of an unanalysed run finished).

Both views let the user resize the panes: drag bars between the three panes and between the circuit and the state (`tui/panes.py`; in the window a `Splitter` with pointer capture, double-click to reset), and in the terminal view `<` `>` and `-` `+` for the side panes, `0` to reset. A side pane grows until the middle and the other side are at their minimum widths, taking room from the other side first.

↑ ↓ go to the previous or next clickable line of the open file (a line that added instructions to any circuit, or a finding's line), in file order, exactly as a click on it would, switching circuits as needed; with none left that way the source scrolls. ← → and `[` `]` still step within the cursor's circuit. A finding's line may add nothing to its circuit (a lost `compose`, a positional `assign_parameters`, a `counts` lookup), so `core.query.finding_position` places each finding after the instructions it names, at the version a derived circuit was read from (the lineage record at the finding's line), or after the whole circuit, and `ProgramView.stops` lists them; selecting or reaching a finding puts the cursor there, with an optional `line` so the source shows the finding's line (S1 used to open an empty derived circuit). `qisdebug.start(view="tui"|"gui")`, `Config.view` and `QISDEBUG_VIEW` open the run in that view when recording ends, so plain `python script.py` shows it; `core.viewer.open_view` (moved from the CLI with `has_display`) starts the view without `QISDEBUG_*` in its environment, and `qisdebug run`'s child (`QISDEBUG_ANALYZE=parent`) and the SIGTERM path never open one. `examples/plain_python.py` shows it.

**Check groups and ids.** Tiers A–D are replaced by four named groups that every surface lists findings and coverage under, and each check's id starts with its group's letter: S1–S7 Circuit structure (were R1–R7), P1–P4 What ran (were R8, R9, A1, A2), C1 Reading results, E1 Your expectations (was D1). `Finding.tier` becomes `Finding.group`; the run schema is 2, and schema 1 files are upgraded when read (ids, groups and coverage keys). Findings are ordered by group (groups holding a problem first, then structure, what ran, results, expectations), problems first within a group, and numbered in that order. `core.viewer.grouped_checks` gives both views the Coverage tab's grouping. Elsewhere in this document, "tier A/B/C/D" means the P/S/C/E groups.

**Checks explained.** `core.catalogue` gives every check a name, a one-line description and the noun it counts; findings carry the check's `title`. A coverage status says how much was checked (`ok: 3 assertions checked`), and a check with nothing of its kind to examine reports `n/a: no assertions in this run` instead of `ok`. Checks record the source lines they examined (`Coverage.examined`, up to 50 per check), and both views' Coverage tab lists the checks by group, explains each status, and opens a check's lines in the source. **Parameter values.** `ProgramView.bindings` maps each named parameter to the values `assign_parameters` bound it to anywhere in the run (from the aligned instructions of the bound copy, matched by name), and both diagrams draw `rz(zeta=π/2)`; the window's columns are as wide as their widest label. **Selection.** The source pane's one selection is the cursor's line (strong blue tint, bold); other finding lines keep a soft severity tint with the line number in that colour. Runs are named by when they started.

Known gaps: a circuit composed into another and never run on its own may have no recorded bytes at some prefixes, so its state shows "no recorded circuit bytes hold this point" in both views.

### Stage 4: baseline diff and transpile equivalence (release `1.0.0`)

| File | Action | What and why |
| --- | --- | --- |
| `src/qisdebug/core/checks/expectations.py` | Modify | Baseline comparison: match circuits across runs by name, then by creation `file:line` plus the hit count at that line. Then find the first divergent op with the gate-alignment diff, and run a two-sample test on counts. |
| `src/qisdebug/qiskit/checks.py` | Modify | Transpile equivalence (layout-aware, up to global phase) with first-bad-pass bisection over stored pass circuits, using `Operator` within the budget, then `mqt.qcec` when installed, otherwise `skipped: too large`. |
| `src/qisdebug/cli/main.py` | Modify | `run --save-baseline` and `run --baseline PATH`. |
| `src/qisdebug/gui/assets/app.js` | Modify | Baseline picker, and comparison views for baseline and failing-pass findings. |
| `bench/patterns/p14_transpiler_regression/…` | Create | A custom pass that breaks equivalence, for the transpile check. |
| `bench/patterns/p15_baseline_regression/…` | Create | A helper edited between two runs, for the baseline check (CUJ 4). |
| `tests/test_baseline.py`, `tests/test_transpile_equivalence.py` | Create | Circuit matching, first divergent op, bisection on the corpus entries. |

#### Stage 4 as built (2026-11-28)

P5 (transpile equivalence) and E2 (baseline) ship with patterns p14 and p15, and both views can pick a baseline. Differences from the table above:

- **P5 compares behaviour on random inputs, not unitaries.** A circuit transpiled for a 127-qubit device is a 127-qubit circuit, so no `Operator` can be built, and the `mqt.qcec` fallback is not used. `qiskit/equivalence.py` pushes three random product states through both circuits, simulating only the qubits either touches (and those the layout moves). Inputs go onto the physical qubits the initial layout chose, ancillas at `|0>`. A measured circuit is compared by its outcome distribution over the classical bits, because the transpiler may legally drop diagonal gates before a measurement (`RemoveDiagonalGatesBeforeMeasure`) or remove a final swap by measuring the other qubit (`OptimizeSwapBeforeMeasure`); a full-state comparison reported both as differences. An unmeasured circuit is compared state for state through the final layout, up to a global phase. Checked on levels 0-3, a 7-qubit line and a 127-qubit device, with Aer and numpy; dropped gates, rotated measurements and a dirty ancilla are caught. Without Aer, a check above about 2e9 gate-amplitude updates is skipped (`install Aer to check`); with it, 24 qubits and 4,400 gates take about a minute of analysis.
- **Bisection by stretches.** The pass snapshots (kept for passes that changed the circuit) are split at passes that relabel qubits (`ApplyLayout`, `SabreLayout`, the routing passes, `ElidePermutations`, `StarPreRouting`, ancilla allocation). Within a stretch every snapshot must do what its first does, so a binary search names the first pass that does not. When every stretch holds, the finding lists the relabelling passes instead. The finding is at the `transpile()` or `PassManager.run` line.
- **Simulator module.** Gate application moved from `shadow.py` to `qiskit/statevector.py`, shared by the state stepping and P5. Instructions Aer does not know (a library gate such as `QFTGate`, a subcircuit made a gate) go to Aer as their matrix; 1.0.0b1 sent them as is, so long state walks over such circuits failed.
- **E2 is its own module,** `core/checks/baseline.py`, not part of `expectations.py`. Circuits that ran with counts are matched by user-given name (Qiskit's generated `circuit-N` names are ignored), else creation `file:line` plus how many circuits that line made before. Exact distributions decide (total variation above 1e-6); a two-sample G-test on counts (`stats.two_sample_g_test`, alpha 1e-3) is the fallback. The finding is placed where the states part: the gates are aligned with `align_ops`, both circuits are stepped with `Adapter.evolve` to the end of each aligned stretch (equal stretches are cut at the first measurement), and the finding goes to the stretch after the last one where the states agree, at its first gate or changed angle. When either circuit cannot be simulated it falls back to the first differing gate; `placed_by` in the evidence says which. Same outcomes with different gates (a refactor) are not a finding.
- **The baseline is an analysis input, not part of the run file.** It travels as `Config.baseline` / `QISDEBUG_BASELINE`, so whichever process analyses (the `run` parent, the window, the terminal view, a rerun) uses it, and the run schema stays at 2. The finding's evidence names the baseline file.
- **CLI.** `--baseline PATH` would read `qisdebug run --baseline script.py` as a path, and a path on every run is a multi-step flow, so: `--save-baseline` (copies the run to `runfile.baseline_file`: `<run dir>/baselines/<path in the project>.qdrun`, the project being the directory holding `.qisdebug`; `_outside/<name>-<hash of the path>` for a script outside it and `_modules/<module>` for `-m`, so same-named scripts in different folders do not share one; the CLI and the MCP `run` tool both use it), `--baseline` (that saved file) and `--baseline-run RUN` (any run). `qisdebug analyze RUN --baseline-run OTHER` re-analyses with E2. The MCP `run` tool's `baseline` takes a run id or `saved` and now yields E2 findings as well as `baseline_diff`.
- **Picker.** The window's Runs tab has "Use as baseline" and the terminal view's runs list `b`; both call `core.viewer.use_baseline`, mark the baseline in the list and say which file findings compare with. Selecting an E2 finding moves the cursor to the gate where the states part, and a P5 finding to the transpiled circuit.
- **Comparison view.** E2 and P5 findings name the circuit they compare with, in `FindingTarget.compared_with` (`ComparedWith`: label, program, the other run's path for E2, how many instructions of each side were compared, and the other side's matching op). It is an optional field, so run files stay at schema 2. `core.comparison.comparison(path, run, finding)` builds the two sides (program views cut to the compared length, the finding's op on each, exact outcomes from `query.outcomes`) and, for E2, `aligned`: for each position in this run's circuit, the matching one in the baseline's, from the same gate alignment E2 uses. `pair_state` returns both states (through `query.amplitudes`, so stepping reuses the state cache) and their fidelity, or why there is none (a transpiled circuit is on the device's qubits). The window opens it as an overlay from the finding card (`compare.js`); the terminal view as a screen on `c` (`tui/compare.py`), which disables the main screen's keys while open.
- **Fixes from testing 1.0.0b2.** Two run-file additions, both optional so files stay at schema 2: `Run.uses` (`Use`: a tracked circuit handed to `Statevector`, `DensityMatrix`, `Operator`, `Clifford` or `to_gate`/`to_instruction` from user code, recorded by `qiskit/hooks/uses.py` through `QuantumCircuit.to_instruction`/`to_gate` and `Clifford.__init__`; S1 counts it as a use) and `Manifest.raised` (`ScriptError`: the uncaught exception the script ended with, read from `sys.last_exc` in the exit handler only, with the innermost user line). S2–S5 read every circuit sent to run, not only those whose counts came back. `run --json` keeps stdout for the JSON (the script's output is streamed to stderr and its tail kept as `stdout_tail`); `check` exits 3 when a point fails; `--finding` takes a rule when one finding has it; the MCP `run` reply adds `script_failed`/`script_raised` and never leaves `skipped_checks` empty for a script that did not finish; tool errors are raised as `ToolError` (`isError`), and the server reports its version. The release build writes the version in PEP 440 form (`.github/scripts/pep440_version.py`). The drawings moved from `core.query` to `core.drawings` to keep `query` under the module size limit.
- **Corpus format.** `expected.json` may name a `baseline` script, recorded first; `tests/_helpers.run_pattern` runs patterns for both the corpus and the parity tests.
- **Verification.** The clean-wheel smoke test runs in CI (`test.yml`). `bench/overhead.py` is run by hand: 60 µs per appended instruction with recording, 1.6 µs without (arm64), published in the guide's Limits.
- **Not done.** No "Stage 3c as built" section was written.

### Files checked and left unchanged

| File | Why it stays |
| --- | --- |
| `src/qisdebug/_frontends/*` (`base.py`, `detect.py`, `_display.py`, `_cli_session.py`, `_guided.py`, `_circuit_diff.py`, and the rest) | Not unchanged: deleted in stage 3b by the "all files" row. Listed here so the completeness check is explicit. The gate-alignment logic `_circuit_diff.py` relies on lives in `_analysis.py`, which moves to `core/compare.py`. |
| `src/qisdebug/py.typed` | Kept. The package stays typed. |
| `.github/workflows/release.yml` | Its build command is `python -m build`, which works with hatchling. Verify on the first beta release that semantic-release still stamps `pyproject.toml` and `__init__.py`. |
| `.github/workflows/commitlint.yml`, `.github/scripts/stamp_citation_date.py` | Not affected by the rewrite. |
| `docs/Makefile`, `docs/make.bat`, `docs/changelog.md`, `docs/reference.md` | `reference.md` indexes the generated module pages, which `docs/conf.py` regenerates from whatever modules exist. The others are build plumbing and the changelog include. |
| `docs/designs/qisdebug_1_0.md` | The brainstorm brief, kept as the record of how decisions were reached. |

### Verification Plan

*   **Build:** `uv build`, then `twine check --strict dist/*`. A clean virtual environment installs only the wheel and runs `qisdebug doctor`, which must report the startup hook. It then runs `QISDEBUG=1 python bench/patterns/p01_compose_not_inplace/buggy.py` and checks with `qisdebug show --json` that the expected finding appears.
*   **Unit and integration tests:** `pytest` on Linux for Python 3.10 to 3.14, and on macOS and Windows for 3.10 and 3.14 (the existing matrix). `tests/test_corpus.py` must pass every corpus entry. This is the G2 acceptance criterion.
*   **Static analysis:** `pylint src tests`, `pyright src tests` and `lint-imports`, all clean with no new suppressions, as CLAUDE.md requires.
*   **Docs:** `sphinx -W` (Read the Docs `fail_on_warning`).
*   **Core independence:** `tests/test_core_no_qiskit.py` in an environment without qiskit.
*   **Removability (G3):** a test runs each corpus script with and without recording for the same seeds and compares outputs byte for byte. It also checks that the backend received the same circuit.
*   **Secrets (G7):** corpus entry S1.
*   **Overhead:** `python bench/overhead.py` is run before each release and the result goes in the docs. It does not gate the release.


--------------------------------------------------------------------------------

*Drafted with EGM*
