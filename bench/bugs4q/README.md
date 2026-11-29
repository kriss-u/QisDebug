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
These are the results for QisDebug 1.0.1.

| Bug | Kind | Expected | Buggy | Fixed | Verdict |
| --- | --- | --- | --- | --- | --- |
| b05 | silent | none | none (0 ran) | none (0 ran) | missed |
| b08 | intent | expectation | none (0 ran) | none (0 ran) | needs an expectation |
| b12 | silent | S2 | S2:13 | none (8 ran) | caught |
| b17 | intent | expectation | none (8 ran) | none (8 ran) | needs an expectation |
| b21 | silent | none | S3:24 | S3:24 | missed |
| b25 | intent | expectation | none (6 ran) | none (6 ran) | needs an expectation |
| b26 | intent | expectation | none (8 ran) | none (8 ran) | needs an expectation |
| b27 | intent | expectation | none (8 ran) | S1:22 | needs an expectation |
| b29 | intent | expectation | none (8 ran) | none (8 ran) | needs an expectation |
| b30 | silent | none | none (6 ran) | none (6 ran) | missed |
| b31 | intent | expectation | S5:22 | S5:22 | needs an expectation |
| b34 | intent | none | none (0 ran) | none (0 ran) | missed |
| b39 | silent | none | none (8 ran) | none (8 ran) | missed |

Three findings on fixed scripts are false positives:

- **S1 on b27 (problem).** The inverse QFT returned by `inverse()` is passed
  to `compose(..., inplace=True)`, which S1 does not count as a use.
- **S3 on b21.** Qubit 1 is only the control of `cx(1, 2)` after it is
  measured; the gate still changes qubit 2, so "cannot change the results"
  is wrong. It also fires on the buggy version, for the wrong reason.
- **S5 on b31.** Qubit 2 is a spare qubit. S5 fires because one `cx(0, 1)`
  touched both other qubits, but its premise is a loop one turn short, which
  a single two-qubit gate is not.

The misses point at checks QisDebug does not have:

| Bug | What went wrong | A check that would name it |
| --- | --- | --- |
| b05 | `qc.from_qasm_str(...)` builds a new circuit and the result is thrown away | S1 for constructors called on an instance |
| b21 | qubit 2 is measured only after the circuit ran, so classical bit 2 is always 0 | a classical bit that no measurement wrote, in counts the code reads |
| b30 | `reset` on helper qubits still entangled with the search register | a reset of an entangled qubit |
| b39 | every gate is controlled by a qubit still in \|0>, so the circuit does nothing | a circuit that leaves its input state unchanged |

P3 and P5 were skipped on b21, b25 and b30 as dynamic circuits, because of
`reset`. In b25 the resets come first, on qubits nothing has touched, where
a reset does nothing; that circuit could be checked exactly.
