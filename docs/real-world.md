# Real-world issues

Problems people reported in Qiskit code, and what qisdebug does about
each. Every entry names its source, what was verified and on which Qiskit
version, the existing rules that already catch part of it, and the
patterns or candidate checks it led to. A candidate becomes a rule only
after it is reproduced as silent: a wrong result with no error or warning.

Status words used below:

| Status | Meaning |
| --- | --- |
| covered | An existing rule reports it; the rule is linked |
| candidate | Verified silent; a check is possible but not written yet |
| loud | Qiskit already raises or warns, so a finding adds nothing |
| out of reach | Silent, but nothing qisdebug records can show it |

(issue-qiskit-17212)=
## Qiskit #17212: a `Pauli` phase given as an array

- **Source:** [Qiskit/qiskit#17212](https://github.com/Qiskit/qiskit/issues/17212),
  closed as won't fix: Qiskit does not type-check arguments.
- **Reported:** `Pauli((z, x, phase))` with a NumPy array as `phase` keeps
  only the array's first element, so the phase silently becomes 0 or −i.
- **Verified** on Qiskit 2.6.2: an array `[False, True, True]` gives `XXX`
  (no phase), and a float is truncated: `2.7` gives `-XXX`. Neither raises
  or warns when built, printed or multiplied; only the Estimator raises
  when given one.

| Case | Status | Related |
| --- | --- | --- |
| Array phase in `Pauli((z, x, phase))` | covered | {ref}`rule-s13`, pattern p31. Silent in the label, products, the matrix and `Statevector.expectation_value`; only the Estimator raises |
| Float phase with a fraction (`0.3 / 0.1`) | covered | {ref}`rule-s13`: the label and products use 2, the matrix 2.9999999999999996. A whole-number float (`2.0`) is not reported |

Because Qiskit will not add the check, the trap stays in every version;
qisdebug reports it as {ref}`rule-s13`.

(issue-qiskit-16938)=
## Qiskit #16938: a gate of your own named like a standard gate

- **Source:** [Qiskit/qiskit#16938](https://github.com/Qiskit/qiskit/issues/16938),
  closed: names that collide with built-in ones are not supported, and
  much code depending on Qiskit assumes a name identifies the gate.
- **Reported:** appending `Gate("store", 1, [])` raises `IndexError`,
  because Qiskit takes any instruction named `store` for its `Store`.
- **Verified** on Qiskit 2.6.2. The reported case is loud, but the same
  assumption is silent for the standard gate names. A subcircuit named
  `"h"` that applies X, made a gate with `to_gate()`, gives `1` under
  `Statevector` and about 50/50 on `BasicSimulator` and Aer, which run a
  Hadamard. Transpiling for a device puts the standard gate in its place;
  transpiling for a simulator at level 2 or 3 happens to keep the
  definition. Nothing warns.

| Case | Status | Related |
| --- | --- | --- |
| `Gate("store", ...)` appended | loud | `IndexError` at the append |
| A gate named `unitary` or `rz` without its parameters | loud | The simulator raises |
| A gate of your own named like a standard gate (`h`, `cz`, `swap`, `reset`, `barrier`, ...) that does something else | covered | {ref}`rule-s14`, pattern p33. Also shows as {ref}`rule-p5` after a transpile and {ref}`rule-p3` on an ideal simulator, without naming the cause |
| The same with a parameter bound at run time (a layer named `ry`) | covered | {ref}`rule-s14`, pattern p35: compared at a chosen parameter value |
| A gate of your own named like an Aer instruction | covered | {ref}`rule-s14`, pattern p34. Of Aer's 55 instruction names outside the standard list, `mcx`, `mcy`, `mcz`, `mcsx`, `mcswap`, `mcx_gray`, `kraus` and `qerror_loc` run silently in place of the gate; `diagonal`, `multiplexer`, `roerror` and `store` crash the process; the rest raise |
| A gate with no definition named like a standard one (`Gate("cx", 2, [])`) | not a bug | It runs as the standard gate everywhere, the only thing it can mean |
| qisdebug's own simulator ran such a gate as the standard one when it used Aer | fixed | P5 reported a correct transpile as wrong; the simulator now runs your gates by their definitions |

(issue-qiskit-17547)=
## Qiskit #17547: `ParameterExpression` equality and comparing objects

- **Source:** [Qiskit/qiskit#17547](https://github.com/Qiskit/qiskit/issues/17547),
  fixed by [Qiskit/qiskit#17592](https://github.com/Qiskit/qiskit/pull/17592):
  equality stopped comparing an expression's parameters in the move to
  Rust, so `p1 * 0 == p2 * 0` is True in 2.6 and was False in 1.4.
- **Verified** on Qiskit 2.6.2: True, with equal hashes. The two values are
  both 0, so no result changes; the trap is code that assumes equal
  expressions take the same parameters when bound.
- **The wider question**, how `==` behaves on the objects people compare,
  checked on Qiskit 2.6.2:

| Case | Status | Related |
| --- | --- | --- |
| `p1 * 0 == p2 * 0` | out of reach | `ParameterExpression` is compiled code qisdebug cannot observe; fixed upstream |
| `Statevector` or `Operator` `==` on objects equal up to a global phase: False | covered | {ref}`rule-c4`, pattern p36. `Operator(transpiled) == Operator(qc)` is often False for a correct transpile, which may change the global phase |
| `SparsePauliOp` `==` with terms in another order or not simplified: False | covered | {ref}`rule-c4` |
| `Parameter("theta") == Parameter("theta")`: False | loud | They are different parameters; binding the wrong one raises `CircuitError` |
| `QuantumCircuit` `==` compares structure | out of reach | Meant: `h; h` and an empty circuit differ as circuits |
| `DensityMatrix` `==` | not a bug | A density matrix has no global phase |

(issue-qiskit-14387)=
## Qiskit #14387: a standard gate renamed with `gate.name = ...`

- **Source:** [Qiskit/qiskit#14387](https://github.com/Qiskit/qiskit/issues/14387),
  closed: `Instruction.name` should not be written after construction.
- **Reported:** `qc.copy()` drops the new name of a renamed `RZGate`.
- **Verified** on Qiskit 2.6.2. `RZGate(0.3)` renamed loses the name as
  soon as it is appended; `XGate()` cannot be renamed (it raises) but
  `XGate().to_mutable()` can, and keeps the name until a copy, transpile or
  QPY. Noise attached to the new name then never applies, silently: an X
  renamed `slow_x` with depolarizing noise reads `1` in every shot.

| Case | Status | Related |
| --- | --- | --- |
| A standard gate renamed | covered | {ref}`rule-s15`, pattern p37 |
| Noise attached to the new name never applies | covered | {ref}`rule-p9` already reported it at the run line, without the cause |

(issue-qiskit-15461)=
## Qiskit #15461: a `Layout` built from a dictionary has no registers

- **Source:** [Qiskit/qiskit#15461](https://github.com/Qiskit/qiskit/issues/15461),
  closed as intended: a layout can hold some bits of a register, so
  `Layout({...})` does not add the registers, and `get_registers()` is
  empty.
- **Verified** on Qiskit 2.6.2: `transpile(..., initial_layout=Layout({...}))`
  gives the same circuit and layout as the same layout with
  `add_register` called, so the difference does not reach a run through
  Qiskit's own transpiler.

| Case | Status | Related |
| --- | --- | --- |
| `get_registers()` empty for a dictionary layout | out of reach | Only a pass or a backend plugin that reads the registers is affected, and qisdebug does not record layouts given to them |

(issue-aer-2323)=
## Qiskit Aer #2323: swept controlled rotations run at angle 0

- **Source:** [Qiskit/qiskit-aer#2323](https://github.com/Qiskit/qiskit-aer/issues/2323), open.
- **Reported:** Aer's Sampler ignores the angle of a `cry` given in the PUB; a
  commenter found the Estimator returns gradients of exactly 0.
- **Verified** on Qiskit 2.6.2 and Aer 0.18.4 for `crx`, `cry`, `crz` and `cp`, also
  after `transpile(qc, AerSimulator())`; `rxx` and `rzz` are right.

| Case | Status | Related |
| --- | --- | --- |
| Estimator values | covered | {ref}`rule-p10`, pattern p39 |
| Sampler counts | covered | {ref}`rule-p4`, or {ref}`rule-p3` when an outcome is impossible |

(issue-qiskit-17823)=
## Qiskit #17823: a list given to `SparsePauliOp.assign_parameters`

- **Source:** [Qiskit/qiskit#17823](https://github.com/Qiskit/qiskit/issues/17823), open, with a fix proposed.
- **Reported:** the values go to the parameters in the order of a set.
- **Verified** on Qiskit 2.6.2: the same script gave ⟨H⟩ = 6 and then 2, where 8 is right.

| Case | Status | Related |
| --- | --- | --- |
| Values as a list | covered | {ref}`rule-s6`, pattern p41 |

(issue-qiskit-17000)=
## Qiskit #17000: QPY loses the inverse of a `StatePreparation`

- **Source:** [Qiskit/qiskit#17000](https://github.com/Qiskit/qiskit/issues/17000), open.
- **Reported:** `StatePreparation(v).inverse()` loads back as `StatePreparation(v)`.
- **Verified** on Qiskit 2.6.2, also inside a gate of your own and a control-flow block;
  a controlled one is stored correctly. qisdebug stores circuits as QPY and
  was affected itself (pattern n03).

| Case | Status | Related |
| --- | --- | --- |
| Saving such a circuit | covered | {ref}`rule-s17`, pattern p43 |

(issue-qiskit-17572)=
## Qiskit #17572: OpenQASM 3 exchanges a gate's parameters

- **Source:** [Qiskit/qiskit#17572](https://github.com/Qiskit/qiskit/issues/17572), open.
- **Reported:** a gate's definition lists its parameters by name, its call by position.
- **Verified** on Qiskit 2.6.2: the exported circuit read back is not equivalent.

| Case | Status | Related |
| --- | --- | --- |
| Exporting a gate whose parameters are not in name order | covered | {ref}`rule-s17`, pattern p44 |

(pauli-conventions)=
## `Pauli` conventions that lead to silent mistakes

- **Source:** the [`qiskit.quantum_info.Pauli` API reference](https://quantum.cloud.ibm.com/docs/en/api/qiskit/qiskit.quantum_info.Pauli),
  read with issue #17212 above.
- **Verified** on Qiskit 2.6.2, each case run directly.

| Case | What happens | Status | Related |
| --- | --- | --- | --- |
| Label order | `'XYZ'` puts `Z` on qubit 0: the rightmost character is qubit 0 | out of reach | The same little-endian order as count keys ({ref}`rule-c1`) and `ctrl_state` strings ({ref}`rule-s11`); an observable used on a transpiled circuit without its layout is {ref}`rule-s7` |
| Indexing | `Pauli('XYZ')[0]` is `Z`, not `X`: an index is a qubit number | out of reach | Intent: reading qubit 0 on purpose looks the same |
| Selecting qubits drops the phase | `Pauli('-XYZ')[:]` is `XYZ`. Used as an Estimator observable the sign is lost: on \|0⟩, `Pauli('-Z')[:]` gives +1 instead of −1 | covered | {ref}`rule-s13` (a warning), pattern p32. `pauli.delete([...])` keeps the phase |
| `compose` vs `dot` | `X.compose(Z)` (and `X & Z`) is `iY`; `X.dot(Z)` (and `X @ Z`) is `-iY` | loud when it reaches an Estimator | A product of anticommuting Paulis is not Hermitian, and the Estimator raises `Non-Hermitian input observable` |
| `tensor` vs `expand` | `X.tensor(Z)` is `XZ`, `X.expand(Z)` is `ZX` | out of reach | Intent: both orders are valid observables |
| `evolve` frame | `X.evolve(S)` is `-Y` (Heisenberg, the default); `frame='s'` gives `Y` | out of reach | Intent: both pictures are valid |
| `from_sparse_list` order | `SparsePauliOp.from_sparse_list([("XZ", [0, 1], 1)])` puts `X` on qubit 0: characters pair with the index list left to right, the opposite of a label string | out of reach | Intent, as for label order |
| `insert` and `delete` | They take qubit numbers, so `Pauli('XYZ').delete([0])` removes `Z` | out of reach | Intent |
| `str()` of a long Pauli | Truncated after 50 characters with `...` | loud | Parsing the truncated string raises `QiskitError`; `to_label()` gives the full label |
| `==` vs `equiv` | `Pauli('-X') == Pauli('X')` is false; `equiv` ignores the phase | out of reach | Documented behaviour |
| A Pauli with phase ±i as an observable | `Pauli('-iZ')` | loud | The Estimator raises `Non-Hermitian input observable` |

Both covered cases are recorded by hooks on `qiskit.quantum_info.Pauli`
itself (its construction and `pauli[...]`), since by the time a Pauli
reaches an Estimator the phase it lost is gone.
