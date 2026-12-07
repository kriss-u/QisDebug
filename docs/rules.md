# Rule catalogue

Every rule below except P3 and P4 has a buggy/fixed pair in
`bench/patterns/` that proves it fires on the bug and stays quiet on the
fix. P3 and P4 catch faults in Qiskit or a backend rather than in user code,
so no corpus pattern makes them fire: their statistics (impossible outcomes,
the G-test) are unit-tested in `tests/test_stats.py`, and the corpus checks
that they skip what they must (n01). The **fact it needs** column is
why the rule runs on a recorded run instead of on your source: a linter
reading the file cannot see loop-resolved indices, which circuit object
actually ran, the parameter objects behind a binding, or the layout a
transpile chose.

Each check ends with one status in the run's coverage (`qisdebug show
--json`, the Coverage tab), which says how much it checked:

| Status | Meaning |
| --- | --- |
| `ok: 2 assertions checked` | It examined everything of its kind in the run, and none had the problem |
| `problem`, `warning` | It found something; the findings say what and where |
| `n/a: no assertions in this run` | The run had nothing of this kind, so there was nothing to check. Not a pass |
| `skipped: reason` | The run had something of this kind, but it could not be checked (too large, noisy backend, dynamic circuit). Not a pass |

The Coverage tab lists each check by name. Open one to see what it looks
for and the source lines it examined (each assertion, each counts lookup,
each line that ran a circuit); clicking a line shows it in the source.

Checks come in four groups, and a check's id starts with its group's letter.
Every view lists findings and coverage under these group names:

| Letter | Group | What it covers |
| --- | --- | --- |
| S | Circuit structure | how you built the circuit, using facts only a run shows |
| P | What ran | the circuit or backend that ran differs from what you built, or its results don't fit it |
| C | Reading results | your own code reading the results wrongly |
| E | Your expectations | assertions in your code that did not hold |

## S: Circuit structure

| Rule | Severity | Fires when | Fact it needs | Pattern |
| --- | --- | --- | --- | --- |
| S1 Unused derived circuit | problem | A circuit returned by `compose`, `copy`, `assign_parameters`, `inverse`, `power` or `remove_final_measurements(inplace=False)`, or by `from_qasm_str`, `from_qasm_file` or `from_instructions` called on a circuit (which leaves that circuit unchanged), is never used afterwards: not run, transpiled, composed, drawn, derived from, appended (`qc.append(sub.inverse(), ...)`), or read by `Statevector`, `DensityMatrix`, `Operator`, `Clifford` or `to_gate`/`to_instruction`. When the script raised, only a result whose parent circuit it went on to extend is reported: a copy it crashed before using is not | Program lineage: which circuit came from which call | p01, p19 |
| S2 Second register from measure_all | warning | `measure_all()` on a circuit that already had classical bits; Qiskit adds a second register and count keys become `"00 00"` | Classical bit count at the call | p03 |
| S3 Gate after final measurement | warning | A gate acts on a qubit after its last measurement, and on no qubit measured later, so it cannot change any result (a `cx` whose measured control flips a qubit measured later is not reported). A `reset` after the last measurement, and simulator instructions that save the state (`save_statevector`), are not gates here | Loop-resolved qubit indices per op | p06 |
| S4 Overwritten classical bit | warning | A classical bit is written by two measurements with nothing reading it in between, so the first result is lost (a circuit run, measured into the same bit again and run again is reported with its own message: it still holds the earlier turn's gates and measurement, and runs them again) | Resolved clbit indices | p07 |
| S5 Measured qubit never touched | warning | A measured qubit no gate touched, while one line put a separate gate on each of the qubits measured with it, as a loop one turn short leaves it: the qubits that line set have no gaps between them and the untouched one is just past either end (a qubit missing from the middle, or several missing, is what a condition inside the loop leaves; a single two-qubit gate is not such a line, and neither is a line of `x` gates alone: `qc.x([0, 1])` before measuring three qubits writes the bit string `011`) | Resolved indices and the line that added each op | p05 |
| S6 Parameters bound by position | warning | Parameter values given as a list where the parameters were created in a different order than the alphabetical order Qiskit binds in: to `assign_parameters([...])`, or in a Sampler or Estimator PUB (`sampler.run([(qc, [1.0, 0.5])])`), which binds the same way. A PUB is reported once per line that runs it, so a sweep in a loop is one finding | Parameter objects and their creation order; for a PUB, whether its values came as a list | p02, p28 |
| S7 Observable not mapped to the layout | problem | An Estimator observable passed unmapped to a transpiled circuit whose qubits the layout moved (`apply_layout` missing) | The transpile's layout and the observable's width | p10 |
| S8 Reset of an entangled qubit | warning | A `reset` on a qubit that is entangled with others (its reduced state is mixed) before the circuit's first measurement; the reset acts like measuring it, so their superposition is lost. Resetting a qubit nothing has touched, or one returned to a product state, is not reported | Exact state just before the reset | p17 |
| S9 Circuit that does nothing | warning | No gate before the circuit's first measurement changes its state, so every shot reads all zeros; usually controlled gates whose controls are still in \|0⟩. A circuit followed by its inverse changes the state on the way and is not reported. Neither is a circuit of single-qubit gates only (a `z` on \|0⟩ shown on purpose), or one input of several: when the program also ran the same gates after `x` gates that prepare another input (a truth table, an oracle tried on each input), the all-zeros row is meant. A run on a unitary simulator, which returns the circuit's matrix, is not reported either | Exact state after each gate, until one changes it | p18 |
| S10 Ancilla not uncomputed | problem | A qubit of an `AncillaRegister` is still entangled with another qubit when a gate that mixes amplitudes (one that is not a permutation with phases: `h`, a rotation, a QFT) acts on that other qubit. The branches the gate should make interfere differ in the ancilla, so they cannot; the ancilla had to be returned to \|0⟩ first. The finding is placed on the ancilla's last gate, where the uncompute belongs, with the gate that needed it as the related place. Only declared ancillas count: Shor's work register or Simon's second register stays entangled on purpose, and only the register type tells them apart from a forgotten uncompute. An ancilla the circuit measures (a syndrome bit) is not examined, gates that also act on an ancilla are part of computing it, and nothing after the first measurement or reset is walked. A leftover ancilla followed only by measurements or by permutation gates changes no counts and is not reported | Exact state before each mixing gate, and the register type of every qubit | p21 |
| S11 Control state read the wrong way | warning | A controlled gate's `ctrl_state` is never met on any run, while the same state read in the other direction is. `ctrl_state` strings are little-endian, like count keys: the rightmost character is the first control, so `MCXGate(2, ctrl_state="10")` on qubits 0 and 1 waits for qubit 0 = 0 and qubit 1 = 1. After `x(0)` it never acts, and `"01"` would. Only gates with two or more controls whose state reads differently reversed count. A gate that acts on some run is not reported (a truth table tried on each input), and neither is a circuit run on a unitary simulator. Gates after the first measurement or reset are not examined | Exact state before each gate with an open control, and its `ctrl_state` | p27 |
| S12 Original qubit number on a transpiled circuit | problem / warning | An instruction added to a transpiled circuit names a qubit by your circuit's number (`isa.measure(0, 0)`), but transpiling moved that qubit elsewhere. A problem when the qubit it lands on holds none of your circuit's qubits: it acts on an idle qubit, which reads 0. A warning when it holds another of your qubits, since code that works in physical numbers on purpose looks the same. Calls that act on every qubit (`measure_all()`, `barrier()`) and qubit numbers at or above your circuit's width are not reported | The transpile's layout (where each qubit ended up) and the instructions added to its output | p30 |

## P: What ran

| Rule | Severity | Fires when | Fact it needs | Pattern |
| --- | --- | --- | --- | --- |
| P1 Gates added after transpile | problem | Gates were added to a circuit after it was transpiled, and the transpiled copy without them is what ran | Lineage plus the version of the source that each run used | p08 |
| P2 Transpiled for a different backend | problem / warning | A circuit transpiled for one backend ran on another: it uses qubit pairs or gates the second one lacks (problem), or the targets merely differ (warning). Backends are compared by coupling map and basis gates, never by name | The transpile target (from `transpile()` or `generate_preset_pass_manager`) and the executing backend's target | p09 |
| P3 Impossible or unlikely counts | problem | An ideal backend returned an outcome the circuit cannot produce (exact probability below 1e-12). For a transpiled circuit the reference is the circuit as it was when transpiled, so a transpiler or layout fault shows here; instructions the program added to the transpiled circuit itself (a `measure_all()` on the result) are part of the reference. Classical bits nothing measures read 0. A noise model passed to `run` makes the run noisy, and P3 skips it | Shadow simulation of the recorded circuit | none (n01 for the skip) |
| P4 Counts that do not fit the circuit | warning | The counts are far less likely than shot noise allows under the exact distribution (G-test, alpha 1e-3, Holm-corrected across executions) | Shadow simulation and the counts | none |
| P5 Transpiled circuit does something else | problem | The circuit a transpile (`transpile()` or any `PassManager.run`) returned does not do what the circuit it was given does. The finding names the first pass after which they differ | The transpile's input and output, and the snapshots kept for passes that changed the circuit | p14, p20 |
| P6 Gates added after the run | warning | Instructions were added to a circuit after its last run, and nothing ran, transpiled or used the circuit again, so the results came from the circuit without them (a barrier alone does not count) | The version of the circuit each run used, and the line of each later instruction | p16 |
| P7 Classical bits nothing measured | problem / warning | A circuit run for counts (a Sampler, or `backend.run`) has classical bits that no instruction writes, so they read 0 in every shot. With no measurement at all every shot reads all zeros (problem): a circuit with classical bits whose `measure` was forgotten, or added to a copy. A whole register no measurement writes while others are measured reads all zeros too (warning). Bits left over in a register that is otherwise measured are not reported (`QuantumCircuit(3, 3)` measuring two qubits), nor the register `measure_all()` or `measure_active()` leaves behind, which is S2's. Estimator runs, circuits that save their state (`save_statevector`) and runs whose statevector your code reads are not sampled and are not examined. Any instruction naming a classical bit, a control-flow block included, counts as writing it | The circuit that ran, its classical registers, and how its results were read | p23 |
| P8 Measurements in an Estimator circuit | problem | An Estimator ran a circuit whose measurements change what it estimates: an observable term with X or Y on a measured qubit, or a gate on a qubit after its measurement. `StatevectorEstimator` refuses circuits with measurements, but Aer's Estimator keeps them, and a measurement collapses its qubit: a measured Bell pair gives ⟨XX⟩ = 0 instead of 1. Z and I on qubits measured last give the same value either way and are not reported. A run that failed is not examined | The circuit that ran and its observables, with qubit 0 the label's last character | p24 |
| P9 Noise on gates that never ran | problem / warning | A noise model passed to the run adds errors to gates the circuit that ran does not contain, so its gates ran without noise. A problem when none of the gates that ran has noise (noise on `cx`, circuit transpiled to `ecr`, `rz`, `sx`, `x`); a warning when every gate of one size ran without noise while the model has errors for that size on gates that never ran (two-qubit noise on `cx`, `ecr` ran). One noiseless gate among noisy ones of its size is not reported: `NoiseModel.from_backend` leaves `rz` ideal on purpose. Readout errors (`measure`) are not gates here, and circuits with control flow are skipped | The noise model's instruction names and the gates of the circuit that ran | p25 |

P5 runs the two circuits from the all-zeros state, the one input a run
has, and then from a few random product states, simulating only the qubits
either one touches. A broken pass can leave the all-zeros result alone and
still be wrong (p20: two CX gates removed across a rotation change only a
phase the measurements cannot see); the random inputs report it before a
change of input lets it reach the counts. Only the qubits the circuit's
gates act on get random inputs: a qubit it never touches starts at `|0⟩`
in every trial, as do ancillas, because the transpiler may build a
multi-controlled gate with such an idle qubit as a helper. Each qubit
starts where the initial layout put it.

- A circuit that ends in measurements is compared by its outcome
  distribution over the classical bits. The transpiler may drop diagonal
  gates before a measurement, or remove a final swap by measuring the
  other qubit; those change the state but no outcome.
- A circuit without measurements is compared state for state, reading each
  qubit where the final layout says it ended, up to a global phase.

To name the pass, P5 splits the pass snapshots at the passes that
relabel qubits (layout and routing) and bisects within each stretch. If
every stretch holds together, the finding lists the relabelling passes
instead. Circuits that measure part way, reset or branch are
`skipped: dynamic`; a check too large for the memory budget is skipped
with the size. Without Aer, large ones are skipped with `install Aer to
check`; with it, 24 qubits and 4,000 gates take about a minute.

P3 and P4 skip noisy and non-ideal backends (`skipped: noisy or non-ideal
backend`, pattern n01): their output always differs from ideal, so any
threshold would be a hidden expectation.

## C: Reading results

| Rule | Severity | Fires when | Fact it needs | Pattern |
| --- | --- | --- | --- | --- |
| C1 Bit order in a counts lookup | warning | Your code reads a counts key whose exact probability is about zero while the same key with its bits reversed (within each register) holds the probability, and never reads that reversed key. Qiskit's count keys are little-endian, read right to left: the rightmost character is classical bit 0. The message spells out the reversed key bit by bit (`'011'` means meas[0]=1, meas[1]=1, meas[2]=0). A warning, because a lookup alone cannot show intent: checking on purpose that an impossible outcome never happens reads the same key | The lookup itself (recorded from a backend's `Counts`, a Sampler register's `get_counts()` or `join_data().get_counts()`) and the exact distribution | p04 |
| C2 Statevector read after a measurement | warning | Your code reads `get_statevector()` from a run whose circuit measures qubits that were in superposition before the state was saved (Aer's `statevector_simulator`, or `save_statevector()` placed after `measure`). The measurements collapse the state, so the vector is the one for whichever outcome came up, not the superposition before them, and it can change from run to run. A measured qubit certain to read 0 or 1 changes nothing and is not reported, and neither is a lesson about collapse: a program that also read the same circuit's state without its measurements | Each `get_statevector()` call and its line, the circuit that ran, and the exact state before its first measurement | p22 |
| C3 Counts key no outcome can have | problem | Your code reads a counts key whose width or spaces no key of the result has, so the lookup is 0 (or raises `KeyError`) whatever the circuit does. A key of the right form that needs a 1 on a classical bit nothing measures into can never match either: `QuantumCircuit(3, 3)` measuring two qubits, then `counts['111']`. `Counts` from `backend.run` holds every register, the last one first, with a space between them: with registers `a` and `b` of one bit each, `counts['11']` never matches `'1 1'`, and after `measure_all()` over a two-bit register every key is `'bb bb'`. `join_data()` keys have no spaces, and one register's counts (`data.meas.get_counts()`) hold that register alone. The finding names the registers a key holds and, when the key has the right number of bits, gives it in the right form | Each counts lookup and its line, the registers of the circuit that ran, and the classical bits its instructions write | p26, p29 |

## E: Your expectations

| Rule | Severity | Fires when | Pattern |
| --- | --- | --- | --- |
| E1 Your assertions | problem | An `assert_state`, `assert_distribution` or `assert_equivalent` in your code does not hold for the circuit as it was at that line | p11, p12, p13 with assertions |
| E2 Differs from the baseline run | problem | A circuit gives different outcomes from the same circuit in the baseline run. The finding is placed where the two circuits' states part | p15 |

How E1 decides. Each `assert_*` call records the circuit as it was at that
line. Analysis simulates that circuit exactly (outside your program) and
compares:

- `assert_state(qc, expected, atol=1e-6)`: passes when the fidelity
  between the expected state and the circuit's state is at least `1 - atol`.
  Global phase is ignored.
- `assert_distribution(qc, expected, atol=1e-3)`: passes when the total
  variation distance between the expected and exact outcome probabilities
  is at most `atol`.
- `assert_equivalent(qc, reference)`: passes when the two unitaries agree up
  to global phase.

With no `assert_*` call in the run, E1 reports `n/a: no assertions in this
run`: it has not checked anything.

How E2 decides. The baseline is a run you trust, saved with
`qisdebug run --save-baseline` (or any run, given with `--baseline-run`).
Each circuit that ran and produced counts is matched with the baseline's:

- by its name when you gave it one (`QuantumCircuit(..., name="grover")`);
- otherwise by the line that created it and how many circuits that line
  had created before it. Qiskit's generated names (`circuit-12`) change
  between runs, so they are not used.

A matched pair is compared by exact outcome distributions when both can be
simulated: they differ when the total variation distance is above 1e-6.
Otherwise a two-sample G-test compares the counts (alpha 1e-3).

The finding points where the two circuits' states part. Their gates are
aligned, and both circuits are simulated to the end of each aligned
stretch. An edit after which the states still agree, such as a refactor,
is passed over; the finding goes to the edit after which they stop
agreeing. A changed angle counts as an edit even though the gate lists
line up. When the states cannot be simulated (too large, unbound
parameters, or the change comes after a measurement), the finding goes to
the first gate that differs instead. Its evidence says which: `placed_by`
is `state` or `gates`.

A circuit whose gates changed but whose outcomes did not, such as a
refactor, is not a finding. Without a baseline, E2 reports `n/a: no
circuits with a baseline in this run`. A missing baseline file is
`skipped`, with the command that saves one.

Expectations given to `qisdebug run --expect`, `qisdebug check` or the MCP
`check_expectation` tool
produce a report, not findings: each point passes or fails, and
`first_failing` names the earliest failing point in circuit order.
`qisdebug check` exits 3 when any point fails, so it can gate CI as
`--fail-on-findings` does for findings.

When the script raises, the checks still read every circuit it built and
sent to run (S2–S5 do not need the results), and the run records the
exception and the user's line it came from. The CLI's verdict, the MCP
`run` reply (`script_failed`, `script_raised`, a `script` entry in
`skipped_checks`) and both views' banners say so: the findings cover only
what ran before it.

## What no rule catches

Patterns p11 (`crz` where `cp` belongs), p12 (`cx(1, 0)` where `cx(0, 1)`
was meant) and p13 (an inverse QFT without its final swaps) are valid
circuits that do exactly what the code says. qisdebug reports nothing for
them until it is told the intended state, by an assertion or by
expectations; then it names the first line that departs from it.

A helper qubit left entangled is in the same position unless it is
declared: S10 reports it only for qubits in an `AncillaRegister`. Put
scratch qubits in one (`AncillaRegister(1, "anc")` instead of
`QuantumRegister`) and a forgotten uncompute becomes a finding.

## False positives

- **S3, S4**: an intentional mid-circuit measurement followed by reset and
  reuse is a dynamic circuit, and the rules stay quiet on it (pattern n02).
  Measuring a qubit twice on purpose without a read in between still fires
  S4.
- **S5**: a qubit measured on purpose to read 0 (an ancilla check, for
  example) fires when its neighbours were all set up by one line.
- **S6**: binding by a dictionary (`assign_parameters({theta: 1.0})`, or
  `{theta: 1.0}` in a PUB) or a `BindingsArray` never fires; only positional
  sequences do. Values an optimizer produces in `circuit.parameters` order
  are positional too, so a variational loop over named parameters created
  out of name order fires once at its run line, even though the optimizer
  never meant the creation order.
- **P2 warning**: two devices with different targets that both support
  everything the circuit uses produce a warning, not a problem. A circuit
  transpiled for a device and run on a simulator without a coupling map
  (Qiskit's `BasicSimulator`, Aer's `AerSimulator`) gets no warning: any
  qubits can interact there. `AerSimulator.from_backend(device)` has the
  device's coupling map, so it is checked like the device.
- **P4**: with very many executions, a few low p-values are expected; the
  Holm correction keeps the false alarm rate near alpha across the run.

## Checks bounded to SDK versions

Every check runs on every Qiskit version qisdebug supports, unless it is
known not to work on some of them. Then it is bounded: it runs only on the
versions where it works, and elsewhere its coverage says why, naming the
version the run recorded:

```text
S10  skipped: qiskit 2.3.1 is outside >=2.4: QPY before Qiskit 2.4 cannot
     load a circuit that holds an AncillaRegister
