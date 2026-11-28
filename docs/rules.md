# Rule catalogue

Every rule below except A1 and A2 has a buggy/fixed pair in
`bench/patterns/` that proves it fires on the bug and stays quiet on the
fix. A1 and A2 catch faults in Qiskit or a backend rather than in user code,
so no corpus pattern makes them fire: their statistics (impossible outcomes,
the G-test) are unit-tested in `tests/test_stats.py`, and the corpus checks
that they skip what they must (n01). The **fact it needs** column is
why the rule runs on a recorded run instead of on your source: a linter
reading the file cannot see loop-resolved indices, which circuit object
actually ran, the parameter objects behind a binding, or the layout a
transpile chose.

Each check ends as `ok`, `problem`, `warning` or `skipped: reason` in the
run's coverage (`qisdebug show --json`, the window's Coverage tab). A
skipped check never counts as passed.

## Tier B: structure that needs run-time facts

| Rule | Severity | Fires when | Fact it needs | Pattern |
| --- | --- | --- | --- | --- |
| R1 | problem | A circuit returned by `compose`, `copy`, `assign_parameters`, `inverse` or `power` is never used afterwards: not run, transpiled, composed, drawn or derived from | Program lineage: which circuit came from which call | p01 |
| R2 | warning | `measure_all()` on a circuit that already had classical bits; Qiskit adds a second register and count keys become `"00 00"` | Classical bit count at the call | p03 |
| R3 | warning | A gate acts on a qubit after its last measurement, with no later measurement, so it cannot change any result | Loop-resolved qubit indices per op | p06 |
| R4 | warning | A classical bit is written by two measurements with nothing reading it in between, so the first result is lost | Resolved clbit indices | p07 |
| R5 | warning | A measured qubit no gate touched, while the qubits measured with it were all touched by one line, as a loop one turn short leaves it | Resolved indices and the line that added each op | p05 |
| R6 | warning | Positional `assign_parameters([...])` where the parameters were created in a different order than the alphabetical order Qiskit binds in | Parameter objects and their creation order | p02 |
| R7 | problem | An Estimator observable passed unmapped to a transpiled circuit whose qubits the layout moved (`apply_layout` missing) | The transpile's layout and the observable's width | p10 |

## Tier A: what ran differs from what was built

| Rule | Severity | Fires when | Fact it needs | Pattern |
| --- | --- | --- | --- | --- |
| R8 | problem | Gates were added to a circuit after it was transpiled, and the transpiled copy without them is what ran | Lineage plus the version of the source that each run used | p08 |
| R9 | problem / warning | A circuit transpiled for one backend ran on another: it uses qubit pairs or gates the second one lacks (problem), or the targets merely differ (warning). Backends are compared by coupling map and basis gates, never by name | The transpile target and the executing backend's target | p09 |
| A1 | problem | An ideal backend returned an outcome the circuit cannot produce (exact probability below 1e-12). For a transpiled circuit the reference is the circuit as it was when transpiled, so a transpiler or layout fault shows here | Shadow simulation of the recorded circuit | none (n01 for the skip) |
| A2 | warning | The counts are far less likely than shot noise allows under the exact distribution (G-test, alpha 1e-3, Holm-corrected across executions) | Shadow simulation and the counts | none |

A1 and A2 skip noisy and non-ideal backends (`skipped: noisy or non-ideal
backend`, pattern n01): their output always differs from ideal, so any
threshold would be a hidden expectation.

## Tier C: your own result lookups

| Rule | Severity | Fires when | Fact it needs | Pattern |
| --- | --- | --- | --- | --- |
| C1 | problem | Your code reads a counts key whose exact probability is about zero while the same key with its bits reversed (within each register) holds the probability | The lookup itself (recorded from the counts object) and the exact distribution | p04 |

## Tier D: expectations

| Rule | Severity | Fires when | Pattern |
| --- | --- | --- | --- |
| D1 | problem | An `assert_state`, `assert_distribution` or `assert_equivalent` in your code does not hold for the circuit as it was at that line | p11, p12, p13 with assertions |

Expectations given to `qisdebug check` (or the MCP `check_expectation` tool)
produce a report, not findings: each point passes or fails, and
`first_failing` names the earliest failing point in circuit order.

## What no rule catches

Patterns p11 (`crz` where `cp` belongs), p12 (`cx(1, 0)` where `cx(0, 1)`
was meant) and p13 (an inverse QFT without its final swaps) are valid
circuits that do exactly what the code says. qisdebug reports nothing for
them until it is told the intended state, by an assertion or by
expectations; then it names the first line that departs from it.

## False positives

- **R3, R4**: an intentional mid-circuit measurement followed by reset and
  reuse is a dynamic circuit, and the rules stay quiet on it (pattern n02).
  Measuring a qubit twice on purpose without a read in between still fires
  R4.
- **R5**: a qubit measured on purpose to read 0 (an ancilla check, for
  example) fires when its neighbours were all set up by one line.
- **R6**: binding by a dictionary (`assign_parameters({theta: 1.0})`) never
  fires; only positional sequences do.
- **R9 warning**: two backends with different targets that both support
  everything the circuit uses produce a warning, not a problem.
- **A2**: with very many executions, a few low p-values are expected; the
  Holm correction keeps the false alarm rate near alpha across the run.

## Adding a rule

A new rule starts with a pattern: add `bench/patterns/pNN_name/` with
`buggy.py`, `fixed.py` and `expected.json` naming the rule and the line,
then write the check until `tests/test_corpus.py` passes for it. See
{doc}`contributing`.
