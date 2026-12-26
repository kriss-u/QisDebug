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

| Rule | What it reports | Severity | Pattern |
| --- | --- | --- | --- |
| [S1 Unused derived circuit](rules/S1.md) | A circuit returned by `compose`, `copy`, `assign_parameters`, `inverse`, `power`, or `from_qasm_str` called on a circuit, is never used. | problem | p01, p19 |
| [S2 Second register from measure_all](rules/S2.md) | `measure_all()` on a circuit that already has classical bits adds a second register. | warning | p03 |
| [S3 Gate after final measurement](rules/S3.md) | A gate on a qubit after its last measurement cannot change any result. | warning | p06, p38 |
| [S4 Overwritten classical bit](rules/S4.md) | A classical bit is measured into twice before anything reads the first result. | warning | p07 |
| [S5 Measured qubit never touched](rules/S5.md) | A measured qubit got no gate while the qubits measured with it all did. | warning | p05 |
| [S6 Parameters bound by position](rules/S6.md) | A list of values given to `assign_parameters` or in a Sampler or Estimator PUB binds in name order, not the order the parameters were created; given to a SparsePauliOp, in no fixed order. | problem / warning | p02, p28, p41 |
| [S7 Observable not mapped to the layout](rules/S7.md) | An Estimator observable was not mapped with `apply_layout` after transpiling moved qubits. | problem | p10, p47 |
| [S8 Reset of an entangled qubit](rules/S8.md) | A `reset` on a qubit entangled with others acts like measuring it, so their superposition is lost. | warning | p17 |
| [S9 Circuit that does nothing](rules/S9.md) | No gate before the first measurement changes the state, so every shot reads all zeros. | warning | p18 |
| [S10 Ancilla not uncomputed](rules/S10.md) | An AncillaRegister qubit is still entangled with qubits a later gate makes interfere, so it had to be returned to |0⟩ first. | problem | p21 |
| [S11 Control state read the wrong way](rules/S11.md) | A gate's `ctrl_state` is never met on any run, while the same state read in the other direction is: `ctrl_state` strings are little-endian, the rightmost character is the first control. | warning | p27 |
| [S12 Original qubit number on a transpiled circuit](rules/S12.md) | An instruction added to a transpiled circuit names a qubit by your circuit's number, but transpiling moved that qubit to another one. | problem / warning | p30 |
| [S13 Pauli phase lost](rules/S13.md) | A Pauli operator's phase was given as an array or a fraction, or dropped when its qubits were selected. | problem / warning | p31, p32 |
| [S14 Gate named like a standard gate](rules/S14.md) | A gate of your own has the name of a standard gate or a backend instruction but does something else, so simulators, backends and the transpiler run theirs instead. | problem / warning | p33, p34, p35 |
| [S15 Standard gate renamed](rules/S15.md) | A standard gate was renamed after it was built; a copy, a transpile or QPY gives it back its standard name. | warning | p37 |
| [S16 Condition on a bit not written yet](rules/S16.md) | An `if_test`, `switch` or `while_loop` reads classical bits before anything measures into them, so it takes the same branch in every shot. | problem / warning | p40 |
| [S17 Circuit changed by saving it](rules/S17.md) | QPY or OpenQASM 3 stored a gate of the circuit as a different one, without an error. | problem | p43, p44 |

## P: What ran

