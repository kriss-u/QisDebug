# QisDebug 1.0: Rewrite as a Bug-Localizing Debugger

> **Check ids were renamed after this brief** (stage 3c): R1–R7 are now S1–S7, R8 and R9 are P1 and P2, A1 and A2 are P3 and P4, C1 is unchanged and D1 is E1; tiers A–D are now the groups What ran (P), Circuit structure (S), Reading results (C) and Your expectations (E). This brief keeps the old ids as written.

**Author:** Krishna Upadhyay
**Date:** 2026-11-27
**Document type:** Brainstorm brief (multi-lens review of a feature concept)
**Repository reviewed (read-only):** `/Users/nullvector/Projects/qdebug` (package `src/qisdebug`, v0.2.0, about 12,160 lines)

## Reviewer Status

| Reviewer lens | Status |
| --- | --- |
| `egm-design` (architecture) | completed |
| `egm-codebase-details` (code inventory) | completed |
| `egm-zoom-out` (scope and simplicity) | completed |
| `egm-comprehension` (newcomer UX) | completed |
| `egm-implementation-readiness` | completed |
| `egm-structural` (module and package structure) | completed |
| `egm-inventive-catalyst` (contradictions) | completed |

Claims marked **(verify)** are reviewer beliefs about Qiskit internals or the Bugs4Q dataset that could not be checked from the repository. Reviewers could not open the Bugs4Q Zenodo artifact.

---

## Overview

The concept: rebuild qisdebug so it localizes bugs instead of replaying events. It records a run with no change to user code (flat `start()`/`end()`, or `qisdebug run script.py`). It links each recorded gate to the source line that added it. It reports where things went wrong, mainly through automatic cross-checks that need no user-written expectation:

- transpiled circuit vs source circuit equivalence
- exact statevector vs sampled counts
- ideal vs noisy simulation
- this run vs a saved run

Optional one-line assertions do nothing when qisdebug is not started. Results appear in a redesigned GUI and CLI and through an MCP server. The core is SDK-neutral, with seams for a later Cirq adapter. Live-pause breakpoints are deferred.

Success was first framed as performance on the Bugs4Q benchmark (42 real Qiskit bugs, each with a buggy and a fixed version). Bugs4Q targets older Qiskit releases, so reproducing it needs a separate pinned environment. The author's round 2 decision (see "Author decisions") moves Bugs4Q to an optional thesis-phase evaluation. The software release is accepted against an in-repo corpus of bug patterns written for current Qiskit.

The review's main conclusion, stated up front: **the four headline cross-checks mostly test the Qiskit stack against itself, not the user's program against the user's intent.** On their own they do not resolve the author's complaint that replay "doesn't help me identify any bugs". The concept becomes useful if three things change:

1. Cross-checks become one tier among several. The others are line-attributed circuit smell rules, harvested implicit expectations, assertions, and a baseline diff.
2. Checks re-simulate the recorded circuit as a separate shadow computation instead of instrumenting the user's job.
3. A versioned run file becomes the single artifact that the CLI, GUI and MCP all read.

Reviewers asked for the Bugs4Q corpus to be triaged before any check is built. The author did not accept this for the software release, because Bugs4Q needs a separate old-Qiskit environment. The in-repo pattern corpus (section 8) serves the same purpose as triage: it decides which checks come first.

---

## Analysis

### 0. The most serious objections (critique first)

1. **Blocker: cross-checks are mostly blind to user-logic bugs** (all seven lenses). A wrong qubit index, wrong gate, wrong angle, an early measure, or a bit-order misread are preserved faithfully by the transpiler and the simulator. All four checks would then report "ok". See section 1.
2. **Blocker: the Bugs4Q metric is undefined and could be circular.**
   - Bugs4Q dates from 2023. It probably targets pre-1.0 APIs such as `execute`, `BasicAer`, and possibly `qiskit.aqua` **(verify)**, while `pyproject.toml` requires `qiskit>=1.0`.
   - Porting a bug to Qiskit 2.x can erase it or change its kind.
   - Using the fixed version as the "saved run" baseline hands the tool the answer.
   - "Localized" has no definition yet.
3. **Blocker: the data the new features would build on is wrong or missing in the current code** (codebase-details, design).
   - `Timeline.snapshot_at_seq` (`src/qisdebug/_events.py:322-337`) maps snapshots to gates by ordinal. `_instrument` (`src/qisdebug/_hooks/execution.py:405-422`) skips barrier, delay and measure positions. Snapshots are also taken on the executed, usually transpiled, circuit. So any barrier or transpile shifts the state shown for a given `seq`. Gate-to-line links built on this would point at the wrong gate.
   - The hidden circuit id (`src/qisdebug/_store.py:20, 319-329`) probably survives `copy()`/`assign_parameters()` **(verify)**.
   - `_adopt_by_name` (`_store.py:383-396`) merges loop-built circuits that share a name.
   - `transpile.py:199` stamps the source id onto the transpiled output. This is part of why 31 of 42 Bell events land on one list.
4. **Blocker: no saved-run format exists.**
   - `Timeline.export` (`_events.py:436-484`) drops the fields a comparison would need: `GateEvent.operation`, `property_set`, and the circuit objects, which are excluded or exported as text drawings.
   - No loader exists anywhere in `src/qisdebug`.
   - `circuit_at` returns `None` on any restored timeline (`_events.py:372, 387-388`).
5. **Major: instrumentation changes what the user runs.**
   - `_backend_run_wrapper` (`execution.py:253-254`) submits a copy of the circuit with `SaveStatevector` inserted after every gate.
   - `_snapshot_positions` (`execution.py:426-481`) never reads `noise_model` or `method` from the backend options. Under noise, each snapshot is one random trajectory recorded as if it were the state.
   - On simulation methods that reject `save_statevector`, the user's job may fail only because qisdebug is active **(verify)**.
   - This breaks the "removable" promise.
6. **Major: recording failures are silent.** Every hook swallows its exceptions at `logger.debug`, for example in `construction.py:106-109, 146-148`, `execution.py:245-247, 531-535, 660-663` and `transpile.py:278-279, 491-492`. A tool whose job is "where it went wrong" cannot have invisible gaps.

### 1. Replay does not find bugs. Do cross-checks fix that?

**Partly. The hard part moves rather than disappears.** Each check compares two artifacts that both come from the same user code. A disagreement means the pipeline broke the program, not that the program is wrong.

| Check | What it actually detects | What it cannot detect | Localizes to |
| --- | --- | --- | --- |
| Transpiled vs source equivalence | Transpiler or custom-pass defects; running a different circuit than the one built (a stale object, the wrong circuit passed to `run`) | Any intent bug, because those are preserved faithfully | First non-equivalent transpiler pass, found by bisecting the existing pass snapshots (`transpile.py:343-357`), or the `transpile()` call site. Never a user gate line. |
| Exact statevector vs sampled counts | Too few shots, simulator faults, a mismatch between executed and built circuits | Wrong measurement mapping or endianness misreads, which are internally consistent | A measured qubit or clbit, if compared per-clbit marginal |
| Ideal vs noisy | Noise impact (triage information) | Nothing on its own. Noisy always differs from ideal, so a threshold is a hidden expectation. | Per-line noise attribution, if gate groups are ablated (expensive) |
| This run vs saved run | Regressions and Qiskit-upgrade breakage. The only check with a real expectation source: the user's own past good run. | Bugs present in both runs | First divergent gate (an LCS diff exists in `_diff_gate_events`, `_analysis.py:704`), which maps to a source line |

The existing expectation-free scan shows the ceiling. `find_anomalies` (`_analysis.py:309-329`) has four checks: non-finite amplitude, norm not equal to 1, failed or empty execution, and a depth jump. None would catch a typical logic bug.

**What reviewers propose instead: a tiered oracle model.** Report each tier's results on the pattern corpus separately, so claims about which tier catches what stay honest.

- **Tier A, pipeline integrity:** the equivalence check and the exact-vs-sampled check, merged into one "executed matches built" family.
- **Tier B, expectation-free smell rules attributed to a source line** (zoom-out, design, inventive-catalyst, readiness). These are cheap, need no expected state, and are judged more likely than Tier A to match real user bugs:
  - a gate after the final measurement on the same qubit, with no reset
  - a classical bit written twice before it is read
  - a qubit touched but never measured, or measured but never touched
  - parameters unbound at execution
  - `measure_all` added on top of existing classical bits
  - a classical register narrower or wider than the qubits measured
  - deterministic counts although an H was applied to a measured qubit
  - an EstimatorV2 observable applied to an ISA circuit without `apply_layout`
  - suppression comments (`# qisdebug: ignore[rule]`) and confidence levels, to manage false positives
- **Tier C, harvested implicit expectations** (inventive-catalyst). Patch result access (`Counts.__getitem__`, `get_counts(name)`). If user code looks up a key whose ideal probability is zero, report the line. If the bit-reversed key holds the probability mass, suggest an endianness error. A pytest plugin can also turn a failing user test or Bugs4Q test case into a finding that links the circuit state to the line.
- **Tier D, user- or agent-supplied expectations:** one-line assertions, an expected state passed by an agent through MCP, and the baseline run.

Further mechanisms that help localization:

- **Delta debugging and bisection** (inventive-catalyst, design). Bisect over pass snapshots to find the first non-equivalent pass. Bisect over aligned construction prefixes, between baseline and current, to find the first prefix whose state diverges. That takes O(log n) simulations instead of n snapshots. Each result maps to a `file:line` plus the loop iteration.
- **Metamorphic relations.** Equivalence across transpile seeds and optimization levels; counts unchanged when qubit labels and the measurement map are relabeled together. These need no oracle but multiply simulation cost.

Prior art reviewers believe exists **(verify)**: LintQ and QChecker, both static checkers for Qiskit. QChecker is reportedly evaluated on Bugs4Q. If so, it is the direct baseline, and qisdebug's claim must rest on runtime-resolved facts: real bit indices after broadcasting, `compose`, library circuits and loops, plus what actually executed.

