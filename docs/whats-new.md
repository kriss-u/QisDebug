# What's new

## 1.8.1

- **Values bound after transpiling no longer hide a run's source.** A sweep
  often transpiles once and then runs `isa.assign_parameters(...)` for each
  value. qisdebug lost track of the circuit you built there, so P1, P2 and
  S7 did not check those runs, and P3 and P4 compared the circuit that ran
  with itself. They now trace it back and give your circuit the same values
  (patterns p45, p46 and p47). Binding a parameter to another parameter
  still ends the trace.
- **P3 and P4 also check a circuit whose transpile dropped a parameter**,
  such as an `rz` just before a measurement.
- **Gates added to a transpiled circuit before it is copied or bound count.**
  After `isa.measure_all()`, a run of `isa.copy()` was compared with the
  circuit before the measurements.
- **S9 is quiet about the zero of a sweep.** At angle 0 the gates do nothing;
  that is no fault when the same circuit does something at another angle.
- Run files are schema 10. Older files still open, but lack the bound values.

## 1.8

- **S2–S5 also read a circuit that was only transpiled.** They read only
  circuits sent to run, so a script that transpiles a circuit and draws it,
  with an `x` after the measurements, got no S3 warning (pattern p38).
  Transpiling now counts: it says which circuit is meant to run. A circuit
  only built, or only composed into another, is still left out. S3's
  message now ends "when this circuit runs", and when nothing was run or
  transpiled, S2–S5 say `n/a: no measured circuits were run or transpiled`
  instead of the untrue "no measured circuits in this run".

