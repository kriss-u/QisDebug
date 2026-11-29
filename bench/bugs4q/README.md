# Bugs4Q evaluation

QisDebug run on the real Qiskit bugs collected by Bugs4Q, without
expectations, to see what the checks find on their own and what they
report on code that is correct.

## Source and licence

The programs come from
[Bugs4Q-Framework](https://github.com/Z-928/Bugs4Q-Framework), commit
`e596a25`, by Pengzhan Zhao et al., under the Apache License 2.0 (copied
here as `LICENSE`). Each `bNN/` directory holds the buggy and fixed versions
of Bugs4Q's `qiskit/NN`, changed as follows, and each file says so in its
docstring:

- Ported to Qiskit 2: `execute(...)` became `backend.run(transpile(...))`,
  `Aer`/`BasicAer` became `BasicSimulator` with a fixed seed, `cu1` became
  `cp`, `qc.qasm()` became `qasm2.dumps(qc)`, and `QasmSimulator` options
  were dropped.
- Plotting and drawing calls were removed; they do not affect the bug.
- The bug itself, and the fix, are kept as Bugs4Q has them.

## Which bugs are here

Bugs4Q has 42 Qiskit bugs. 13 are bugs in the user's own code that give a
wrong result without an error, and are ported here. The other 29 are out of
scope (`bugs.json` lists them):

- **21 raise an exception**, or use an API Qiskit 2 removed. The traceback
  already names the line, so a debugger adds nothing.
- **8 are not bugs in circuit code**: a bug in Qiskit itself, code working
  on Qiskit's internal circuit graph (the DAG), drawing or plotting,
  simulator performance options, or reading a statevector after measuring,
  which Qiskit 2 rejects.

Of the 13, five are **silent** mistakes a check could name without knowing
what the program is for, and eight are **intent** bugs: valid circuits that
do something other than what the author meant, which only an expectation
can catch.

## Results

`python bench/bugs4q/evaluate.py` from the repository root prints this table.
`rule:line` is a finding; "none (N ran)" means no finding, with N checks run.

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

All five silent bugs are caught, with no false positive on a fixed
script. S8 on b30's fixed version is correct: Bugs4Q's fix still resets two
helper qubits while they are entangled (purity 0.53 and 0.70), because its
uncomputation runs after the search qubits have been flipped back; its
counts stay close to uniform. `bugs.json` marks that finding as expected.

The eight intent bugs are valid circuits that do something other than what
their author meant; no check reports them without an expectation.

## History

The first run, on QisDebug 1.0.1, caught only b12 and reported three
findings on fixed scripts. Each became a fix or a check:

| Finding | Change |
| --- | --- |
| S1 on b27's fixed version: an inverse passed to `compose(..., inplace=True)` counted as never used | `compose(inplace=True)` records a use of the circuit composed in |
| S3 on b21: `cx(1, 2)` after measuring qubit 1 still flips qubit 2 | S3 skips a gate that also acts on a qubit measured later |
| S5 on b31: a spare qubit beside one `cx(0, 1)` | S5 needs a line that put a separate gate on each other qubit |
| P3 and P5 skipped on b25 as dynamic, for resets before any gate | resets on qubits nothing has touched are ignored |
| b21 missed: a measurement added after the circuit ran | P6, gates added after the run |
| b30 missed: helper qubits reset while entangled | S8, reset of an entangled qubit |
| b39 missed: controlled gates on qubits still in \|0> | S9, a circuit that does nothing |
| b05 missed: `qc.from_qasm_str(...)` on a circuit, its result dropped | S1 covers `from_qasm_str`, `from_qasm_file` and `from_instructions` called on a circuit; circuits they load are recorded op by op |