### 2. What the main GUI screen and CLI should be organized around

**Diagnosis.** The current GUI (`src/qisdebug/_frontends/_web/index.html`, with `app.js` and `bridge.py`, 1,811 lines in total) puts an ASCII circuit, an info pane and four control rows (Watch, Mark, Break, Hits) over a slider across one merged event list. Every one of those controls is a replay-navigation tool. With no expectation written, the user has nothing to look for. "Too compact" is a symptom. The root cause is that the UI is organized around raw events instead of answers.

**Recommendation (all lenses agree): findings first, then source, then circuit.**

- **CLI default.** End every run with a printed verdict on stdout before any window opens. Exit nonzero on problems only when an opt-in `--fail-on-findings` flag is given. A suggested shape, from the comprehension lens:
  ```
  qisdebug: 3 circuits recorded, 4 checks run, 1 problem found
  PROBLEM  bell.py:14  sampled counts disagree with exact probabilities (|11> expected ~50%, got 0%; very unlikely to be shot noise)
  ok       transpiled == source (up to global phase and layout)
  skipped  exact vs sampled for 'qft': mid-circuit measurement (not supported yet)
  Open details: qisdebug show last [--gui] [--json]
  ```
- Every check ends in exactly one of `ok`, `problem`, or `skipped (reason)`. If every applicable check was skipped, the verdict is "nothing could be checked", never "no problems". This matters most for SamplerV2 users, who today get no state capture at all.
- Every problem states four things: what was compared, the observed difference in numbers, the source line (plus the pass, if relevant), and a next step.
- **GUI layout, three regions:**
  - a findings list, problems first, with skipped checks collapsed but visible
  - the user's source file, with gate-adding lines marked and the flagged line highlighted, linked both ways to the circuit
  - the circuit shown by stage tabs: Built, Transpiled, Executed
- The transpile stage collapses to one row, for example "transpile: equivalent, 31 passes, depth 2 to 5", and expands only on demand or when a pass broke equivalence.
- The timeline slider becomes a secondary "Replay" view.
- Mark A/B is replaced by automatic comparison pairs that findings open directly: source vs transpiled, and run vs baseline.
- State views (histogram, Bloch sphere, amplitudes) use matplotlib output inside the window. This is the author's stated reason for keeping pywebview.
- Each of the three regions gets its own pane. The current one-dock layout with four control rows is removed. It was the source of the "too compact" complaint.
- **No auto-launched window.** Opening a window after every run is the wrong default for terminals, CI and agents. The GUI is opened explicitly, with `qisdebug show [--gui]` or `debug.show()`.

**Author decision (round 2):** the GUI stays a native pywebview window and ships in the first release, built around this findings-first layout. There is no HTML file output of any kind. Some browsers block opening local HTML files, so a file the user has to open in a browser is not a reliable surface.

**Should DAP, VS Code, or an existing trace viewer replace a custom GUI?**

| Option | Assessment |
| --- | --- |
| DAP (Debug Adapter Protocol) / VS Code debugger | It fits source-line attribution well: recorded ops become stack frames, `supportsStepBack` gives replay, and states can appear as variables. MQT Debugger already ships DAP. Its model, however, is stopped threads and stepping; with live pause deferred, most of it has nothing to show. A post-mortem, multi-circuit trace only partly matches thread and stack semantics. **Defer** until live pause returns, then add it as a replay adapter over the run file. |
| SARIF findings export (VS Code Problems panel, GitHub code scanning) | Cheap, and it puts findings as squiggles on the exact source line in editors users already use. It cannot show state visuals. **Recommended for an early stage.** |
| Static single-file HTML report | Reviewers recommended it as the first "GUI". **Rejected by author:** some browsers block local HTML files, so it is not a reliable surface. |
| Perfetto / Chrome trace JSON | It has no quantum concepts and helps only with transpiler pass timing. **At most an optional `--export-trace`.** |
| Jupyter | Out of scope. It was added and removed before. A `_repr_html_` would be HTML output too, which the author excluded. |
| Redesigned pywebview GUI | Reviewers warned against a fifth UI stack. This is not a new stack: it keeps pywebview (already in use) and replaces only the page layout and the bridge. **Chosen by author** for the first release. It can show matplotlib images and needs no browser. |

Unclear terms a newcomer would trip on, which need definitions in docs and the UI:

- "cross-check": name the checks concretely, for example "Transpile preserved behavior" and "Sampled counts match exact probabilities".
- "saved run": say how it is saved, where it lives, and how a circuit is matched across runs.
- "removable": say what happens when qisdebug is uninstalled while assertions remain in the code.
- "no-op": say whether assertion arguments are still evaluated.
- "equivalence": say whether it is up to global phase, up to layout, and how measurements are treated.
- "Bugs4Q": thesis vocabulary; keep it out of the README hero text.

### 3. Keep, cut, or defer from the current feature set

Several features the concept lists as new already exist. `qisdebug run` exists (`src/qisdebug/_cli/app.py:53`, `_cli/commands.py:33-59`). Flat `start()`/`end()` exists. `save_timeline` exists (`src/qisdebug/_mcp/tools.py:616-627`). **Live-pause breakpoints are already implemented**, not merely planned:

- `_PauseGate` and `BreakpointRegistry` (`_store.py:44-219`)
- the breakpoint methods in `_debug.py:260-303`
- MCP `background=True`, `poll_run`, `resume_run` and `stop_run` (`tools.py:127-230`)

So "defer" means deleting or parking working code.

| Feature | Recommendation | Reason |
| --- | --- | --- |
| Three hook layers (`_hooks/construction.py`, `transpile.py`, `execution.py`) | **Keep, rework** | The hooks have cross-version tests and are the most fragile and valuable part. `construction.py:88-110` is where source location gets captured. The transpile pass callback and `_fingerprint` (`transpile.py:81-128, 286-308`) are sound. |
| `_dispatcher.py` refcounted patching | **Simplify (Q5 decided: one active session per process)** | It has no Qiskit imports and is already SDK-neutral. With one session, the refcounts, the fan-out to several stores and the "widest requirement" capture policy (`execution.py:17-26`) all go away. What's left is a patch table that checks each target exists, installs the patch and restores it. |
| `TelemetryStore` (`_store.py:222-458`) | **Keep, minus breakpoints** | Replace the breakpoint check in `add_event` (`_store.py:405`) with a plain subscriber hook. Later breakpoints, live GUI updates and MCP streaming then subscribe without touching the hot path. |
| `compare_statevector`, `compare_counts` (`_analysis.py:149-219`) | **Keep as arithmetic; fix** | The fixed `atol=0.02` ignores shot count. A global-phase difference gives fidelity 1.0 but `matched=False`. |
| `diff_timeline_points` (`_analysis.py:810-878`) | **Keep** | It is the engine behind the baseline diff. |
| `find_anomalies` (`_analysis.py:309-329`) | **Keep and expand** into the Tier B smell-rule registry | Each rule is one function returning a finding with a source line. No plugin framework. |
| Watches (`_render.py:452-488, 733-856`, MCP `_watches` at `tools.py:52`) | **Cut from the default UI; keep the helpers** | Superseded by showing state at a selected source line. The numeric helpers (`_analysis.py:332-429`) serve assertions and the MCP. |
| Recorded-timeline breakpoints (`_frontends/_breakpoints.py`, 844 lines) | **Cut** | Replaced by "jump to next finding". |
| Live-pause breakpoints | **Delete or park behind a flag (open question Q6)** | This is the most complex concurrency code. `_PauseGate.block` waits with `timeout=None` (`_store.py:99`), so a same-thread breakpoint outside MCP background mode deadlocks. It sits on every `add_event`. |
| Mark A/B (`_render.py:491-714`, `_circuit_diff.py`) | **Cut as a user concept** | Replaced by automatic pairs. `_circuit_diff.py` can back the comparison view. |
| Property-set diff (`transpile.py:311-378`) | **Keep capture behind config; remove from the default view** | It serves transpiler developers, not the primary user. It is useful as evidence on a "first non-equivalent pass" finding. |
| Textual TUI and guided wizard (`_tui.py`, `_guided.py`, most of `_cli_session.py`; about 2,200 lines) | **Cut, or move to a `tui` extra** | They are the only reason `textual` is a core dependency. |
| MCP tools (about 30 in `tools.py`) | **Trim to about 5, findings-first** | See section 7. |
| `visualizer.py` re-export shim | **Cut** | Leftover. |

**Rewrite or incremental?** Zoom-out and codebase-details recommend keeping the hooks, dispatcher, store and event models, and rebuilding only the data model, the checks and the surfaces. Treated that way, this is a findings-first rebuild rather than a ground-up rewrite. It still breaks the public API, the MCP tools and the export format, so the author ships it as 1.0.0 (see "Author decisions (round 3)").

### 4. SDK-neutral core and the adapter boundary

The current core is not SDK-neutral. Core models hold live Qiskit objects:

- `GateEvent.operation: Any` (`_events.py:56`)
- `TranspilePassEvent.circuit` (`_events.py:113`) and `TranspileFinishedEvent.circuit` (`_events.py:141`)
- `StateSnapshotEvent.statevector` (`_events.py:176`)
- `Timeline.circuit_at` imports qiskit (`_events.py:375`)

The core object also depends on the frontends: `_debug.py` imports `get_frontend` at the top. MCP depends on a frontend module: `_mcp/tools.py` imports `WatchTarget`, `format_statevector` and `render_watch` from `_frontends/_render.py`.

Reviewer consensus is to **keep the neutral layer thin and data-only**:

- The core owns the run IR as plain data:
  - `Program` and `ProgramVersion` records with lineage edges: built, copied, bound, transpiled (pass), composed. New ids are minted on copy, bind and transpile.
  - `Op` records: name, qubit and clbit labels, params as numbers or strings, `SourceLoc`, program-version id.
  - PUB records (circuit version, parameter array, observables, shots or precision), with results stored per binding index.
  - Content-addressed artifacts: QPY or OpenQASM 3 bytes, `.npy` arrays.
