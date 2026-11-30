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
| b21 | silent | P6 | S3:24, P6:29 | none (7 ran) | caught |
| b25 | intent | expectation | none (10 ran) | none (10 ran) | needs an expectation |
| b26 | intent | expectation | none (10 ran) | none (10 ran) | needs an expectation |
| b27 | intent | expectation | none (10 ran) | none (11 ran) | needs an expectation |
| b29 | intent | expectation | none (10 ran) | none (10 ran) | needs an expectation |
| b30 | silent | S8 | S8:41 | S8:60 | caught |
| b31 | intent | expectation | none (10 ran) | none (10 ran) | needs an expectation |
| b34 | intent | none | none (0 ran) | none (0 ran) | missed |
| b39 | silent | S9 | S9:10 | none (10 ran) | caught |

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
