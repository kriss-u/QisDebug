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