- The core also owns the `Finding` schema, the `Check` protocol and registry, budgets, ranking, the run-file reader and writer, the assertions entry point, and one protocol-free `query` facade.
- The Qiskit adapter is the only package that imports qiskit. It owns the hooks, IR conversion (including `TranspileLayout`), a frame-skip predicate for source attribution, the shadow oracle (`qiskit.quantum_info`, plus optional Aer), and the implementations of checks that need SDK semantics.
- **Layout-aware equivalence cannot be SDK-neutral** in any useful way. It needs initial and final layout, ancillas, global phase and routing permutation. A naive neutral check would flag every routed circuit. The recommendation is to keep the interface in core and the implementation in the adapter.
- **Prove "Cirq-ready" with tests, not abstractions:**
  - a fake in-repo test adapter
  - a CI job that imports the core without qiskit installed
  - import-linter contracts enforcing the dependency direction
- Optionally, a one-day Cirq spike validates the IR. Cirq uses `Qid` objects instead of integer indices, uses Moments, has no pass-manager callback, and has native `simulate_moment_steps`.

Dependency rules (structural lens):

- core imports nothing in qisdebug outside core
- adapters import core only
- the CLI, GUI and MCP import `core.query` and `core.findings`, never adapters, and never each other
- adapter selection goes through a registry or entry point

The zoom-out objection stands: abstract seams designed before a second implementation exists tend to be wrong. Anything beyond the IR, the adapter protocol and the oracle port is speculative.

### 5. Packaging: keep the core install minimal

Current base dependencies are `qiskit>=1.0`, `pydantic>=2.5`, `typer>=0.12`, `rich>=13` and `textual>=0.60` (`pyproject.toml:32-38`). The extras are `aer`, `viz`, `gui`, `mcp`, `dev` and `docs` (`pyproject.toml:40-61`).

Import facts from the codebase lens:

- `textual` is imported only by `_tui.py:43-48` and `_guided.py:48-54`.
- `rich` is imported at module top in `cli.py:24` and `_cli_session.py:18`.
- `typer` is used only by `_cli/app.py`.

Two constraints pull against each other:

- pip has no default extras (PEP 771 is a draft). If qiskit leaves the base, `pip install qisdebug` installs a debugger that can debug nothing.
- If `typer` moves to an extra, `qisdebug run` breaks on a base install.

Recommended option (structural, readiness):

- **Base:** core, the Qiskit adapter, `qiskit`, `numpy`, `pydantic` (or a lighter schema library; open question Q12), and a plain report-oriented CLI built on stdlib `argparse`.
- **Extras:**
  - `aer` (noisy checks, Aer shadow runs)
  - `pretty` (rich styling)
  - `gui`
  - `mcp`
  - `viz`
  - `qcec` (optional large-circuit equivalence through MQT QCEC)
  - `tui` (only if the TUI survives)
  - `all`
- Missing-extra errors give an install hint, not an `ImportError`.
- A CI job installs the bare base and runs `qisdebug run`.
- `import qisdebug` and the assertion functions must not import GUI, CLI or heavy numeric modules.
- Split distributions (`qisdebug-core` plus `qisdebug`) are deferred until a Cirq adapter actually ships.

A related defect: `_mcp/server.py:17` imports `mcp.server.mcpserver.MCPServer`, while `pyproject.toml` allows `mcp>=1.0`. If 1.x exposes only `mcp.server.fastmcp` **(verify)**, a user with mcp 1.x gets a misleading "not installed" hint from `_mcp/__init__.py:26-33`. Pin the range that provides the import.

### 6. The primitives and dynamic-circuit capture gap

Statevector capture is skipped in these cases (all in `src/qisdebug/_hooks/execution.py`):

- **Primitives** (StatevectorSampler/Estimator, BackendSamplerV2/EstimatorV2, Aer V2) are never instrumented: `instrumented=False` at `643-650`.
  - `_inside_primitive` makes the backend wrapper bail out (`241-242`).
  - Estimator results carry no counts, and PUB parameter values are not recorded (`_pub_counts`, `761-772`).
  - `join_data().get_counts()` (`769-770`) probably merges all parameter-sweep positions into one histogram **(verify)**.
  - `ExecutionFinishedEvent` has no fields for Estimator `evs`, `stds` or observables (`_events.py:195-203`).
- `parameter_binds`: `359-364`.
- Reset, initialize, kraus, superop and set-state instructions: `55-57, 457-459`.
- Control flow: `452, 457-459, 484-489`.
- Mid-circuit measurement: `460-468`.
- Width above `max_statevector_qubits` (default 12): `446-451`.
- Snapshot truncation at 256: `470-480`.
- Non-Aer and hardware backends are not instrumented.
- Batched `transpile([...])` records no per-pass events (`transpile.py:84-89, 117-120`).

SamplerV2 is the modern default path. As a result, **the exact-vs-sampled check as currently plumbed would not run on most code users write today.** Bugs4Q-era code mostly uses `execute`/`backend.run`, so the benchmark could overstate coverage of modern code.

**Recommended resolution (five of seven lenses): shadow execution.**

- Never modify the user's payload. Record exactly what ran (bound circuit, parameters, shots, backend, options, results).
- Compute reference artifacts separately, at `end()` or on demand, with `qiskit.quantum_info.Statevector`/`Operator`, or an Aer ideal run.
- This covers primitives, removes the most fragile hook path, works on saved runs, and needs no Aer for the reference.
- **Rule: zero extra jobs on remote or hardware backends.**

Specific requirements:

- **Exact vs sampled:**
  - Strip final measurements and marginalize through the measure qubit-to-clbit map.
  - Rebuild Qiskit count keys: little-endian, per register, including clbits never measured. Produce per-register results for SamplerV2 `BitArray`.
  - Keep an allowlist of ideal backends.
  - **First tier: impossible outcomes.** An observed bitstring with exact probability below 1e-12 is a definite finding.
  - **Second tier: a G-test or chi-square** with an explicit alpha (1e-3 was suggested), corrected for multiple comparisons across checks.
  - Record `seed_simulator` and `shots` so findings can be reproduced.
- **EstimatorV2:** compute the exact `expectation_value` and compare it with the returned `evs` as a z-test using `stds` or `precision`, on the ISA circuit with idle wires stripped.
- **Dynamic circuits:** in v1, report mid-circuit measurement, reset and control flow as `skipped: dynamic`, never as pass. Later, use density-matrix simulation or exact branch enumeration under a cap.
- **Budgets:**
  - Full operators cost 4^n complex entries: about 268 MB at 12 qubits, about 4 GB at 14.
  - Use a single budget object: an operator-method cap of about 12 qubits; a random-input-state method up to about 24; stabilizer methods for Clifford circuits; optional MQT QCEC above that; caps on bytes and seconds.
  - Above every cap the result is "unchecked: too large", never "pass".

### 7. MCP vs skills

The current MCP server runs user scripts in-process through `runpy.run_path` (`tools.py:143, 168`). Concrete hazards:

- Helper modules the script imports stay in `sys.modules`, so after an agent edits a helper and reruns, the old code runs.
- `print()` in the target script probably writes into the JSON-RPC stdio channel **(verify)**.
- `except Exception` does not catch `SystemExit` or `BreakpointStopped` (a `BaseException`, `_store.py:25`).
- There is no timeout, and state is module-global (`tools.py:51-52, 72`).
- `export_events` emits statevectors as `[[re, im]]` lists (`_events.py:474-475`). That is tens of KB of tokens per snapshot at 10 qubits.

Recommendation (zoom-out, design, inventive-catalyst, codebase-details):

- **Run every script in a subprocess** (`qisdebug run --json --save DIR`) that writes the run file. The MCP tools become stateless queries over run files.
- **The agent API is findings-first:** a `run_script`/`diagnose` call returns at most about 10 ranked findings, each with `file:line`, check name, evidence summary and an artifact handle. Drill-down tools (`get_circuit_at`, `get_state_at` returning the top-k amplitudes, `compare(expected)`, `diff_baseline`) paginate and have byte caps.
- **Skills:** agents with a shell get about 90% of the value from `qisdebug run --json` plus a short skill document. The skill is what teaches an agent to supply expectations (Tier D), the tier that catches intent bugs. Ship the skill document in either case. Keep MCP as a thin wrapper over the same `core.query`, as the existing `tools.py`/`server.py` layering already requires.

### 8. Staged build order and the smallest first release that localizes real bugs

**Author decision (round 2):** Bugs4Q targets older Qiskit releases. Reproducing it means a separate pinned environment and porting work that can erase or change the bugs. The software release therefore does not depend on it.

Instead, the release is accepted against an **in-repo bug-pattern corpus** (`bench/patterns/`, not shipped in the wheel). Each entry is a small buggy/fixed pair written for current Qiskit 2.x, with the expected finding and its `file:line`. Sources:

- the bug categories in Bugs4Q, re-expressed as new 2.x code rather than ported
- common Qiskit questions on Stack Exchange (bit order, `measure_all` on existing classical bits, missing `apply_layout`, unbound parameters)
- the existing examples (`examples/bug_1.py` / `bug_1_fixed.py`, `phase_estimation_bug.py`, `cross_talk.py`)

The corpus starts with about 12 to 15 pairs and becomes the regression suite for every check. Its known weakness is that the tool's author writes both the bugs and the checks. It shows that the checks work, not how often they catch bugs in the wild. Claims about real bugs need an outside corpus.

**Bugs4Q stays available for the thesis phase** as an optional evaluation in a pinned old-Qiskit environment, with the protocol below. The protocol is kept here so it isn't lost. It does not gate the release.

The reviewers' original Bugs4Q triage protocol: classify all 42 pairs by:

- bug category: user circuit logic; classical post-processing or bit order; transpiler or Qiskit-internal; crash or API misuse; deprecated API; other
- whether the bug ports to Qiskit 2.x. A port counts only if the buggy and fixed ports still differ on the original Bugs4Q test.
- which oracle tier (A to D) could, in principle, fire on it

