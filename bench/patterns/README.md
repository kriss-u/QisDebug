# Bug-pattern corpus

Each directory here holds a small Qiskit 2.x program with a known bug, and
states what QisDebug 1.0 must report about it. It is the acceptance test for
the 1.0 checks (design goal G2). A new check starts by adding a pattern here,
then writing the check that makes it pass. The corpus is not shipped in the
wheel.

The patterns use Qiskit's built-in `BasicSimulator`, `StatevectorEstimator`
and `GenericBackendV2`, so they run without Aer. The patterns whose
`expected.json` requires `aer` also need `qiskit-aer`. All randomness is seeded, so every script prints the same
output on every run.

## Layout

A bug pattern (`pNN_*`) has three or four files:

| File | Contents |
| --- | --- |
| `buggy.py` | The program with the bug. It runs to completion and prints its result. |
| `fixed.py` | The same program with the bug fixed. |
| `expected.json` | What QisDebug must report on each script (format below). |
| `expectations.json` | Expectations patterns only: the states an assertion, a baseline or an agent would supply. |

A negative control (`nNN_*`) or the secrets case (`s01_secrets`) has a single
`script.py` and `expected.json`.

## Groups

Each pattern's `group` is the group of checks meant to catch it (see
`docs/rules.md`, with one page per check in `docs/rules/`); check ids start with the group's letter.

| Group | Source of the oracle | Patterns |
| --- | --- | --- |
| `pipeline` (P) | Built vs executed: what ran differs from what was built | p08, p09, p14, p16, p20, p23, p24, p25, p39, p45, p46, n01, n03 |
| `structure` (S) | Structure rules that need run-time facts | p01, p02, p03, p05, p06, p07, p10, p17, p18, p19, p21, p27, p28, p30, p31, p32, p33, p34, p35, p37, p38, p40, p41, p43, p44, p47, n02, s01 |
| `results` (C) | The user's own result lookups | p04, p22, p26, p29, p36, p42 |
| `expectations` (E) | An expectation supplied by an assertion, a baseline or an agent | p11, p12, p13, p15 |

Expectations-group bugs are wrong but valid circuits: the program does exactly what the
code says. QisDebug reports nothing for them unless it's given an
expectation. Their `expected.json` says so, and the expectations that do
localize them are in `expectations.json`.

## `expected.json`

```text
{
  "id": "p01",
  "title": "one line",
  "group": "structure" | "pipeline" | "results" | "expectations",
  "symptom": "what the buggy and fixed scripts print, and why it matters",
  "symptom_kind": "differs" | "none",    # "differs": buggy and fixed print different output
  "requires": ["aer"],                     # extras needed to run the script
  "argv": [...], "env": {...},             # optional: how to run the script
  "forbidden_strings": [...],              # optional: must not appear in any QisDebug output
  "buggy" | "fixed" | "script": {
    "script": "buggy.py",
    "expect": [                            # findings that must be reported
      {"rule": "S1", "severity": "problem" | "warning", "file": "buggy.py",
       "line": 16, "line_contains": "qc.compose(bell_pair())"}
    ],
    "allow": ["S5"],                       # other rules that may also fire (warnings or problems)
    "require_skips": [                     # coverage entries that must say a check was skipped
      {"check": "P3", "reason_contains": "noisy"}
    ],
    "with_expectations": {                 # expectations group only
      "file": "expectations.json",
      "first_failing": "buggy.py:19" | null
    }
  }
}
```

Any problem finding that is not in `expect` or `allow` fails the pattern.
`line_contains` is checked against `line`, so if a script is edited and the
line moves, the corpus test fails instead of silently pointing at the wrong
code.

## `expectations.json`

```text
{
  "expectations": [
    {"at": "buggy.py:19", "at_contains": "qc.cx(1, 0)", "fixed_at_contains": "qc.cx(0, 1)",
     "state": {"<basis label>": [re, im], ...}, "atol": 1e-6}
  ]
}
```

`state` is the exact state the circuit should be in after the line in `at`,
written as sparse amplitudes keyed in Qiskit's little-endian bit order.
Measurements are removed before comparing. The states were computed from
`fixed.py` with `qiskit.quantum_info.Statevector`, not written by hand. On
`buggy.py` every point before `first_failing` must pass and `first_failing`
must fail. On `fixed.py`, where each point is the line holding
`fixed_at_contains` (the fix can change the line itself), every point must
pass.

## Patterns