| Rule | What it reports | Severity | Pattern |
| --- | --- | --- | --- |
| [P1 Gates added after transpile](rules/P1.md) | The transpiled copy that ran lacks gates added to its source circuit afterwards. | problem | p08, p46 |
| [P2 Transpiled for a different backend](rules/P2.md) | A circuit transpiled for one backend ran on a backend with a different target. | problem / warning | p09 |
| [P3 Impossible or unlikely counts](rules/P3.md) | An ideal backend returned an outcome the built circuit cannot produce (P3), or counts far less likely than shot noise allows (P4). | problem | p45 (n01 for the skip) |
| [P4 Counts that do not fit the circuit](rules/P4.md) | The counts are far less likely than shot noise allows under the exact probabilities. | warning | none |
| [P5 Transpiled circuit does something else](rules/P5.md) | The circuit a transpile returned does not do what the circuit it was given does (compared from the all-zeros start, up to global phase and layout). | problem | p14, p20, p45 |
| [P6 Gates added after the run](rules/P6.md) | Gates added to a circuit after it last ran never ran; its results come from the circuit without them. | warning | p16 |
| [P7 Classical bits nothing measured](rules/P7.md) | A circuit sampled for counts has classical bits no measurement writes, so they read 0 in every shot. | problem / warning | p23 |
| [P8 Measurements in an Estimator circuit](rules/P8.md) | An Estimator ran a circuit whose measurements collapse qubits its observables or later gates depend on, so the values are not those of the circuit without them. | problem | p24 |
| [P9 Noise on gates that never ran](rules/P9.md) | A noise model adds errors to gates the circuit that ran does not contain, so its gates ran without noise. | problem / warning | p25 |
| [P10 Estimator value that does not fit the circuit](rules/P10.md) | An ideal Estimator returned a value that is not the observable's on the circuit it was given, by more than its precision allows. | problem | p39 |

## C: Reading results

| Rule | What it reports | Severity | Pattern |
| --- | --- | --- | --- |
| [C1 Bit order in a counts lookup](rules/C1.md) | Your code read a counts key whose bits look reversed. Qiskit's count keys are little-endian, read right to left: the rightmost character is classical bit 0. | warning | p04 |
| [C2 Statevector read after a measurement](rules/C2.md) | Your code read get_statevector() from a circuit that measures, so the state is one random outcome's collapse, not the superposition before the measurements. | warning | p22 |
| [C3 Counts key no outcome can have](rules/C3.md) | Your code read a counts key whose width or spaces no key of the result has, so it reads 0 whatever the circuit does. | problem | p26, p29 |
| [C4 Exact comparison of equivalent objects](rules/C4.md) | `==` found two Operators, Statevectors or SparsePauliOps different, though they are equal up to a global phase or the order of their terms. | warning | p36 |
| [C5 Order of marginal_counts indices](rules/C5.md) | `marginal_counts` ignores the order of the indices it is given; its keys keep the circuit's bit order. | warning | p42 |

## E: Your expectations

| Rule | What it reports | Severity | Pattern |
| --- | --- | --- | --- |
| [E1 Your assertions](rules/E1.md) | Each `assert_state`, `assert_distribution` or `assert_equivalent` call holds for the circuit as it was at that line. | problem | p11, p12, p13 with assertions |
| [E2 Differs from the baseline run](rules/E2.md) | A circuit gives different outcomes from the same circuit in the baseline run (`qisdebug run --save-baseline`, then `--baseline`). | problem | p15 |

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

S2–S5 read each measured circuit that was run or transpiled. A script that
only transpiles and draws a circuit is checked too; a circuit that was only
built, or only composed into another, is not, since ops after a measurement
there may be meant. When none was run or transpiled, their coverage reads
`n/a: no measured circuits were run or transpiled`.

Each rule's page lists its known false positives: the cases where it fires on code that is not wrong.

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

(checks-bounded-to-sdk-versions)=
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

The corpus was last run in full on Qiskit 2.0.3, 2.1.2, 2.2.3, 2.3.1, 2.4.0,
2.5.2 and 2.6.3, and on Aer 0.17.2 and 0.18.4. Every check works on all of
them except the one below.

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
then write the check until `tests/test_corpus.py` passes for it, and give it a page in `docs/rules/` with a row in the table above. See
{doc}`contributing`.

```{toctree}
:hidden:

rules/S1
rules/S2
rules/S3
rules/S4
rules/S5
rules/S6
rules/S7
rules/S8
rules/S9
rules/S10
rules/S11
rules/S12
rules/S13
rules/S14
rules/S15
rules/S16
rules/S17
rules/P1
rules/P2
rules/P3
rules/P4
rules/P5
rules/P6
rules/P7
rules/P8
rules/P9
rules/P10
rules/C1
rules/C2
rules/C3
rules/C4
rules/C5
rules/E1
rules/E2
```