That table decides the feature set. If most portable bugs are user-logic bugs, Tier B and C rules come before the Tier A equivalence check. Crash-class bugs are already localized by a Python traceback. They should count in the denominator as out of scope rather than be hidden.

Metric definitions reviewers asked to fix in advance:

- **Detection:** at least one problem finding on the buggy version, with no access to the fixed version.
- **False-positive rate:** problem findings on the fixed version.
- **Localization@k:** a reported location falls inside the fix's diff hunk, among the top k findings. Report k=1 and k=5. Define how multi-line fixes count.
- **Leakage rule:** the fixed version may be used only to score results, never as a baseline input. Report baseline-diff results with the fixed version as baseline separately, labeled as circular.
- **Baselines:** no tool (traceback plus print), an LLM agent without qisdebug, and an LLM agent with qisdebug. Add QChecker or LintQ if they are confirmed to report Bugs4Q results.
- **Development and held-out split,** because the same person builds the tool and the benchmark. With 42 bugs, report per bug, not only percentages.
- Pin the Qiskit and Aer versions. Keep ported bugs in a separate directory (`bench/bugs4q/`, not shipped) with a license note, since Zenodo terms may apply.

The smallest first release is in the staging table below.

### 9. Bug-pattern corpus and rule catalogue (round 5)

The corpus and the rules are one decision: each pattern needs a rule that catches it, and each rule needs a pattern proving it works. Three Qiskit behaviours several rules depend on were checked on qiskit 2.6.2 on 2026-11-27:

- `assign_parameters([...])` binds in the alphabetical order of `qc.parameters`, not creation order. With `theta` created before `alpha`, `rx(theta)` received the second value.
- `measure_all()` on a circuit that already has classical bits adds a second register named `meas`, so count keys become `"00 00"`.
- `compose()` returns a new circuit and leaves the original unchanged unless `inplace=True`.

**Runtime-only** in the tables below means a static linter reading the source cannot decide it reliably. It needs loop-resolved indices, the actual parameter objects, the layout, or which circuit actually ran. This column is qisdebug's claim against LintQ and QChecker. A rule marked "static would also catch" is still worth shipping, but it is not a differentiator.

#### Rule catalogue for 1.0

| Id | Rule | Tier | Severity | Runtime-only? | Fact it needs |
| --- | --- | --- | --- | --- | --- |
| R1 | A circuit returned by `compose`, `inverse`, `assign_parameters`, `copy` or `power` is never used afterwards (not run, transpiled, composed or drawn) | B | problem | Partly: static tools see an unused return value, but not that it is a circuit, or used only through aliases | Program-version lineage |
| R2 | `measure_all()` called on a circuit that already has classical bits | B | warning | Yes, when the circuit came from a helper or library | Clbit count at the call |
| R3 | A gate acts on a qubit after its last measurement, with no later measurement, so it cannot affect the results | B | warning | Yes (loop-resolved indices) | Resolved qubit indices per op |
| R4 | A classical bit is written by two measurements with no read or condition in between, so the first result is lost | B | warning | Yes | Resolved clbit indices |
| R5 | A measured qubit has no gate acting on it before measurement, so it always reads 0 | B | warning | Yes (off-by-one loops) | Resolved indices per op |
| R6 | `assign_parameters` given a positional sequence while creation order differs from the alphabetical order Qiskit binds in | B | warning | Yes | Parameter objects, creation order |
| R7 | An EstimatorV2 observable is applied to a transpiled circuit with a non-trivial layout without `apply_layout` | B | problem | Yes | `TranspileLayout`, observable width |
| R8 | The executed circuit is an older version than the latest version of the same program (gates were added after `transpile`) | A | problem | Yes | Lineage plus the executed version id |
| R9 | A circuit was transpiled for one target and executed on a backend with a different target | A | problem | Yes | Transpile target vs backend target |
| C1 | User code reads a counts key whose ideal probability is about 0 while the bit-reversed key holds the probability mass | C | problem | Yes | Shadow exact probabilities and the key lookup |
| A1 | A sampled outcome has exact probability below 1e-12 on an ideal backend | A | problem | Yes | Shadow simulation, ideal-backend allowlist |

R1 and R8 need the program-version lineage from stage 1. C1 needs the result-access patch, so it moves from stage 4 to stage 2: it is the only automatic rule that catches the most common Qiskit confusion, bit order.

#### Pattern corpus for 1.0 (`bench/patterns/`)

Each entry is a buggy/fixed pair of scripts plus an `expected.json` naming the rule and `file:line` that must fire on the buggy script. The fixed script must produce no problem finding.

| # | Pattern | Caught by | Automatic? |
| --- | --- | --- | --- |
| P1 | `qc.compose(sub)` without `inplace=True`; the subroutine is silently dropped | R1 | yes |
| P2 | `qc.assign_parameters([theta_val, alpha_val])` with parameters created as `theta`, `alpha` | R6 | yes |
| P3 | `measure_all()` added to a circuit built with a classical register; user then indexes counts as if they had 2 bits | R2 | yes |
| P4 | Reading `counts["01"]` expecting qubit 0 = 0, qubit 1 = 1 (little-endian misread) | C1 | yes |
| P5 | Loop `for i in range(n - 1): qc.h(i)` leaves the last qubit untouched, and it is measured | R5 | yes |
| P6 | Rotation added after `measure` on the same qubit, intended before it | R3 | yes |
| P7 | Two qubits measured into the same classical bit (`measure(1, 0)` copy-paste) | R4 | yes |
| P8 | `tqc = transpile(qc)` then more gates added to `qc`, then `tqc` run | R8 | yes |
| P9 | Transpiled for one fake backend, run on another | R9 | yes |
| P10 | Estimator observable not mapped with `apply_layout` after transpiling | R7 | yes |
| P11 | QPE kickback with `crz` where `cp` is needed (`examples/bug_1.py`) | Assertion, baseline or agent expectation (Tier D) | **no** |
| P12 | `cx(1, 0)` where `cx(0, 1)` was meant | Tier D | **no** |
| P13 | Inverse QFT missing its final swaps | Tier D | **no** |
| N1 | Negative control: a correct circuit run on a noisy `AerSimulator.from_backend(...)` | A1 must report "skipped: noisy backend", not a problem | false-positive guard |
| N2 | Negative control: an intentional mid-circuit measure and reset for qubit reuse | R3/R4 must stay quiet or report "skipped: dynamic" | false-positive guard |

**The honest result this predicts:** 10 of 13 bugs are caught with no user input. The 3 that are not (P11 to P13) are wrong-but-valid circuits: the program does exactly what the code says. They need an assertion, a saved baseline from a known-good run, or an agent that knows the intended algorithm. The README and the thesis should say this directly. These are the bugs where the MCP and skill path earns its place, because an agent can supply the expected state the user never wrote down.

**Known weakness, restated:** the author writes the patterns and the rules, so 10 of 13 shows the rules work, not how common these bugs are. Rules R2, R3, R5 and R6 are from long-standing Qiskit questions, which is weak outside evidence. Outside users' feedback during the beta is the stronger signal.

### 10. Secret redaction (author requirement, round 5)

Run files leave the user's machine more than ordinary logs do: MCP sends findings to an agent (and so to the agent's model provider), and users attach run files to bug reports or share them with collaborators. A credential that lands in a run file goes wherever the file goes.

**Where secrets could enter a run file:**

- the `QiskitRuntimeService` account: `token`, plus `instance` and `url`. A `repr()` or attribute dump of a service, backend or job object can carry them.
- script arguments (`argv`), for example `--token ...`
- environment variables, if a manifest records them (for example `QISKIT_IBM_TOKEN`)
- exception messages and tracebacks stored in a finding or the coverage record
- source excerpts, if a hard-coded token sits on or near a flagged line
- `repr()` fallbacks for values with no JSON form (the current property-set snapshot uses `repr()`, `_hooks/transpile.py`)

**Design:** redaction happens in one place, the run-file writer. Every surface reads the run file, so nothing can bypass it. It has four layers:

1. **Never record what isn't needed (allowlists, not denylists).**
   - Environment variables are not recorded, except `QISDEBUG_*` and version information.
   - Backends are recorded as name, class, qubit count and an allowlist of run options (`shots`, `seed_simulator`, `method`, `noise_model` presence). No `repr()` of service, backend or job objects.
   - Source is stored as path, line, function and content hash, never as text. The GUI reads source from disk when it displays it.
2. **Key-name redaction.** Any dict key, keyword argument or `--flag` (`--flag value` and `--flag=value`) whose name matches `token|secret|password|passwd|api[_-]?key|apikey|credential|auth|bearer|private[_-]?key` has its value replaced with `[REDACTED]`.
3. **Value-pattern scrubbing on every string before it is written.** It covers IBM Quantum tokens (long hex strings), IBM Cloud API keys, `Bearer ...` headers, URLs with embedded `user:pass@`, and common provider key formats (AWS, GitHub, OpenAI-style `sk-...`). Matches become `[REDACTED:<kind>]`. Users can add patterns through config (`redact_patterns`). There is no option to turn redaction off.
4. **The MCP and GUI layers apply the same scrubber** to anything they read from disk at display time (source excerpts, file paths), since that content never went through the writer.

**Acceptance test (corpus entry S1):** a script that puts a fake token in `argv`, in `QISKIT_IBM_TOKEN`, in a `QiskitRuntimeService(token=...)` call that fails without network access, and hard-coded on a flagged source line. The test then searches every byte of the run directory and every MCP response for the fake token, and fails if it appears anywhere.

**Limits, stated in the docs:** redaction is best effort. A secret in a custom format with an unremarkable variable name can get past pattern scrubbing. The allowlist layer is the main defence, because what is never recorded cannot leak. Users who handle unusual credentials should add `redact_patterns`.

