# Expectations

An expectation states what the circuit should do at one point of a run.
QisDebug compares it with the recorded circuit. It never makes one up, so
the values must come from the intended algorithm.

## Points

A point names where in the user's code to look:

| Form | Meaning |
| --- | --- |
| `file.py:LINE` | After the ops that line added, directly or through helpers it called |
| `file.py:LINE#K` | The K-th time that line added ops, for loops |
| `file.py:FUNCTION` | After that function's last gate. Prefer this form, because it survives edits that move lines |
| `file.py:FUNCTION#K` | After the K-th call of the function |
| `CIRCUIT:OP` | A program id or name, and an op index |

## Format

The same format works inline (MCP `expectations`) and in a file
(`{"expectations": [...]}`, which MCP `expect_file`, `qisdebug check
--expect` and `qisdebug run --expect` all read):

```json
{
  "expectations": [
    {"at": "bell.py:prepare", "state": {"00": [0.7071, 0], "11": [0.7071, 0]}},
    {"at": "bell.py:14", "marginals": {"0": 0.5, "1": 0.5}},
    {"at": "bell.py:18", "distribution": {"00": 0.5, "11": 0.5}, "atol": 0.01},
    {"at": "qft.py:inverse_qft", "equivalent_to": "reference/iqft.qpy"}
  ]
}
```

Each entry has `at` and **exactly one** of:

| Property | Value | Compared by | Default `atol` |
| --- | --- | --- | --- |
| `state` | Basis label to `[re, im]`, or a real number. Global phase is ignored | fidelity ≥ 1 − atol | 1e-6 |
| `distribution` | Outcome to probability. Use count keys once the circuit has measured, otherwise basis labels of all qubits | total variation ≤ atol | 1e-3 |
| `marginals` | Qubit index (as a string) to P(reading 1) | largest difference ≤ atol | 1e-3 |
| `equivalent_to` | A QPY or OpenQASM file holding the intended circuit up to this point | circuit equivalence | — |

Optional keys: `atol`, `label` (echoed in the result), and `program` (which
circuit, when the point built several). Other keys are ignored, so you can
leave notes in a file.

`equivalent_to` paths are relative to the expectations file, or to the
workspace root for inline expectations. Over MCP they must be inside the
workspace.

Labels put qubit 0 on the **right**: `"01"` means qubit 0 is 1.

## Narrowing a failure

1. Start with 3–5 points spread over the algorithm's stages, for example
   after state preparation, after the oracle and after the inverse QFT.
2. `first_failing` is the earliest failing point in circuit order. The bug
   lies after the last passing point and at or before `first_failing`.
3. Add points in that gap and check again. Stop when the gap is one line or
   one small function.
4. A result with status `skipped` gives a `reason`, such as a circuit that is
   too large or a point whose ops cannot be rebuilt. It says nothing about
   correctness, so pick a different point or report it.