- **P10 checks an Estimator's values.** qisdebug recorded them but compared
  them with nothing. Each value an ideal Estimator returns is now checked
  against the exact one, within its precision. It finds a fault in Aer: the
  angle of a `crx`, `cry`, `crz` or `cp` given with the run is ignored, so
  a sweep or a gradient through one is flat (qiskit-aer #2323, pattern p39).
- **P5 checks circuits with free parameters.** A circuit transpiled before
  its values are bound was `skipped: unbound parameters`; both circuits are
  now compared with the same fixed values (pattern p45).
- **S16 finds a condition on a bit not measured yet.** An `if_test` placed
  before its `measure` reads 0 in every shot (pattern p40). It works on
  dynamic circuits, which the exact checks skip.
- **S6 also checks values given to a `SparsePauliOp` as a list.** Qiskit
  pairs them with the operator's parameters in an order that changes from
  run to run (Qiskit #17823, pattern p41).
- **S17 finds a circuit changed by saving it.** QPY loads an inverted
  `StatePreparation` back as the forward one (Qiskit #17000, pattern p43),
  and OpenQASM 3 exchanges the parameters of a gate of your own (Qiskit
  #17572, pattern p44).
- **C5 finds indices `marginal_counts` reorders.** `marginal_counts(counts,
  [2, 0])` returns the counts of `[0, 2]` (pattern p42).
- **P4 and P5 no longer report a correct circuit with an inverted
  `StatePreparation`.** qisdebug stores circuits as QPY, so it lost the
  inverse too and compared the run with the wrong circuit.
- **Noise in an Aer primitive's `run_options` is seen.** Such a run was
  taken for an ideal one. Run files are schema 9; older files read
  unchanged.

## 1.7.1

- **The window fits a phone.** Under 900 pixels wide, the window shows one
  pane at a time, with **Findings**, **Source** and **Circuit** buttons to
  switch between them, and on a touch screen its buttons are big enough
  for a finger. This is for the window running in a browser build of
  Python (Pyodide), where it can be opened on a phone or a tablet. The
  desktop window is unchanged.

## 1.7

- **P7 finds classical bits nothing measured.** A circuit run for counts
  that has classical bits and no measurement reads all zeros in every shot,
  on every Sampler and on `backend.run`, without an error or a warning: a
  Bell pair sampled with its `measure` forgotten prints `{'00': 100}`
  (pattern p23). That is a problem at the line that ran it. A whole
  register no measurement writes while others are measured is a warning.
- **P8 finds measurements in an Estimator circuit.** Aer's Estimator keeps
  them, so a Bell pair measured for the Sampler and reused for the
  Estimator gives ⟨XX⟩ = 0 instead of 1 (pattern p24).
  `StatevectorEstimator` refuses such circuits; P8 covers the ones that run.
- **P9 finds noise on gates that never ran.** Noise added to `cx` does
  nothing once the circuit is transpiled to `ecr`: the run is exactly
  ideal, without a warning (pattern p25).
- **C3 finds a counts key no outcome can have.** With two registers,
  `backend.run` keys hold a space between them, so `counts.get('11', 0)`
  reads 0 whatever the circuit does when the keys are `'1 1'`; after
  `measure_all()` over a register a two-bit key never matches `'01 01'`
  (pattern p26). C1 skipped such keys, because their shape does not match.
  A key that needs a 1 on a bit nothing measures into is reported too:
  `counts['111']` when only two of three qubits are measured (pattern p29).
- **S11 finds a `ctrl_state` read the wrong way.** `ctrl_state` strings
  are little-endian: `MCXGate(2, ctrl_state="10")` waits for qubit 1, not
  qubit 0. When the state is never met on any run and its reverse is, the
  gate does nothing and S11 says so (pattern p27).
- **S6 also checks Sampler and Estimator PUBs.** Parameter values given
  as a list in a PUB bind in sorted name order, as `assign_parameters` does:
  `[(qc, [pi, 0.0])]` meant for `theta`, `phi` puts pi on `phi`, without a
  warning (pattern p28). A dict or a `BindingsArray` names each parameter
  and is never reported.
- **S12 finds original qubit numbers used on a transpiled circuit.**
  `isa.measure([0, 1], [0, 1])` after transpiling placed the qubits on 3 and
  4 measures two idle qubits and reads `00` every shot (pattern p30). It is
  a problem when the qubit holds none of yours, and a warning when it holds
  another of yours.
- **S13 finds a Pauli phase that was lost.** `Pauli((z, x, phases))`
  given an array of phases reads only the first one (Qiskit #17212, pattern
  p31), a phase with a fraction prints differently from the matrix it
  gives, and `pauli[0:2]` drops the phase, so `Pauli('-IZZ')[0:2]` is `ZZ`
  (pattern p32, a warning). Each was silent; S13 needs the new `operators`
  hook layer on `Pauli`. Real reports like these are now collected in
  {doc}`real-world`, and every rule has its own page.
- **S14 finds a gate of your own named like a standard gate.** A
  subcircuit named `"cz"` and made a gate with `to_gate()` runs as a plain
  CZ on simulators and devices, whatever it holds, while `Statevector`
  follows its definition; Qiskit does not warn (Qiskit #16938, pattern
  p33). Names a backend knows count too: Aer runs a gate named `mcx` as its
  own multi-controlled X (p34). A gate whose parameters get values only in
  a Sampler PUB is compared at a chosen value (p35). The finding is placed
  where the gate was added.
- **C4 finds `==` calling equivalent objects different.**
  `Statevector(qc) == target` is False when the two differ only by a
  global phase, and `SparsePauliOp ==` depends on the order of terms; code
  that branches on it goes the wrong way silently (pattern p36). The
  finding gives the phase and points to `equiv`.
- **S15 finds a standard gate renamed after it was built.** A copy, a
  transpile or QPY gives it back its standard name, so noise attached to
  the new name never applies (Qiskit #14387, pattern p37).
- **P5 no longer reports a correct transpile of such a gate.** qisdebug's
  own simulator handed Aer any gate whose name Aer knows, so it ran a gate
  of yours named `cz` as a CZ too. It now runs your gates by their
  definitions.
- **P2 no longer reports gates an Aer simulator runs.** A noise model
  narrows `AerSimulator`'s target to the noise model's gates, yet it runs
  every gate its method supports; P2 called an `x` gate unsupported there.
- **Checks are bounded to the Qiskit versions they work on.** A check
  known not to work on the Qiskit version a run used is skipped, and its
  coverage names the version and why, so it is never reported as passing.
  S10 now works on Qiskit 2.4 and 2.5, where it found nothing before, and
  is bounded to 2.4 and later. Run files are schema 8 (`paulis`,
  `Register.ancilla`, how a PUB's values were given, `comparisons` and
  `renames`); older files read unchanged.
  `packaging` is a new dependency.

## 1.6

- **Compare circuits and runs.** Pick two circuits from one recording or
  compare two runs in the GUI, TUI, CLI, or MCP. Run comparisons match
  circuits by name and show parameter changes and differences in recorded
  outcomes. The comparison views show the state on each side as you step
  through the circuits.
- **See what the backend measured.** The state pane shows recorded shots,
  counts and percentages alongside the ideal states of any remaining
  unmeasured qubits.
- **Navigate the recording in either view.** Source tabs let you switch
  files, and clicking a gate in the terminal selects its instruction.
  Both views offer System, Light, and Dark color modes. Their run lists
  let you rerun edited scripts or move recordings to the trash. Repeating
  an unchanged run can reuse its existing recording.
- **Run QisDebug in Pyodide.** Browser hosts such as QisPlay can run the CLI
  and show the debugger through an embedded window using the `wasm` extra.

See {doc}`guide` for the comparison and viewer workflows.

## 1.5

- **Silence a finding with a comment.** `# qisdebug: ignore[S3]` on the
  line a finding names silences that check there, `ignore[S3, C1]` each
  check it lists, and a bare `# qisdebug: ignore` every check. A silenced
  finding leaves the counts and the exit code, but the verdict, the
  check's coverage status (`(1 ignored)`) and every view still count it,
  and `show --finding` still opens it. Run files are schema 5 (`ignores`,
  `ignored`); schema 4 files read unchanged.
- **S10 finds an ancilla that was not uncomputed.** A qubit of an
  `AncillaRegister` still entangled with another qubit when an `h`, a
  rotation or a QFT acts on that qubit is a problem: the interference the
  gate is for cannot happen (a Grover oracle that computes into an ancilla
  and never undoes it, pattern p21). The finding sits on the ancilla's
  last gate, where the uncompute belongs, and names the gate that needed
  it. Only declared ancillas are examined,
  since Shor's and Simon's registers stay entangled on purpose.
- **C2 finds a statevector read after a measurement.** Reading
  `get_statevector()` from a circuit that measured qubits in superposition
  first gives one random outcome's collapsed state, not the state that was
  built: a Bell state measured and then plotted shows `|00⟩` or `|11⟩`.
  It is a warning at the line that reads the state (pattern p22). Run files
  are schema 6 (`state_reads`); older files read unchanged.
- **`remove_final_measurements(inplace=False)` is recorded as a derived
  circuit** holding the gates it kept. Before, its copy looked like the
  gates, the measurements and the gates again, which could set off S3.

## 1.4

From an agent's report after checking the whole playground over MCP:

- **Run ids are no longer redacted.** The IBM Cloud key pattern matched any
  44 characters of letters, digits, `-` and `_`, including the tail of a run
  id with a long script name and long snake_case names in source excerpts.
  It now needs a whole 44-character token with a random key's mix of
  upper case, lower case and digits. Any run id may also be `latest`.
- **Expectations anchor to functions.** `"at": "qft.py:inverse_qft"` is the
  state after that function's last gate (`#k` for its k-th call), in
  `check_expectation`, `--expect` files, `inspect` and `show --at`. Unlike
  a line number it survives the fix.
- **The MCP server catches up with the CLI.** `run` takes `expect` (an
  expectations file) and `save_baseline`; `check_expectation` takes
  `expect_file`. `run` with a glob (`run("*.py")`) checks a folder in one
  call, one row per script. `run` and `list_runs` say which
  `qisdebug_version` and `python` answered, and `stderr_tail` no longer
  repeats the script's stdout and qisdebug's status lines.
- **A noisy skip says what to do.** P3, P4 and C1 on a noisy backend are
  skipped with "to run it, also run the circuit on an ideal simulator
  (StatevectorSampler or AerSimulator)"; qisdebug still never runs it for
  you.

## 1.3.1

- **Qiskit is capped below 3** (`qiskit>=2.0,<3`). qisdebug patches Qiskit
  internals that a major release may move, so a Qiskit 3 install now keeps
  the last qisdebug that supports it instead of breaking at run time. The
  Qiskit Ecosystem recommends this cap.

## 1.3

- **IBM Runtime primitives are recorded.** `SamplerV2` and `EstimatorV2`
  from `qiskit_ibm_runtime` were not recorded before, so a script that ran
  on them got only the structure checks, and a verdict of "no problems" from
  far fewer checks than it seemed. Their runs are now recorded like
  Qiskit's and Aer's primitives, in local testing mode (a fake device or
  `AerSimulator`) and on an IBM device, so P1, P2, S7 and the other checks
  that need what ran see them. qisdebug only watches the call: it never
  submits a job, and it never asks IBM for backend data, so a device's
  target is recorded only if your code already loaded it. A dry run
  (`dry_run=True`) is not recorded, since its results are mock data. The
  primitives are patched when your script imports `qiskit_ibm_runtime`, so
  scripts that don't use it don't pay the half second its import takes.
- **P1 says where the stale copy came from.** It still points at the run,
  and now names the line that transpiled too early and the line of each
  gate added afterwards: "this run executed a copy transpiled at line 17,
  before 1 more gate(s) were added to its source (`cx` at line 18)". A gate
  added in another file shows as `file:line`.
- **`measure_all(inplace=False)` is seen.** The copy it returns was
  recorded without its measurements, so S2 to S5 said "no measured
  circuits" when one ran. Running a measured copy of a transpiled circuit
  (`isa.measure_all(inplace=False)`) also hid P1, P2 and S7, which now look
  through copies to the transpile behind them.
- **P2 sees pass managers.** A circuit transpiled with
  `generate_preset_pass_manager(backend=...).run(...)`, the way Qiskit and
  IBM Runtime document it, had no recorded target, so P2 never checked it.
  The pass manager now carries the target it was built for. (Bound before
  `qisdebug.start()` in a notebook, it still has none.)
- **C1 reads Sampler results.** Lookups into `data.<register>.get_counts()`
  and `join_data().get_counts()` were not recorded, so a bit-order misread
  through a Sampler went unseen. They are now, against that register or
  every register. To see them, those counts come back as a `dict` subclass
  that records lookups; it compares, prints and serialises as the dict, and
  pickles to a plain `dict`. A key that is missing (`KeyError`) still counts
  as read, for `Counts` too.
- **C1 is a warning that asks, and spells out the key you meant.** It was
  a problem, but a lookup alone cannot tell a misread from a deliberate
  check that an impossible outcome never happened, so it now asks: "can
  never occur … did you mean `'011'`? Qiskit count keys are little-endian,
  read right to left: `'011'` means meas[0]=1, meas[1]=1, meas[2]=0",
  naming your own registers. Code that also reads the reversed key, such as
  a loop printing every outcome, gets no warning. As a warning, C1 no longer
  makes `--fail-on-findings` exit 3 on its own.
- **A qubit measured into two classical bits** no longer makes P3, P4 and
  C1 fail with "check failed"; each bit gets the qubit's value.
- **Run files are schema 4**, adding which register a Sampler read came
  from. 1.3 reads 1.2 files; 1.2 cannot read 1.3 files and says so.
- **P2 names the backend plainly.** A run through a primitive showed as
  "than FakeLimaV2)"; it now reads "than Sampler(FakeLimaV2)".

## 1.2.1

- **P5 catches a broken pass before it reaches your counts again.** 1.1.1
  made P5 compare a transpile only from the all-zeros state, to stop it
  calling multi-controlled gates with a clean helper qubit broken. That
  also hid real pass bugs whose damage the counts happen not to show
  (a new pattern, p20). P5 again compares on random inputs, now holding
  the qubits a circuit never touches at `|0⟩`, so the helper-qubit
  transpiles stay quiet.
- **S9 says what it examines.** A run with no multi-qubit gate showed S9
  as "n/a: no circuits that ran"; it now says "no circuits with a
  multi-qubit gate that ran".
- 1.2 was tagged but not published to PyPI; 1.2.1 carries its changes.

## 1.2

- **Copy from both views.** Selecting text copies it, in the window and
  the terminal view, without moving the cursor. A copy icon in each pane's
  corner (the window) and **⧉ copy** links (the terminal view) copy a
  finding and the state as text, and the circuit as a picture of
  Qiskit's drawing, on white, to paste into a document or a chat. The window allowed no text selection
  before (pywebview turns it off by default). In the terminal view a
  local session uses the system clipboard, so it works in macOS Terminal
  too.
- **Kets use ⟩.** Messages and text reports write `|0⟩`, not `|0>`.
  Characters a console cannot print show as `?` instead of stopping the
  command.
- **Checks run where threads cannot start.** Where no thread can start
  (Pyodide, for one), the simulations behind the checks run on the
  calling thread instead of failing five checks, and a Python built
  without user site-packages no longer stops recording.
- **Resizing panes in the terminal view.** A drag on a bar between panes
  no longer selects the code beside it, and terminals that support it show
  a resize pointer. Selected text stays readable.

## 1.1.1

- **Fewer wrong findings on ordinary code.** Running the checks on 2,730
  programs from the LintQ dataset found false findings, now fixed: P3 on
  statevector-simulator runs of circuits with no classical bits, P6 and P3
  on circuits first seen already holding gates (a transpiled copy, a
  random circuit), S3 on `reset` and `save_statevector`, S5 on bit strings
  written with `x` and on loops with a condition inside, S9 on truth
  tables, single-qubit demos and unitary-simulator runs, P5 on
  multi-controlled gates with a clean helper qubit, and S1 on a circuit
  passed to `append`.
- **S4 names a reused circuit.** A circuit run, measured into the same bit
  again and run again gets its own message: it still holds the earlier
  measurement and every gate before it, and runs them again.
- **Noise passed to `run` counts.** `backend.run(qc, noise_model=...)` makes
  the run noisy, so P3 and P4 skip it; Aer's legacy `QasmSimulator`,
  `StatevectorSimulator` and `UnitarySimulator` count as ideal.
- **The LintQ evaluation.** {doc}`evaluation` adds the results: 33
  findings on 653 checked programs, 24 of them true and 11 pointing at a
  real bug, and a comparison with LintQ's labelled warnings.

## 1.1

- **Three new checks.** P6 reports gates added to a circuit after it last
  ran (the results came from the circuit without them). S8 reports a
  `reset` on a qubit entangled with others, which destroys their
  superposition. S9 reports a circuit whose gates never change its state,
  so every shot reads all zeros. See {doc}`rules`.
- **S1 covers loading on a circuit.** `qc.from_qasm_str(...)`,
  `from_qasm_file` and `from_instructions` build and return a new circuit;
  calling one on `qc` and dropping the result is now an S1 problem.
  Circuits loaded from QASM are recorded instruction by instruction, so the
  structure checks read them too.
- **Fewer wrong findings.** A circuit passed to `compose(..., inplace=True)`
  counts as used (S1). S3 skips a gate that also acts on a qubit measured
  later. S5 needs a line that put a separate gate on each other qubit.
  Resets on qubits nothing has touched no longer make a circuit dynamic, so
  P3 and P5 check it.
- **An evaluation on real bugs.** {doc}`evaluation` runs the checks on the
  Bugs4Q benchmark: 5 of its 5 silent bugs are caught, with no wrong finding
  on a fixed script.
- **Run files are schema 3.** 1.1 reads run files from 1.0; 1.0 cannot read
  files written by 1.1 and says to upgrade.

## 1.0

**1.0 is a breaking release.** It is a rewrite, not an update of 0.2: code
written against 0.2's Python API, CLI options or MCP tools stops working.
If you need 0.2 unchanged, pin it:

```bash
pip install "qisdebug<1"
```

### Why it changed

0.2 recorded everything that happened to a circuit and let you replay it.
Used on real code, replay did not find bugs: the record was complete, but
nothing in it said which event was wrong. 1.0 keeps the recording and
reports **findings** instead: short statements of what looks wrong, with
the numbers behind them and the line of your own code that caused it.

### What breaks

| Area | 0.2 | 1.0 | What to do |
| --- | --- | --- | --- |
| Qiskit | `qiskit>=1.0` | `qiskit>=2.0` | Upgrade Qiskit, or stay on 0.2 |
| Starting a recording | `QisDebug()` object, `debug.start()` / `debug.end()` | No code at all (`qisdebug run script.py`, or `QISDEBUG=1 python script.py`), or the flat `qisdebug.start()` / `qisdebug.end()` | Delete the `QisDebug` lines, or swap them for the flat calls |
| Reading a recording | `Timeline`, event classes, `debug.get()`, `debug.timelines()` | One run file per session; `qisdebug.load_run(path)` returns a `Run` | See {doc}`migration` for each call |
| Saved recordings | `debug.export(...)` files | `.qisdebug/runs/*.qdrun` run files | 0.2 exports cannot be opened by 1.0; record again |
| Breakpoints | `add_breakpoint`, `wait_for_breakpoint`, `resume`, the condition classes | Removed (no live pause) | Step through the recording after the run, or write an `assert_state` |
| CLI | `qisdebug run script.py --frontend gui --circuit NAME`, `qisdebug version` | `qisdebug run --gui script.py` (or `--tui`), `qisdebug -V`, plus `show`, `check`, `runs`, `diff`, `analyze`, `dump`, `doctor` | Replace `--frontend` with `--gui` or `--tui`; `--circuit` is gone (every circuit is recorded) |
| Extras | `viz`, `gui`, `mcp>=1` | `gui` (window), `tui` (terminal view), `pretty`, `aer`, `mcp>=2,<3`, `all` | Install `qisdebug[gui]` where you installed `qisdebug[viz]` |
| MCP server | 26 tools over timelines and events | 6 findings-first tools (see {doc}`agents`) | Update agent prompts and configs to the new tools |
| Errors | `TimelineNotFoundError` and others | `RunNotFoundError`, `RunSchemaError`, `AssertionFailedError`, `ExtraMissingError`; all still subclass `QisDebugError` | Catch `QisDebugError` to cover both versions |

The full mapping from each 0.2 name to its 1.0 replacement is in
{doc}`migration`.

### What's new

- **Findings.** After a run, `qisdebug run` prints what looks wrong, with
  the line that caused it. The checks come in four groups: circuit
  structure (S), what ran (P), reading results (C), and your expectations
  (E). See {doc}`rules`.
- **Coverage.** Every check ends as `ok`, `problem`, or `skipped` with a
  reason, and lists the lines it examined. When nothing could be checked,
  the report says so instead of saying "no problems".
- **Run-time facts.** The checks use what static tools cannot see:
  resolved qubit indices, which copy of a circuit actually ran, the
  circuit a transpile produced, and the keys your code read from the
  counts.
- **Exact references from a shadow simulation.** Exact probabilities, the
  state at any instruction, and equivalence are computed outside your
  program, which never gets an extra job.
- **Assertions.** `assert_state`, `assert_distribution` and
  `assert_equivalent` record what you expect at a line; leftover assertions
  never turn recording on.
- **The window and the terminal view.** `qisdebug run --gui script.py`
  (or `--tui` without a display) records the script and opens one view:
  findings, the source with the lines that built gates, and the circuit
  with the state at a cursor you step through. This includes the circuit
  the transpiler produced.
- **A baseline.** `qisdebug run --save-baseline` keeps a run you trust;
  later runs with `--baseline` report any circuit whose outcomes changed
  (E2), at the line where its state parts from the baseline's (a refactor
  earlier in the circuit is passed over). `qisdebug diff` and the Runs tab
  show everything that changed between two runs.
- **Side-by-side comparison.** An E2 or P5 finding opens its two circuits
  next to each other in the window (**Compare side by side**) and the
  terminal view (`c`): the baseline's circuit and this run's, or the
  circuit as built and the transpiled one, each with its outcomes and the
  state at its cursor.
- **Transpiler checks.** P5 reports a transpiled circuit that does not do
  what the circuit you gave it does, and names the first pass after which
  it differs.
- **Tests.** `pytest --qisdebug` records each test; a failing test's
  report lists its problem findings, and the summary lists every test that
  had any.
- **Secrets stay out.** Run files never hold environment variables, service
  or job objects, or token-like strings; there is no switch to turn this off.

### Check ids from pre-releases

Development builds before `1.0.0b1` used other check ids (R1–R9, A1, A2,
D1). Run files recorded with them are upgraded when read; see {doc}`rules`.