Alternative considered: Yelp's `detect-secrets` library for layer 3. It has more detectors, but it is built for scanning repositories and is heavy for a write-path scrubber. The built-in scrubber covers the formats a Qiskit user is likely to have. `detect-secrets` stays an option if users report misses.

### 11. GUI and CLI specification (round 6)

#### One idea: everything follows a single cursor

The current GUI has four independent controls (watch, mark, break, hits) and a slider, and each one moves its own state. The 1.0 GUI has **one cursor**: a position `(program version, op index)`, plus the selected finding if there is one. Every pane shows that cursor:

- Clicking a finding moves the cursor to the op the finding names.
- Clicking a source line moves it to the last op that line added.
- Clicking a gate moves it to that gate.
- Stepping moves it one op, one source line, or one function at a time.

Replay is cursor stepping, not a separate mode. Watches are not needed, because the state pane always shows the state at the cursor.

#### Layout

```
+--------------------------------------------------------------------------------------+
| run: bell.py  2026-11-27 14:02  [v]  | 1 problem  3 warnings  2 skipped | baseline [v] [Rerun] |
+---------------------+----------------------------------+-----------------------------+
| [Findings] Coverage | bell.py  _qpe.py                 | circuit [bell v]            |
|                     |  12  qc = QuantumCircuit(3, 3)   | [Built] Transpiled Executed |
| PROBLEM C1          |  13  qc.h(0)              (1 op) |                             |
|  bell.py:27         |  14  qc.cx(0, 1)          (1 op) |  q0 -[H]--*-----[M]-        |
|  counts['01'] has   |> 15  qc.cx(1, 2)          (1 op) |  q1 -------X--*--[M]-       |
|  ideal p=0; '10'    |  16  inverse_qft(qc)     (9 ops) |  q2 ----------X--[M]-       |
|  has p=0.5          |  ...                             |        ^ cursor             |
| WARNING R5          |  27  print(counts['01'])         |  [inverse_qft v] (collapsed)|
|  ...                |                                  +-----------------------------+
| v Not checked (2)   | call path: main.py:40 >          | State after op 3 (cx q1,q2) |
|                     |   bell.py:15                     | probabilities | amplitudes  |
|                     |                                  | Bloch | counts vs exact     |
+---------------------+----------------------------------+-----------------------------+
| <  >  op 3/14    [ ]  by line    { }  by function     ====o==================  scrubber |
+--------------------------------------------------------------------------------------+
```

**Top bar**
- Run picker: every run under `.qisdebug/runs/`, newest first.
- Verdict counts.
- Baseline picker: none, a saved baseline, or any earlier run.
- **Rerun:** runs the same `qisdebug run` command again in a child process, then switches to the new run. Edit, rerun, compare is the main debugging loop, and the GUI should not make the user go back to the terminal for it.
- When a newer run appears on disk, a banner offers to switch to it.

**Left pane: Findings | Coverage tabs**
- Findings are grouped problem, then warning. Each shows the rule id, a one-line message with numbers, and `file:line`.
- "Not checked" is collapsed but always visible, with the reason for each skipped check.
- The Coverage tab lists every rule and check with ok, problem or skipped. It also shows hook errors and whether gate counts matched `len(circuit.data)`. Coverage is how the GUI meets G4 (no silent gaps). An empty findings list says "No problems found by 11 rules; 2 checks skipped (see Coverage)", never just "no problems".

**Center pane: source**
- Shows the file the cursor's op came from, syntax-highlighted with Pygments on the Python side (no JavaScript highlighter).
- The gutter marks every line that added ops, with a count ("9 ops"). The finding's line is highlighted.
- A line inside a loop shows an iteration picker ("iteration 2 of 4"), since one line can add many ops.
- Under the code is the **call path** of the cursor's op (from the up to 4 parent frames recorded in stage 1), each entry clickable. The source shown has gone through the redaction scrubber (section 10).

**Right pane, top: circuit**
- Circuit picker, then stage tabs **Built / Transpiled / Executed**.
- The circuit is drawn as **SVG generated in the page from the run file's ops**, not as a Qiskit drawing. This is a deliberate replacement for the current `<pre>` text drawing, because SVG gates can be clicked, highlighted and linked to source lines, and an image or text drawing cannot.
- A "Qiskit drawing" toggle shows `qc.draw("mpl")` output, for users who want Qiskit's own picture.
- **Grouping by function:** ops that came from one call of a user function (from the call path) can collapse into one labeled box, for example `inverse_qft`. This is where source attribution pays off in the circuit view: a 500-gate circuit becomes a dozen boxes the user recognises from their own code.
- Large circuits render only the visible columns.
- **Transpiled tab:** a one-line summary ("31 passes, depth 2 to 5, equivalent"). It expands into the pass list, with passes that changed the circuit marked. Selecting a pass shows the circuit after it and its property-set changes. Qubit labels show the layout (`q0 -> Q3`).
- **Executed tab:** the exact circuit that ran, including any lineage gap (rule R8 shows here as "built version has 2 more ops").

**Right pane, bottom: state at the cursor**
Four tabs, each computed by the shadow simulation (section 6) for the cursor's prefix:
- **Probabilities:** a bar chart, with bit order labelled on the axis (`q2 q1 q0`), since bit order is the most common confusion.
- **Amplitudes:** the top 16 by magnitude, with phase.
- **Bloch:** one sphere per qubit, from matplotlib, as today.
- **Counts vs exact:** sampled counts against exact probabilities. This is the evidence view for A1 and C1, so the impossible outcome or bit-reversed key is visible, not only stated.

Matplotlib images are rendered in a light or dark style matching the window theme. Above 12 qubits (the cap), the pane says "state not computed: 14 qubits exceeds cap 12" instead of staying blank.

**Bottom bar: stepping**
- `<` `>` (or arrow keys): one op.
- `[` `]`: one source line ("step over").
- `{` `}`: one function call ("step out").
- A scrubber shows the whole run with finding positions marked on it.

**Comparison view.** It opens from a finding or from the baseline picker, never through a manual Mark A/B step. The right pane splits into A and B with differences highlighted, using the existing gate-alignment diff (`_analysis.py:704`). Rule R8 opens Built vs Executed. Baseline diffs open run vs baseline at the first divergent op. A transpiler finding opens before and after the failing pass.

**Keyboard:** `j`/`k` move through findings, `Enter` jumps to a finding, `/` filters findings, `?` shows help. Every action has a key, and the help screen is generated from one key table.

#### Implementation notes

- **Frontend code:** Preact with `htm`, vendored into the package (about 10 KB, no Node build step). It replaces the 600-line hand-wired `app.js`. A three-pane app with a shared cursor needs components and state; vanilla DOM code for this is where the current GUI became hard to change.
- **Theme:** CSS custom properties following `prefers-color-scheme`, as already required for the light and dark palette.
- **Bridge:** the pywebview `js_api` object exposes only query calls, each one a thin call into `core.query`, the same facade MCP uses:
  - `runs()`
  - `findings(run)`
  - `coverage(run)`
  - `source(path)` (scrubbed)
  - `program(version)` (ops, layers and groups)
  - `state(version, op)`
  - `transpile(version)`
  - `compare(a, b)`
  - `rerun(run)`

  The bridge holds no debugging state of its own (unlike the current `TimelineBridge`). The cursor lives in the page.
- **Reused from 0.2:** the window bootstrapping in `gui.py`, the matplotlib renderers (`_render.py:383-441`), the image lightbox, and the gate-alignment diff. Everything else in `_frontends/` is replaced.

#### CLI

The CLI is report-first and non-interactive in 1.0. It covers the same findings, coverage, source and state as the GUI, in text:

- `qisdebug run script.py [args]` prints the verdict (section 2), then the path of the run file.
- `qisdebug show [RUN]` prints the findings list and coverage summary. `RUN` defaults to the latest run.
- `qisdebug show [RUN] --finding N` prints one finding:
  - the message and evidence numbers
  - the source excerpt with the line marked and the call path
  - a text drawing of the circuit around the op
  - the state at that op (top amplitudes and probabilities, with bit order labelled)
- `qisdebug show [RUN] --at FILE:LINE` prints the same for the ops that line added, which works without a finding.
- `qisdebug show --gui` opens the window on the same run.
- `qisdebug diff RUN_A RUN_B` prints the baseline comparison.
- `--json` on every command outputs the query facade's result as-is. This is what agents and the skill use.
- Colour and tables come from `rich` when the `pretty` extra is installed. Otherwise the output is plain aligned text, with widths from `shutil.get_terminal_size()`.

**Cut from 1.0:** the interactive Textual TUI. The author asked for a CLI and a GUI. A report CLI with `--finding` and `--at` covers what a terminal user needs, without a third interactive surface to keep in step. An interactive TUI can come back later as a `tui` extra over the same query facade, if users ask for it.

**Parity rule (replaces the CLAUDE.md "both frontends" rule):**
- Every finding, coverage entry and state view reachable in the GUI is reachable from `qisdebug show` and from MCP, because all three call `core.query`.
- Golden-file tests check that a finding renders on every surface.
- Interaction (clicking, stepping, grouping) is GUI-only and needs no CLI equivalent.

### 12. Agent interface: MCP tools and skill (round 7)

The 0.2 server has 26 tools (`src/qisdebug/_mcp/tools.py`). Most return raw material, such as event lists, statevectors and watch readings, and leave the agent to find the bug. 1.0 has **6 tools**, findings first. Each is a thin call into `core.query`. The server keeps no state between calls: everything lives in run files on disk.