```

A bounded check is never reported as passing. The bounds come from running
the pattern corpus on each Qiskit version, and the versions compared are
the ones the run recorded, not the ones installed where it is analysed.

| Check | Works on | Why |
| --- | --- | --- |
| S10 | Qiskit 2.4 and later | QPY before Qiskit 2.4 cannot load a circuit that holds an `AncillaRegister` |

`Config(ignore_bounds=True)`, or `QISDEBUG_IGNORE_BOUNDS=1`, runs every
check regardless; its findings outside the bounds are not to be trusted.

## Silencing a finding

A `# qisdebug: ignore[S3]` comment on the line a finding names silences that
check there; see {doc}`guide`. The check's coverage status counts what was
silenced, `ok: 1 measured circuit checked (1 ignored)` or `warning (1
ignored)`, so a quiet check never reads as a plain pass.

## Ids before 1.0.0b1

Development builds named these checks R1–R7 (now S1–S7), R8 and R9 (P1,
P2), A1 and A2 (P3, P4), C1, and D1 (E1). Run files recorded with those
names are upgraded when read.

## Adding a rule

A new rule starts with a pattern: add `bench/patterns/pNN_name/` with
`buggy.py`, `fixed.py` and `expected.json` naming the rule and the line,
then write the check until `tests/test_corpus.py` passes for it. See
{doc}`contributing`.