| Id | Bug | Rule | Severity |
| --- | --- | --- | --- |
| p01 | `compose()` without `inplace=True` drops the subroutine | S1 | problem |
| p02 | `assign_parameters([...])` binds in alphabetical, not creation, order | S6 | warning |
| p03 | `measure_all()` over existing classical bits adds a second register, so the two-bit keys read never match | S2, C3 | warning, problem |
| p04 | Counts key read big-endian; Qiskit keys are little-endian | C1 | problem |
| p05 | Off-by-one loop leaves a measured qubit with no gate | S5 | warning |
| p06 | Gate placed after the qubit's final measurement | S3 | warning |
| p07 | Two qubits measured into the same classical bit | S4 | warning |
| p08 | Gates added after `transpile()` never reach the executed circuit | P1 | problem |
| p09 | Transpiled for one backend, run on another | P2 | problem |
| p10 | Estimator observable not mapped with `apply_layout` | S7 | problem |
| p11 | QPE kickback with `crz` where `cp` is needed | expectations | |
| p12 | `cx` with control and target swapped | expectations | |
| p13 | Hand-written inverse QFT missing its swaps | expectations | |
| p14 | A custom transpiler pass removes two CX gates with a rotation between them | P5 (and P3) | problem |
| p20 | The same pass, on a circuit whose counts it leaves unchanged (only a phase differs) | P5 | problem |
| p15 | A helper edited between two runs swaps a CX's control and target (`baseline.py` is the known-good run) | E2 | problem |
| p21 | A Grover oracle computes an AND into an `AncillaRegister` qubit and never uncomputes it before the diffuser | S10 | problem |
| p22 | A Bell state is measured, then `get_statevector()` is printed: it shows one collapsed outcome | C2 | warning |
| p23 | A Bell pair is sampled from a circuit with classical bits but no measurement: every shot reads `00` | P7 | problem |
| p24 | A Bell pair measured for the Sampler is reused for Aer's Estimator: ⟨XX⟩ reads 0 instead of 1 | P8 | problem |
| p25 | Noise added to `cx`, circuit transpiled to an `ecr` basis: the run is noiseless | P9 | problem |
| p26 | Two one-bit registers counted with the key `'11'`: Qiskit's keys are `'1 1'`, so the count is always 0 | C3 | problem |
| p27 | `MCXGate(2, ctrl_state="10")` written for a=1 on qubit 0: the string is little-endian, so the flag never flips | S11 | warning |
| p28 | PUB values `[theta, phi]` given as a list: the Sampler binds them in sorted order, `phi` first | S6 | warning |
| p29 | A GHZ state measured on two of three qubits, then `counts['111']`: classical bit 2 is never written, so the count is always 0 | C3 | problem |
| p30 | A Bell pair transpiled onto qubits 3 and 4, then measured as qubits 0 and 1: two idle qubits read `00` | S12 | problem |
| p31 | `Pauli((z, x, phases))` given an array of phases (Qiskit #17212): only the first is read, so `-ZZ` becomes `ZZ` | S13 | problem |
| p32 | `Pauli('-IZZ')[0:2]` meant as `-ZZ`: selecting qubits drops the sign | S13 | warning |
| p33 | A Grover oracle for \|01⟩ built as a gate named `cz` (Qiskit #16938): transpiled for a device it runs as a CZ and finds `11` | S14 | problem |
| p34 | A flip on \|00⟩ built as a gate named `mcx`: Aer runs its own multi-controlled X and reads `000` | S14 | problem |
| p35 | A two-qubit RY layer named `ry`, bound in an Aer Sampler PUB: Aer runs one RY and reads `00` | S14 | problem |
| p36 | `Statevector(qc) != target` after `rx(pi)`: equal up to the phase -i, so the code adds an X and ends at \|0⟩ | C4 | warning |
| p37 | An X gate renamed `slow_x` for its own noise: transpiling gives back the name `x`, so the noise never applies (Qiskit #14387) | S15 | warning |
| p38 | A swapped Bell pair measured, then an `x`, and only transpiled, never run: the `x` can never change a result | S3 | warning |
| p39 | The angle of a `cry` swept in an Aer Estimator PUB: Aer ignores it (qiskit-aer #2323), so every point reads 1 | P10 | problem |
| p40 | An `if_test` placed before the `measure` it depends on: the bit is still 0, so its body never runs | S16 | problem |
| p41 | `SparsePauliOp.assign_parameters([...])`: the values go to the terms in no fixed order (Qiskit #17823) | S6 | problem |
| p42 | `marginal_counts(counts, [2, 0])` returns the counts of `[0, 2]` | C5 | warning |
| p43 | An inverted `StatePreparation` saved with QPY loads back as the forward one (Qiskit #17000) | S17 | problem |
| p44 | A gate of your own exported to OpenQASM 3 with its two parameters exchanged (Qiskit #17572) | S17 | problem |
| p45 | p14's broken pass on a circuit whose angle is bound after transpiling | P5, P3 | problem |
| p46 | A sweep that binds a circuit transpiled before its last gates were added | P1 | problem |
| p47 | A sweep that binds a transpiled circuit, with an observable not mapped to it | S7 | problem |
| n01 | Correct circuit on a noisy backend: must be `skipped`, not a problem | | |
| n02 | Intentional mid-circuit measure and reset: must stay quiet | | |
| n03 | A state preparation undone by its inverse: QPY loses the inverse, so qisdebug once reported it | | |
| s01 | Token in `argv`, environment, a service call and a flagged line: must never appear in output | S1 | problem |

Notes from building the corpus on qiskit 2.6.2:

- In p09 both `GenericBackendV2` instances report the same name
  (`generic_backend_3q`). P2 has to compare coupling maps and basis gates, not
  backend names. A simulator ignores the coupling map, so the counts don't
  change; on hardware the circuit would be rejected or rerouted.
- In p11 and p13 the buggy scripts print identical counts. That's a
  coincidence of the two circuits, not an error: their exact output
  distributions are the same.