| Tool | Arguments | Returns | Replaces in 0.2 |
| --- | --- | --- | --- |
| `run` | `script`, `args=[]`, `timeout_s=120`, `baseline=None` | `run_id`, verdict counts, up to 10 ranked findings (id, rule, severity, one-line message, `file:line`), coverage summary, the last 40 lines of stdout and stderr (scrubbed) | `run_script`, `poll_run`, `resume_run`, `stop_run`, `find_anomalies`, `list_timelines`, `get_timeline_summary` |
| `list_runs` | `limit=10` | run id, script, time and verdict per run | `list_timelines` |
| `get_finding` | `run_id`, `finding_id` | the full evidence, source excerpt (5 lines either side, scrubbed), call path, circuit excerpt around the op, top-8 state at the op | `get_events`, `get_circuit_text`, `get_state_snapshot`, `get_property_set` |
| `inspect` | `run_id`, `at` (`file:line`, `file:line#iteration`, or `circuit:op`), `stage="built"`, `top_k=8` (max 64) | ops added at that point, circuit excerpt, top-k amplitudes as `[basis, magnitude, phase]`, per-qubit P(1) | `read_watches`, `add_watch`, `get_state_snapshot`, `get_timeline` |
| `check_expectation` | `run_id`, `expectations`: a list of `{at, state \| distribution \| marginals \| equivalent_to}` | for each expectation: pass or fail, fidelity or total variation distance, the basis states that differ most, and the first failing `at` | `compare_statevector`, `compare_counts` |
| `diff_runs` | `run_a`, `run_b` | first divergent op with `file:line` on each side, count and state deltas, depth and size deltas | `diff_timelines` |

**`check_expectation` is the tool for the bugs no rule catches** (P11 to P13 in section 9). The agent knows the intended algorithm, so it writes the expected state at a few source lines, for example "after line 16, qubits 0 to 2 are in uniform superposition". The tool reports the first point where the actual state departs from the expected one, which localizes a wrong-but-valid circuit. Taking a list of points lets the agent narrow down step by step. qisdebug still never decides what the program should do. The agent supplies that, as the 0.2 design intended.

Other rules:

- **Response size cap:** about 8 KB per response by default. Lists are paged and amplitudes are top-k only, never full statevectors.
- **Process model:** `run` starts `qisdebug run --json` as a child process, with a timeout that kills the process group. This fixes the in-process `runpy` hazards from section 7: stale modules, script output corrupting the protocol channel, and `SystemExit` escaping.
- **Workspace boundary:** the server takes `--root` (default: the directory it was started in) and refuses scripts outside it.
- **Secrets:** every response has gone through the run-file redaction, and source excerpts are scrubbed again when read (section 10).
- **Dependency:** `mcp>=2,<3`. The server imports `mcp.server.mcpserver.MCPServer`, which only exists in mcp 2.x (checked: mcp 2.3.0 installed on 2026-11-27). `pyproject.toml` currently allows `mcp>=1.0`, so an mcp 1.x install fails to import.

**CLI equivalents, so the skill works without MCP.** Every MCP tool has a CLI command with `--json`:

| MCP tool | CLI command |
| --- | --- |
| `run` | `qisdebug run script.py --json` |
| `list_runs` | `qisdebug runs --json` |
| `get_finding` | `qisdebug show RUN --finding N --json` |
| `inspect` | `qisdebug show RUN --at FILE:LINE --json` |
| `check_expectation` | `qisdebug check RUN --expect expectations.json --json` (new command) |
| `diff_runs` | `qisdebug diff RUN_A RUN_B --json` |

**Skill document (`skills/qisdebug/SKILL.md`, shipped in the repository and the docs).** It teaches any agent with a shell the debugging workflow:

1. Run the script with `qisdebug run --json` and read the findings.
2. If a finding names a line, open it with `show --finding`, fix it, rerun, and confirm with `diff`.
3. If there are no findings but behaviour is wrong, write expectations for the intended algorithm at a few lines and run `check`. Narrow the range until the first failing line is found.
4. Rules the agent must follow:
   - Never report "correct" when coverage shows skipped checks.
   - Never paste full statevectors into the conversation.
   - Treat findings marked warning as leads, not as conclusions.

MCP and the skill are two front doors to the same query facade. Agents with a shell can use the skill alone. MCP serves agents without a shell, and agents that work better with typed tools.

### 13. Packaging and extras (round 7)

| Install | Adds | Enables |
| --- | --- | --- |
| `pip install qisdebug` | `qiskit>=2.0`, `numpy`, `pydantic` | Recording, the startup hook, all rules and checks (shadow simulation with `qiskit.quantum_info`), run files, the plain-text CLI (`argparse`; `typer` is dropped), assertions, the pytest plugin |
| `[gui]` | `pywebview>=5`, `matplotlib`, `pygments` | The native window, Bloch and histogram images, the Qiskit matplotlib drawing toggle, source highlighting |
| `[mcp]` | `mcp>=2,<3` | The `qisdebug-mcp` server |
| `[pretty]` | `rich` | Colour and tables in CLI output |
| `[aer]` | `qiskit-aer` | Aer as the shadow simulator for larger circuits, and noisy-backend handling |
| `[qcec]` | `mqt.qcec` | Equivalence checks above the 12-qubit cap |
| `[all]` | all of the above | |

The `viz` extra is merged into `gui`. Matplotlib is only used to draw images in the window.

**What a missing extra does.** It never raises an `ImportError` traceback.

| Situation | Behaviour |
| --- | --- |
| `qisdebug show --gui` without `[gui]` | Prints `The GUI needs the gui extra: pip install "qisdebug[gui]"` and exits with code 2 |
| `qisdebug-mcp` without `[mcp]` | The console script is always installed. It prints the same kind of install line and exits with code 2. |
| Equivalence check above 12 qubits without `[qcec]` | A coverage entry: `skipped: 14 qubits exceeds cap 12; pip install "qisdebug[qcec]" for larger checks` |
| No `[pretty]` | Plain aligned text, with no message |
| No `[aer]` | Shadow simulation uses `qiskit.quantum_info`; checks that need Aer are skipped, with the reason |

**`qisdebug doctor`** replaces `qisdebug version`. It prints:
- the qisdebug, qiskit, Aer and Python versions
- which extras are installed
- whether each hook attaches on the installed Qiskit, including whether standard gates pass through the patched path (section 9)
- whether the startup hook file is present and fires
- the run directory in use

**Packaging risk (verify in stage 1):** the `.pth` startup hook must be installed at the root of `site-packages`, outside the `qisdebug` package. setuptools has no clean way to place a file there from `package-data`. hatchling supports it with `force-include`. Stage 1 should confirm the approach on a built wheel, and switch the build backend to hatchling if needed. The release workflow builds with `python -m build`, which works with either backend.

**CI checks for packaging:**
- A bare `pip install qisdebug` runs `qisdebug run` on a corpus script and produces findings.
- `import qisdebug` does not import `webview`, `mcp`, `rich` or `matplotlib`.
- The startup hook fires on every supported Python version.

---

## Goals vs. Non-Goals

### Goals

- **G1. Localize, not replay.** Every reported problem cites a `file:line` (or a pass and the `transpile()` call site for transpiler findings), the evidence in numbers, and a next step.
- **G2. Accepted on the in-repo pattern corpus.**
  - Every buggy pattern produces its expected finding at the expected `file:line`.
  - Every fixed pattern produces no problem finding.
  - Results are reported per oracle tier.
  - Bugs4Q numbers are a thesis-phase goal, not a release gate.
- **G3. Removable, as an acceptance test.**
  - With qisdebug inactive or uninstalled, user output is bit-identical for the same seeds.
  - `end()` restores every patch.
  - qisdebug never changes the payload the user's backend receives.
  - Assertions cost one flag check when inactive.
- **G4. No silent gaps.** Every check ends `ok`, `problem` or `skipped (reason)`. Every run carries a capture-coverage record: layers attached, recording errors per hook, skip reasons, and a check that the gate-event count matches `len(circuit.data)`.
- **G5. One artifact, thin surfaces.** A versioned run file is the single source for the CLI text and `--json` output, the pywebview GUI, MCP, and run-vs-run diff.
- **G6. Minimal base install.** A base install runs `qisdebug run` and produces findings. UI, MCP, Aer, TUI and visualization stacks are opt-in extras.
- **G8. No secrets in run files or MCP responses.** Redaction happens at the run-file writer through allowlists, key-name redaction and value-pattern scrubbing (section 10). Corpus entry S1 searches all output for a planted fake token.
- **G7. Published overhead.** Source attribution takes at most about 2 µs per appended instruction, measured on a 10,000-gate build loop (readiness lens target; the author should confirm the number).

### Non-Goals (this iteration)

- Live-pause breakpoints, a DAP adapter, and stepping.
- A shipped Cirq adapter. Only the IR, the adapter protocol and a fake test adapter.
- Hardware-specific debugging, and any extra job on remote or hardware backends.
- Line-level provenance for transpiled gates. Transpiler findings are attributed at pass level.
- Exact checks for dynamic circuits (mid-circuit measurement, reset, control flow). They are reported as skipped.
- Any HTML file output (static report, notebook `_repr_html_`). Some browsers block local HTML files.
- Reproducing Bugs4Q in a pinned old-Qiskit environment, until the thesis phase.
- Claiming to detect bugs where the program does exactly what its code says and no tier has an oracle.
- Multi-agent coordination features (unchanged from the current CLAUDE.md).

---

## Alternatives Weighed

