---
name: qisdebug
description: Find bugs in Qiskit code by recording a script with qisdebug and reading its findings. Use when a Qiskit script gives wrong counts, states or expectation values, or when asked to debug quantum circuit code.
---

# Debugging Qiskit code with qisdebug

qisdebug records a Qiskit script without changing it, then reports
**findings**: what looks wrong, the numbers behind it, and the user's line
of code that caused it. Every command below takes `--json`; use it and read
the JSON, not the text output.

Install: `pip install qisdebug` (the `qisdebug` command). Runs are written to
`.qisdebug/runs/` in the working directory.

## 1. Run the script and read the findings

```bash
qisdebug run --json path/to/script.py [script args...]
```

Stdout is the JSON alone (the script's own prints go to stderr, and their
last lines are in `stdout_tail`). Read:

- `findings`: ranked, problems first. Each has `id`, `rule`, `severity`,
  `message`, `at` (`file`, `line`) and `next_step`.
- `coverage.checks`: every check's status: `ok`, `problem`, `warning` or
  `skipped: <reason>`.
- `run_id`: the name to pass to the other commands.
- `raised`: set when the script ended with an exception (`type`,
  `message`, `at`); the findings then cover only what ran before it.

## 2. A finding names a line: open it, fix it, confirm

```bash
qisdebug show RUN_ID --finding S1-1 --json
```

This gives the evidence, the source lines around `at` (the marked line is
the cause), the related lines, the ops around it in the circuit, and the
state at that op. Fix the code, run the script again, then compare:

```bash
qisdebug diff OLD_RUN_ID NEW_RUN_ID --json
```

The finding should be in `findings_only_in_a`, and `programs` shows the
first op that changed, with the line on each side.

## 3. No findings, but the behaviour is wrong: supply expectations

No rule catches a circuit that is valid but does the wrong thing (a gate
with the wrong control, a missing swap, the wrong rotation). You know the
intended algorithm, so write down what the state should be after a few
lines and let qisdebug find the first line where it isn't.

First see what a line built and the state after it:

```bash
qisdebug show RUN_ID --at script.py:16 --json
```

`--at` takes `file:line`, `file:line#k` (the k-th time that line added
gates, for loops), `file:function` (after that function's last gate; it
survives edits that move lines, so prefer it in expectations), or
`circuit:op`. A run id may be `latest`. Then write `expectations.json`:

```json
{
  "expectations": [
    {"at": "script.py:14", "state": {"00": [0.7071, 0], "01": [0.7071, 0]}},
    {"at": "script.py:15", "marginals": {"0": 0.5, "1": 0.5}},
    {"at": "script.py:18", "distribution": {"00": 0.5, "11": 0.5}}
  ]
}
```

Each entry has `at` and exactly one of:

- `state`: basis label to `[re, im]` amplitude (global phase is ignored)
- `distribution`: outcome to probability (count keys if the circuit has
  measured by then, otherwise basis labels of all qubits)
- `marginals`: qubit index to the probability of reading 1
- `equivalent_to`: a QPY or OpenQASM file holding the intended circuit so far

and optionally `atol`. Then:

```bash
qisdebug check RUN_ID --expect expectations.json --json
```

`first_failing` is the earliest point, in circuit order, whose expectation
fails (the command exits 3 when any point fails). The bug is between the last passing point and that one. Add points
in between and check again until the failing point is a single line.

## Rules

- **Bit order.** Basis labels and count keys put qubit 0 (and classical
  bit 0) on the **right**: `"01"` means qubit 0 is 1.
- **Never report the code as correct while any check is skipped.** A
  `skipped: ...` entry in `coverage.checks` means that check did not run
  (too large, dynamic circuit, noisy backend). Say which checks were
  skipped and why.
- **A script that raised did not finish.** With `raised` set (or a non-zero
  `exit_code`), say where it raised; the code is not shown correct by the
  absence of findings.
- **Warnings are leads, not conclusions.** Check a warning against the
  code before calling it a bug.
- **Never silence a finding yourself.** Add a `# qisdebug: ignore[RULE]`
  comment only when the user asks for it; fix the code otherwise.
- **Never paste full statevectors** into the conversation. Use the top-k
  amplitudes and per-qubit marginals the commands return.
- **qisdebug never decides what the program should do.** Findings without
  an expectation come from rules about Qiskit usage; anything about the
  intended algorithm comes from the expectations you wrote.

## Other commands

- `qisdebug runs --json`: recent runs with their verdicts.
- `qisdebug show RUN_ID --json`: the verdict of an earlier run.
- `qisdebug doctor --json`: versions, and whether recording works on the
  installed Qiskit.

With the MCP server (`pip install "qisdebug[mcp]"`, command
`qisdebug-mcp --root PROJECT`), the same workflow is available as the tools
`run`, `list_runs`, `get_finding`, `inspect`, `check_expectation` and
`diff_runs`.
