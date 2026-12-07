# Evaluation

How QisDebug's checks do on bugs from other people's code, with no
expectations given. Each benchmark lives in `bench/` with the scripts, a
manifest saying which check should catch each bug, and a script that
re-runs the evaluation, so every number here can be reproduced.

The checks are written to report a mistake without knowing what the
program is for. A circuit that is valid but does something other than what
its author meant (an *intent* bug) is out of their reach: it needs an
expectation (an assertion or a baseline, the E checks). The benchmarks
count those bugs separately instead of as misses.

## Bugs4Q

[Bugs4Q](https://github.com/Z-928/Bugs4Q-Framework) (Zhao et al.) collects
42 real Qiskit bugs from GitHub and Stack Exchange, each with a buggy and a
fixed version. The pairs are in `bench/bugs4q/`, ported to Qiskit 2 and an
offline simulator with a fixed seed; the bug and the fix are kept as
Bugs4Q has them. Run the evaluation from the repository root with:

```bash
python bench/bugs4q/evaluate.py
```

### Which bugs are in scope

| Group | Bugs | Why |
| --- | --- | --- |
| Raises an exception, or uses an API Qiskit 2 removed | 21 | The traceback already names the line |
| Not a bug in circuit code | 8 | A bug in Qiskit itself, code on Qiskit's internal circuit graph, drawing, simulator options, or reading a statevector after measuring |
| Silent: a wrong result, no error, and a check could name it | 5 | In scope for the checks |
| Intent: a valid circuit that does something else | 8 | Needs an expectation |

### Results

A finding is written `rule:line`. "none (N ran)" means no finding, with N
checks run.

| Bug | Kind | Expected | Buggy | Fixed | Verdict |
| --- | --- | --- | --- | --- | --- |
| b05 | silent | S1 | S1:14 | none (0 ran) | caught |
| b08 | intent | expectation | none (0 ran) | none (0 ran) | needs an expectation |
| b12 | silent | S2 | S2:13 | none (10 ran) | caught |
| b17 | intent | expectation | none (10 ran) | none (10 ran) | needs an expectation |
| b21 | silent | P6 | S3:24, P6:29 | none (8 ran) | caught |
| b25 | intent | expectation | none (10 ran) | none (10 ran) | needs an expectation |
| b26 | intent | expectation | none (11 ran) | none (10 ran) | needs an expectation |
| b27 | intent | expectation | none (11 ran) | none (12 ran) | needs an expectation |
| b29 | intent | expectation | none (10 ran) | none (10 ran) | needs an expectation |
| b30 | silent | S8 | S8:41 | S8:60 | caught |
| b31 | intent | expectation | none (10 ran) | none (10 ran) | needs an expectation |
| b34 | intent | none | none (0 ran) | none (0 ran) | missed |
| b39 | silent | S9 | S9:10 | none (11 ran) | caught |

All 5 silent bugs are caught, and no fixed script gets a wrong finding.
The S8 on b30's fixed version is right: Bugs4Q's fix still resets two
helper qubits while they are entangled (their purity is 0.53 and 0.70),
because its uncomputation runs after the search qubits are flipped back.
b34 builds no circuit (it reads `Statevector.from_label` directly), so
nothing is recorded. b05 and b08 report "0 ran" on both sides for the same
reason: nothing in them is executed, so no check has a run to read.

### 1.0.1 against 1.1.0

The first run, on 1.0.1, caught 1 of the 5 silent bugs and reported
findings on 3 fixed scripts. Every miss and every wrong finding became a
fix or a new check in 1.1.0:

| | 1.0.1 | 1.1.0 |
| --- | --- | --- |
| Silent bugs caught | 1 of 5 (b12) | 5 of 5 |
| Fixed scripts with a wrong finding | 3 (b21, b27, b31) | 0 |

| What the first run showed | Change in 1.1.0 |
| --- | --- |
| S1 on b27's fixed version: an inverse passed to `compose(..., inplace=True)` counted as never used | `compose(inplace=True)` records a use of the circuit composed in |
| S3 on b21: `cx(1, 2)` after measuring qubit 1 still flips qubit 2 | S3 skips a gate that also acts on a qubit measured later |
| S5 on b31: a spare qubit beside one `cx(0, 1)` | S5 needs a line that put a separate gate on each other qubit |
| P3 and P5 skipped on b25 as dynamic, for resets before any gate | Resets on qubits nothing has touched are ignored |
| b21 missed: a measurement added after the circuit ran | New check P6, gates added after the run |
| b30 missed: helper qubits reset while entangled | New check S8, reset of an entangled qubit |
| b39 missed: controlled gates on qubits still in \|0⟩ | New check S9, a circuit that does nothing |
| b05 missed: `qc.from_qasm_str(...)` on a circuit, its result dropped | S1 covers `from_qasm_str`, `from_qasm_file` and `from_instructions` called on a circuit |

### Limits

- Thirteen pairs is a small sample. "No wrong findings" here says the
  checks are not noisy on these scripts, not that they never are.
- The new checks were written after seeing these bugs, so this benchmark
  shows they work, not how well they generalise. Each also has a pattern
  pair of its own in `bench/patterns/` (p16 to p19), written separately.

## LintQ programs

[LintQ](https://github.com/sola-st/LintQ) (Paltenghi and Pradel) is a
static checker for Qiskit. Its authors collected 7,568 Qiskit programs from
GitHub and labelled 345 of LintQ's warnings on them by hand. QisDebug was
run on the same programs: unlike Bugs4Q, nobody chose these for having a
bug, so they show how noisy the checks are on ordinary code. Everything is
in `bench/lintq/`; its README says how to fetch the dataset and re-run it.

### Method

Of the 7,568 programs, 2,730 parse, run a circuit (`execute(` or `.run(`),
need no IBM account and are not test files. Each ran under
`qisdebug run --json` in a macOS sandbox with no network, writes only to
its own scratch folder, and a 60-second limit. Most were written for
Qiskit 0.x, so a small compatibility layer adds back `execute`, `Aer`,
`BasicAer` and the old gate names as calls into Qiskit 2 and Qiskit Aer,
without changing any circuit.

| How the programs ended | Programs |
| --- | --- |
| Ran to the end | 801 |
| Raised (mostly imports of packages that no longer exist, such as Qiskit Aqua) | 1,898 |
| Timed out | 31 |
| Ran a circuit with at least one check run (543 ran to the end, 110 raised later) | 653 |

Every finding on those 653 programs was labelled by reading the program:
**bug** (the program does something its author would want to know about),
**harmless** (the finding is true, but nothing the program prints or plots
is affected) or **wrong** (the finding is false, or reports something the
program clearly means to do). The labels and a reason for each are in
`bench/lintq/labels.json`.

### Results

| Rule | Findings | Bug | Harmless | Wrong |
| --- | --- | --- | --- | --- |
| P6 gates added after the run | 2 | 1 | 0 | 1 |
| S2 `measure_all()` beside a register | 3 | 3 | 0 | 0 |
| S3 gate after the final measurement | 5 | 1 | 4 | 0 |
| S4 overwritten classical bit | 16 | 4 | 9 | 3 |
| S5 measured qubit never touched | 1 | 0 | 0 | 1 |
| S8 reset of an entangled qubit | 1 | 1 | 0 | 0 |
| S9 circuit that does nothing | 5 | 1 | 0 | 4 |
| **All** | **33** | **11** | **13** | **9** |

33 findings on 653 programs: 24 of them true, and 11, in 9 programs, point
at a real bug. Among those:

- `half_adder` measures its inputs into the classical bits that held the
  sum and carry, so "The sum is" prints the inputs (S4).
- `or_with_qubits` reuses one circuit for every row of a truth table, so
  the gates of earlier rows pile up and every row after `00` prints the
  wrong output (S4).
- `phase_blocksphere` has a helper that measures the caller's circuit in
  place, so the `h` added for the next experiment comes after the
  measurement and changes nothing (S3, S4).
- `representingqubitstates` adds `measure_all()` after the run and then
  plots the old counts as if measured (P6).
- A Grover oracle resets its compare ancilla instead of uncomputing it
  (S8), the same mistake as Bugs4Q's b30.
- `entanglement` says it entangles two qubits, but there is no `h` before
  the `cx` (S9).

The wrong findings are mostly a single input tried on purpose: four of the
five S9 findings are an oracle demo shown on input `00`, which no check
can tell from a forgotten `h` without an expectation. One S4 is a recording
gap: `qiskit_qae` removes a measurement with `circ.data.pop()`, which
QisDebug does not see.

Nine of the S4 findings are harmless for the same reason: one circuit
reused across the turns of a loop, measured into the same bit each turn
and run each turn, so every run repeats the earlier turns. With a reset
between turns the bit read is still right, but it is the shape behind
`or_with_qubits` and `phase_blocksphere`, and S4 says so in its own
message.

### Against LintQ's labels

LintQ's authors labelled a sample of its warnings, not all of them, and
the dataset does not include LintQ's full output. So the comparison covers
those 345 labelled warnings: 147 are in the 2,730 programs chosen here, and
59 in the 653 QisDebug could check.

- Where the two have a matching rule, they agree. LintQ's three labelled
  `measure-all-abuse` warnings in checked programs are QisDebug's three S2
  findings. LintQ's `double-measurement` and `operation-after-measurement`
  warnings on `qrpgcg` and `correlations` are S4 and S3 findings here
  (labelled harmless: true, but the printed results are right).
- LintQ reports four teleportation programs (five warnings) for
  `operation-after-measurement`: `cx(1, 2)` and `cz(0, 2)` after measuring
  qubits 0 and 1. QisDebug does
  not, on purpose. By the deferred-measurement principle those controlled
  gates do what classically controlled corrections would, qubit 2 is
  measured afterwards, and the counts are right.
- LintQ's three other true `double-measurement` warnings in checked
  programs measure one qubit twice into two different bits. QisDebug does
  not report that: nothing is overwritten, and in these programs it is the
  lesson ("the second one will always give the same outcome as the first").
- LintQ's `constant-classic-bit`, `oversized-circuit` and
  `unmeasurable-qubits` (an unused qubit or a bit that always reads 0) and
  `deprecated-identity` have no QisDebug counterpart: they do not change a
  result, or are API style.
- None of the nine programs where QisDebug found a real bug is in LintQ's
  labelled sample except the three S2 ones, so whether LintQ warns on the
  other six is not known.

On Bugs4Q, LintQ's labelled warnings cover two of the five silent bugs in
scope above (b12 as `measure-all-abuse`, b21 as
`operation-after-measurement`); QisDebug catches all five. LintQ also
reported 22 false positives on Bugs4Q, most of them `unmeasurable-qubits`.

### What the run changed

The first runs on these programs found false findings and two recording
bugs. Each became a fix with a test, released in 1.1.1:

| What the runs showed | Fix |
| --- | --- |
| P6 and P3 on a circuit first seen already holding gates (a transpiled copy, a random circuit) | Circuit versions count the instructions it held when first seen, as op positions do |
| P3 on Aer's `statevector_simulator`, which reports probabilities as counts for a circuit with no classical bits | P3 skips circuits with no classical bits |
| P3 on `measure_all()` added to a transpiled circuit | The circuit that ran is compared, not the transpile's input |
| P5 on multi-controlled gates built with a clean helper qubit | Qubits the circuit never touches start at `\|0⟩` in every comparison (1.1.1 compared only from the all-zeros state, which hid pass bugs such as p20; 1.2.1 compares on random inputs again, with those qubits held at `\|0⟩`) |
| S1 on `qc.append(sub.inverse())` | A circuit passed to `append` counts as used |
| S3 on `reset` and Aer's `save_statevector` after the last measurement | S3 skips both |
| S4 silent about reused circuits, or calling them overwritten | S4 says the circuit ran and still holds the earlier measurement |
| S5 on `qc.x([0, 1])` writing a bit string, and on a loop with a condition inside | S5 skips lines of `x` gates and needs the qubit just past the end of the run |
| S9 on truth tables, single-qubit demos and unitary-simulator runs | S9 needs a multi-qubit gate, skips a body also run on another input, and skips unitary simulators |
| Noise models passed to `run`, and Aer's legacy simulators | A noise model passed to `run` makes the run noisy; `QasmSimulator`, `StatevectorSimulator` and `UnitarySimulator` count as ideal |

The first run, on 1.1.0, had 67 findings on 393 checked programs, and most
were wrong; 31 were S9. Later runs check more programs (653) because the
compatibility layer moved from Qiskit's `BasicSimulator` to Qiskit Aer,
which still has the old simulator names.

### A rule that was dropped

A candidate rule, gates that cancel, reported adjacent gates on the same
qubits whose product is the identity up to a global phase (`h` twice, `s`
then `sdg`, `cx` twice) on circuits run on an ideal simulator. Its
statement is exact, so it looked safe. On these programs it gave 100
findings in 63 programs, about two of them real bugs (an oracle that
applies its controlled gate twice, an input set with `x(0)` twice). The
rest were:

| Why the gates cancelled | Programs |
| --- | --- |
| A lesson about the cancelling itself (double Hadamard, `s` then `sdg`, a rotation that comes full circle) | ~18 |
| The gate between them sits under an `if` that this input skipped (superdense coding with `00`, BB84 bases) | ~16 |
| A layer applied to every qubit, only some used in between (Bernstein–Vazirani, phase kickback) | ~10 |
| Two blocks meeting (one helper ends with `h`, the next starts with it; compute and uncompute written out) | ~10 |
| Random test circuits, and QPE powers that are the identity | 6 |

It also reported the fixed script of Bugs4Q b30. Run-time facts could
remove three of those rows, but not the first: a demo of `HH = I` and a
duplicated line are the same code, and only the author's intent tells
them apart. That is what expectations are for, so the rule was not
shipped.

### A helper qubit left entangled

The same question decided S10's scope. A probe looked for any unmeasured
qubit still entangled with another when a gate that mixes amplitudes acts
on that other qubit. On these programs it hit 21: two real bugs (a Grover
oracle that never uncomputes its comparator, a Deutsch–Jozsa ancilla left
in \|1⟩ instead of \|−⟩), one likely bug, and 18 circuits where the
entanglement is the algorithm (Shor and order finding, quantum counting,
amplitude estimation, Hadamard tests, Simon). The circuits of both kinds
have the same structure, so S10 examines only qubits declared in an
`AncillaRegister`, where a forgotten uncompute is certain. Of the
programs that ran a check, one declares one (a Grover sudoku solver, which
uncomputes correctly), so S10 reports nothing here; it fires on p21 and
on code that declares its helpers.

### Limits

- The labels are one person's reading of each program; each comes with its
  reason so it can be checked.
- 1,898 of the 2,730 programs could not run, mostly for packages that no
  longer exist. The programs that ran are the simpler ones.
- The fixes were made after seeing these programs, so the final numbers
  are on code the checks were tuned against. Bugs4Q and the pattern
  corpus are separate from them.