| Alternative | Outcome |
| --- | --- |
| Rely on the four expectation-free cross-checks as the headline detection mechanism | Rejected by reviewers: they compare the Qiskit stack against itself and are blind to user-logic bugs, which are likely the bulk of Bugs4Q **(verify by triage)**. Kept as Tier A among four tiers. |
| Use the Bugs4Q fixed version as the "saved run" baseline when scoring detection | Rejected by reviewers: real users never have the fixed version, so it leaks the answer and inflates the score. Allowed only for scoring localization, and reported separately. |
| Keep instrumenting the user's job with `SaveStatevector` after every gate (`execution.py:253-254, 391-481`) | Rejected by reviewers: it changes what runs (method selection, fusion, noise trajectories), can fail the user's job, never covers primitives, and cannot apply to hardware. Replaced by shadow re-simulation of the recorded circuit. |
| Ideal vs noisy as a pass/fail detection check | Rejected by reviewers: noisy output always differs from ideal, so any threshold is a hidden expectation. At most a warning against a predicted success probability, or a per-line noise attribution. Deferred past v1. |
| A fixed tolerance for counts comparison (`atol=0.02`, `_analysis.py:189-219`) | Rejected by reviewers: it ignores shot count and produces routine false alarms on uniform distributions with 3 or more qubits at 1024 shots. Replaced by impossible-outcome detection plus a G-test or chi-square with multiple-comparison correction. |
| A fully SDK-neutral equivalence check over a neutral IR | Rejected by reviewers: correct equivalence needs layout, final permutation, ancillas and global phase, which are SDK semantics. A neutral version would flag every routed circuit. The interface stays in core, the implementation in the adapter. |
| A rich neutral circuit IR plus abstract Cirq adapter seams designed now | Rejected by reviewers: seams designed without a second implementation are usually wrong, and Cirq differs structurally (`Qid`, Moments, no pass-manager hook). Only a data-only IR, the adapter protocol, a fake test adapter and import-linter contracts. |
| Map snapshots to gates by ordinal (`_events.py:322-337`) | Rejected by reviewers: barriers, measures, truncation and transpilation shift the mapping. Each snapshot must carry the identity of the instruction it follows. |
| Circuit identity through an inherited hidden attribute plus name adoption (`_store.py:20, 383-396`) | Rejected by reviewers: copies probably share ids **(verify)**, loop-built circuits that share a name merge, and source and transpiled circuits share one timeline. Replaced by program versions with lineage edges. |
| Rebuild a custom interactive GUI first (a fifth UI stack) | Rejected by reviewers: it does not fix the missing findings model, and the UI has already churned four times. **Overruled in part by author:** the GUI ships in the first release, but on the existing pywebview stack and only after the findings model and run file exist (stage 3b). That way it renders findings instead of raw events. |
| Static HTML report as the first GUI | Rejected by author: some browsers block opening local HTML files. No HTML file output in any form. |
| Gate the release on a ported Bugs4Q subset | Rejected by author: Bugs4Q targets older Qiskit and needs a separate pinned environment; porting can erase bugs. Replaced by an in-repo 2.x bug-pattern corpus for acceptance, with Bugs4Q kept as an optional thesis-phase evaluation. |
| Live-pause breakpoints kept for possible future need | Rejected by author for now: the author has not used them and accepts shipping the core feature first, then adding features when a real need appears. |
| Several concurrent `QisDebug` instances per process | Rejected by author: no known user needs it. It forces refcounted patches, fan-out to several stores and a "widest requirement" capture policy. Replaced by one active session per process. |
| Start recording as a side effect of `import qisdebug` | Rejected: assertions import qisdebug, so leaving one in the code would turn recording on in production. The `QISDEBUG` startup hook (round 4) gives zero-edit recording, triggered only by the variable. |
| `qisdebug run` as a separate in-process runner (`runpy` in the CLI process) | Rejected: two mechanisms to maintain, plus stale `sys.modules` and shared state. `qisdebug run` sets `QISDEBUG=1` and runs a child process, the same path the MCP server uses. |
| Release as 0.3.0 | Rejected by author: the change breaks the 0.2 API, so it ships as 1.0.0, with `1.0.0bN` pre-releases first. |
| DAP / VS Code as the primary UI now | Rejected by reviewers for this iteration: DAP's stopped-thread and stepping model has little to show without live pause, and it ties the best experience to one editor family. Kept as a later replay adapter over the run file. |
| Perfetto or a generic trace viewer as the main view | Rejected by reviewers: it has no quantum concepts (circuits, states, counts). It is useful only for pass timing, as an optional export. |
| Auto-open a GUI window after every `qisdebug run` | Rejected by reviewers: wrong for terminals, CI and agents. Print the verdict; the GUI is opt-in. |
| Draw the circuit with Qiskit's text or matplotlib drawer as the main view | Rejected: neither can be clicked or linked to source lines. An SVG drawn from the run file's ops is the main view, and the Qiskit matplotlib drawing is a toggle. |
| Keep vanilla JavaScript for the redesigned GUI | Rejected: a three-pane app sharing one cursor needs components and state. Vendored Preact with `htm` adds about 10 KB and no build step. |
| Keep the Textual TUI and the print/input loop as two CLI modes | Rejected by reviewers: two extra surfaces, about 2,200 lines, and the only reason `textual` is a core dependency. The CLI becomes report-oriented; the TUI moves to an extra or is dropped. |
| Keep the CLAUDE.md rule that every feature lands in the GUI, CLI and MCP together (`CLAUDE.md:232-238, 283-294`) | Rejected by reviewers: it triples the cost of each check and blocks a staged release. Replaced by **findings parity**: every finding is reachable from all surfaces, checked by golden-file contract tests. Interaction features stay local to one surface. |
| Move qiskit out of the base install now (separate `qisdebug-core` distribution) | Rejected by reviewers for now: pip has no default extras, so a plain install could debug nothing. Deferred until a Cirq adapter ships. |
| Run MCP scripts in the server process with `runpy` | Rejected by reviewers: stale `sys.modules`, a likely corrupted stdio channel, uncaught `SystemExit`, no timeout, global state. Replaced by a subprocess per run writing a run file. |
| Keep about 30 MCP tools that emit raw event lists and statevectors | Rejected by reviewers: token cost (31 of 42 Bell events are passes; statevectors are emitted as `[[re, im]]` pairs) and no ranking. Replaced by about 5 findings-first tools with byte caps. |
| Skills only, no MCP | Rejected by author: MCP is wanted and works. Reviewers agree to keep it as a thin wrapper and also ship a skill document. |
| Keep live-pause breakpoint code in the store's hot path while "deferred" | Rejected by reviewers: it runs on every `add_event` and can deadlock (`_store.py:99`, `timeout=None`). Delete it or park it behind a flag, and replace it with a subscriber hook. |
| Assertions that insert instructions into the user's circuit (MQT style) | Rejected by reviewers: they change the circuit and are not removable. Assertions record a lazily evaluated expectation bound to a program version and prefix. |
| Assertions that raise by default when they fail | Not decided (open question Q9). Reviewers lean to recording a finding by default, with raising as a config option, because raising changes program behavior. |
| `with QisDebug():` as the primary pattern | Rejected by author: it forces re-indenting user code. Flat calls stay primary. |

---

## Key Decisions & Staging for Next Steps

### Recommended decisions (reviewer recommendations, pending the author)

1. **Findings model first.** Introduce `Finding` (check id, severity, evidence, statistic, p-value or tolerance, shots, seed, source locations, localization kind, next step) and a coverage record. Every surface renders these.
2. **Versioned run file as the boundary.**
   - Layout: a directory with `manifest.json` (schema version; qisdebug, qiskit, aer and Python versions; argv; seeds; backend options), circuits in QPY with the QPY version recorded, arrays in `.npz`, events in JSON Lines.
   - Source locations are stored as a project-relative path, line, function and a file content hash.
   - The reader accepts schema N and N-1 and refuses newer schemas. Files are never rewritten in place.
   - 0.2.x exports are explicitly not loadable.
   - Default location: `./.qisdebug/runs/<timestamp>/`.
3. **Shadow computation, never payload modification.** Checks run after `end()` or on demand, under one budget object. There are no extra jobs on remote or hardware backends.
4. **Source attribution mechanism.**
   - Walk up from `sys._getframe` (not `inspect.stack()`) to the first frame outside the qiskit, qiskit_aer, qisdebug, numpy and stdlib directories, resolved once at `start()`.
   - Record `file:line:function` plus up to about 4 parent user frames, and cache the exclusion check per code object.
   - Handle notebook cell filenames, and allow include and exclude settings.
   - `compose` and library circuits attribute to the call line, with a child-ops list.
5. **Construction coverage tests per supported Qiskit minor version.** Verify that `qc.h()`/`qc.cx()` still pass through a patched path. Qiskit 2.x may route standard gates through `_append_standard_gate` or native code **(verify)**. Add a `len(circuit.data)` consistency check.
6. **Fix `qisdebug run` semantics** (`_cli/commands.py`):
   - set `sys.path[0]` to the script's directory
   - pass through `SystemExit.code`; use 130 for `KeyboardInterrupt`
   - add `-m module`
   - qisdebug flags go before the script; everything after it goes to the script
   - `--json`, `--save`, `--fail-on-findings` (a distinct exit code), and no auto-GUI
7. **Surface parity rule.** Replace the CLAUDE.md "both frontends" rule with findings parity plus "no surface computes data". Update CLAUDE.md before code changes, including the correction that primitives never get snapshots (`CLAUDE.md:123-126` vs `execution.py:643-650`).
8. **Versioning and rollout.**
   - **Author decision: ship as 1.0.0.** `major_on_zero=false` in `pyproject.toml` means semantic-release turns a breaking change on 0.x into 0.3.0. Set `major_on_zero = true` (or bump the version by hand once) before the first breaking commit lands on the beta branch.
   - Ship pre-releases (`1.0.0bN`) on the beta channel to the Qiskit users the author plans to contact. Promote to 1.0.0 only once the run-file schema and the `Finding` fields have stopped changing. 1.0 tells users the API is stable, and churn after it means 2.0.
   - Keep 0.2.x on main until Bugs4Q numbers exist.
   - List every removed symbol (breakpoint condition exports in `__init__.py:25-32`, the `QisDebug` class, MCP tool names, `QISDEBUG_FRONTEND`) in a 0.2 to 1.0 migration guide. A major version bump allows a clean break, so no deprecation shims.
   - User rollback is `qisdebug<1`.

### Author decisions (round 2)

1. **Source-line smell rules (Tier B) are the core of the first release.** They are the only tier that catches user-logic bugs without the user writing an expectation. Accepting this makes the tool partly a runtime-aware linter. Its claim against static checkers (LintQ, QChecker) rests on resolved runtime facts: real bit indices after broadcasting, `compose`, library circuits and loops, and what actually executed.
2. **The GUI ships in the first release, as a native pywebview window.** It uses the findings-first, three-pane layout from section 2 and shows matplotlib output. There is no HTML file output of any kind, because some browsers block local HTML files.
3. **Bugs4Q does not gate the release.** It needs a separate old-Qiskit environment. Acceptance uses the in-repo 2.x bug-pattern corpus (section 8). Bugs4Q moves to an optional thesis-phase evaluation.
4. **Live-pause breakpoints are removed for now.** Features are added later when a real need appears.
5. **The defaults below are accepted** unless the author overrides one.

### Author decisions (round 3)

1. **Ship as 1.0.0.** The release breaks the 0.2 API, MCP tools and export format. Pre-releases go out as `1.0.0bN`. See recommended decision 8 for the `major_on_zero` change this needs.
2. **One active session per process.** Calling `start()` while a session is active does nothing and returns the active session, which is what calling `start()` twice does today. The refcounted multi-instance dispatcher shrinks to a plain patch table. This reverses the CLAUDE.md "independently scoped instances" design, which has to be rewritten in stage 0.
3. **`start()` and `end()` are optional.** Two ways to record:
   - **No code edits (primary):** `qisdebug run script.py [args]` and `python -m qisdebug script.py`. The runner starts the session before the script and ends it, writing the run file, after the script finishes, even if it raises.
   - **In code (optional):** `qisdebug.start()` / `qisdebug.end()` at module level, to record only part of a script or to work in a notebook. If `end()` is never called, an `atexit` handler ends the session and writes the run file. That replaces the current `ResourceWarning`.
   - **Rejected: starting on import or through an environment variable read at import.** That would patch Qiskit as a side effect of `import qisdebug`. Assertions import qisdebug, so leaving one in the code would turn recording on in production. The explicit runner gets zero-edit recording without that risk.

### Author decisions (round 4): how recording starts

The author wants both in-code calls and an environment variable. They share one mechanism:

1. **Startup hook.** The package installs a `.pth` file that Python runs at interpreter start. It checks `os.environ.get("QISDEBUG")` and does nothing else when the variable is unset: no imports, about one dictionary lookup.
2. **`QISDEBUG=1 python script.py`** starts the session before user code runs and ends it at exit, writing the run file. The user keeps their normal command and changes no code. `QISDEBUG_DIR` overrides the run-file location (default `./.qisdebug/runs/<timestamp>/`).
3. **`qisdebug run script.py [args]`** is a thin wrapper. It sets `QISDEBUG=1` and runs the script in a child Python process, then prints the verdict from the run file. The MCP server's `run_script` uses the same path, which gives the subprocess isolation reviewers asked for in section 7.
4. **In-code `qisdebug.start()` / `qisdebug.end()`** use the same single session. If the env var already started recording, `start()` does nothing. `end()` stops recording early.
5. **`pytest --qisdebug`** (a pytest plugin, stage 3a) records each test. A failing test's assertion links to the recorded circuit state.

Risk controls:

- **Visible.** Every env-var session prints one stderr line: `qisdebug: recording (QISDEBUG=1) -> <run dir>`. A stray `QISDEBUG=1` in a shell profile cannot record silently.
- **Child processes.** Workers from `multiprocessing` or parallel `transpile` inherit the variable. In 1.0 only the process where the hook first ran records. It sets a marker with its PID, and children skip recording. Recording children is deferred.
- **Fallback if Python restricts `.pth` startup code.** Only the bare `QISDEBUG=1 python ...` route breaks. `qisdebug run` falls back to starting the session itself through `runpy` inside the child, and in-code calls are unaffected. A test in CI checks that the hook fires on every supported Python version.
- **Production.** Nothing records without the variable or an explicit `start()`. Leftover assertions do not start recording.

### Defaults for the reviewers' open questions

These were open questions Q1 to Q15 in the first draft. Each now has a default the author can override.

| # | Question | Default |
| --- | --- | --- |
| Q1 | Rewrite or incremental? | Incremental on the recording layer: keep the hooks, `_dispatcher.py` and the store. Rewrite the data model (program versions, source locations, run file), the checks and all three surfaces. Ship as 1.0.0 (author decision, round 3). |
| Q3 | Qiskit floor | `qiskit>=2.0`. Supporting 1.x doubles the hook test matrix for a shrinking user base. |
| Q5 | Concurrent multi-instance support | **Decided by author:** one active session per process. |
| Q6 | Live pause: delete or flag? | Delete it, including `_PauseGate`, `BreakpointRegistry`, the breakpoint MCP tools and `background=True`. Git history keeps the code. A store subscriber hook leaves room to bring it back. |
| Q7 | Native-window rule and the old GUI | Decided: pywebview stays and the page is redesigned. The old four-row dock is removed in 1.0. |
| Q8 | Flat calls: module functions or instance methods? | **Revised after Q5:** module-level functions over the one session, `qisdebug.start()` / `qisdebug.end()`. With one session per process, an instance object adds nothing. Both calls are optional (round 3). |
| Q9 | Assertions: record or raise? Removal story? | Record a finding by default; `raise_on_assert=True` in config raises instead. Assertions live in the base install, so `import qisdebug` always works where the package is installed. Removing qisdebug from a project means deleting the assertion lines, the same as removing logging calls. |
| Q10 | Thresholds and budgets | Impossible-outcome cutoff 1e-12; G-test alpha 1e-3 with Holm correction across checks; exact-check cap of 12 qubits; overridable per check through config. Recording overhead is measured and published, not fixed in advance. |
| Q11 | Baseline: explicit or automatic? | Explicit: `qisdebug run --save-baseline` and `--baseline PATH`. Circuits are matched across runs by name, then by creation `file:line` plus the hit count at that line. |
| Q12 | Keep pydantic? | Keep it. The project already uses it, and the run-file schema benefits from validation. |
| Q13 | MQT QCEC as an optional extra | Yes, as an optional `qcec` extra for equivalence checks above the 12-qubit cap. It is a dependency, not a competitor. |
| Q15 | SARIF in the first release? | No. Add it after 1.0.0, since it is cheap and puts findings in editors. |

### Open questions for the author

- **Q2 (thesis phase).** If Bugs4Q is used later: pin an old environment or port the bugs? Is the fixed version used only for scoring? Who signs off on the protocol, the author or the thesis advisor?
- **Q14 (thesis).** Is the thesis contribution passive capture with full-lifecycle coverage, or measured bug localization? The second needs an outside bug corpus, which brings Q2 back.
- **Rule severities.** Section 9 marks R2 to R6 as warnings and R1, R7 to R9, C1 and A1 as problems. Should warnings count toward `--fail-on-findings`? Default: no, problems only.

### Staging

| Stage | Content | Exit criterion |
| --- | --- | --- |
| **0. Pattern corpus and rules rewrite (no product code)** | Write the first 12 to 15 buggy/fixed pairs in `bench/patterns/` for Qiskit 2.x, each with its expected finding and `file:line`. Rewrite CLAUDE.md for the new rules: findings parity instead of "both frontends", no HTML output, live pause removed. | Every pattern has a stated expected finding and oracle tier. This decides which checks come first. |
| **1. Recording core** | Data-only run IR with program versions and lineage. Source attribution. Snapshot identity fix (replaces the ordinal mapping). Construction coverage tests on Qiskit 2.x. Coverage record with surfaced hook errors. Run file v1 (write and read), with secret redaction in the writer (section 10). Store subscriber hook, with breakpoints removed. Dependency split and extras (section 13), including the `.pth` install check and `qisdebug doctor`. `QISDEBUG` startup hook with the stderr banner and child-process marker. `qisdebug run` as a subprocess wrapper over the hook, with `--json` and `--save`. Module-level `start()`/`end()` with an exit handler. | A base install records every corpus script and writes a run file whose gate list carries correct `file:line` values. |
| **2. Shadow oracle and first checks** | Shared exact-simulation engine (idle-wire stripping, caps, ideal-backend allowlist). Exact vs sampled: impossible outcomes first, then the G-test, for `backend.run` and SamplerV2, terminal measurements only. Rules R1 to R9 and C1 (section 9), including the result-access patch C1 needs. | The rules fire on the buggy patterns they target, with zero problem findings on the fixed patterns. |
| **3a. Assertions and MCP** | `assert_state`, `assert_distribution` and `assert_equivalent`, which cost one flag check when inactive and are evaluated lazily at the recorded prefix. The 6 MCP tools, the `qisdebug check` command and the skill document (section 12). `pytest --qisdebug` plugin. | An agent can run a corpus script, read the ranked findings and supply an expected state. |
| **3b. GUI and CLI over the run file** | The GUI and CLI in section 11: a single cursor; findings and coverage; source with gutter marks and call path; an SVG circuit by stage with function grouping; state at the cursor; stepping by op, line and function; comparison views opened from findings; Rerun. `qisdebug show` with `--finding` and `--at`, and `qisdebug diff`. Both read only the run file through `core.query`. | Every corpus finding can be opened in the GUI and the CLI and lands on the right line and circuit stage. |
| **First release: 1.0.0b1** (1.0.0 once the run-file schema settles) | Stages 1 to 3b. Pre-release on the beta channel for the Qiskit users the author contacts. | The pattern corpus passes in full. Feedback from outside users is collected. |
| **4. Baseline diff and transpile checks** | Run vs saved run (two-sample test, first divergent gate or prefix by bisection). Transpile equivalence with first-bad-pass bisection over pass snapshots. EstimatorV2 checks, including the observable-layout check. SARIF export. | New corpus patterns for each check pass. |
| **Thesis phase (optional)** | Bugs4Q in a pinned old-Qiskit environment, using the protocol in section 8. | Per-bug results with stated baselines. |
| **Deferred** | Ideal vs noisy (predicted-success warning, or per-line attribution). Dynamic-circuit branch enumeration and density-matrix checks. Metamorphic and seed checks. DAP replay adapter. Live-pause breakpoints (through the subscriber hook). Cirq adapter. | Return to these when users or the corpus show the need. |
