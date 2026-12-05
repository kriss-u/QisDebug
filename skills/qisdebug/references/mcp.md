# QisDebug MCP tools

The `qisdebug` Python package provides the server. It runs locally over stdio:

```bash
pip install "qisdebug[mcp]"
qisdebug-mcp --root /path/to/project
```

`--root` defaults to the directory the server starts in.

## Behaviour common to all tools

- **Workspace.** Scripts, expectation files and `equivalent_to` files outside
  `--root` are refused. Runs are kept in `.qisdebug/runs/` under the root, or
  in `QISDEBUG_DIR` if that is set.
- **Run ids.** A run id is the id a reply returned, `latest` (the newest run),
  or a unique prefix of an id.
- **Errors.** A tool that cannot answer (no such script, run or finding, or a
  point that added nothing) fails the call with `isError` and the reason. It
  does not return the reason as a result.
- **Size.** Each reply is cut to about 8 KB. The longest lists lose their tail
  first, and `truncated` names each list that was cut. States are top-k only.
- **Secrets.** Every reply, including the script's output, is scrubbed for
  credentials.
- **Version.** `run` and `list_runs` replies carry `qisdebug_version` and
  `python`, which identify the install that answered.

## run(script, args=[], timeout_s=120, baseline=None, expect=None, save_baseline=False)

Records `script` in a child process, analyses it and returns the verdict.
The child is equivalent to `qisdebug run --json`.

- `timeout_s` is clamped to 1–3600. On timeout the script's process group
  gets SIGTERM, then SIGKILL 5 s later, and `timed_out` is true.
- `baseline`: a run id, `latest`, or `saved` (the script's saved baseline).
  Circuits whose outcomes differ from the baseline become E2 findings, and
  `baseline_diff` (shaped like `diff_runs`) gives each circuit's first
  differing gate.
- `save_baseline`: keep this run as the script's saved baseline.
  `baseline_saved` gives its path.
- `expect`: an expectations JSON file in the workspace. The report is under
  `expectations`.

Reply fields:

| Field | Meaning |
| --- | --- |
| `run_id` | Pass to the other tools. `null` (with `note`) when the script ended without a run summary; read `stderr_tail` |
| `script_failed` | The script exited non-zero or raised |
| `script_raised` | The exception: its type, message and the user's line |
| `exit_code`, `timed_out` | How the child ended |
| `analysis` | Analysis state, `done` when the checks ran |
| `verdict` | Counts: `problems`, `warnings`, `ignored` |
| `findings` | Top 10: `id`, `rule`, `severity`, `message`, `at` (`file:line`) |
| `more_findings` | How many findings were left out of `findings` |
| `skipped_checks` | Check id to reason. It has a `script` entry if the script raised, and it lists every `n/a` reason when no check ran |
| `hooks_not_attached` | Recording hooks that did not attach on this Qiskit |
| `stdout_tail`, `stderr_tail` | Last 40 lines. `stderr_tail` holds only what the script itself wrote, such as a traceback |

**Glob mode.** A `script` containing `*`, `?` or `[` runs every matching
`.py` file in the workspace, one after another. The reply has `scripts`,
`with_findings` and `runs`: one row per script with `script`, `run_id`,
`findings` (as `RULE severity file:line`), `skipped` (a count),
`script_failed` and `timed_out`. `baseline`, `expect` and `save_baseline`
are refused in this mode.

## list_runs(limit=10)

Returns the newest runs first (limit 1–100). Each row has `run_id`,
`script`, `started`, `analysis`, `problems` and `warnings`.

## get_finding(run_id, finding_id)

Returns one finding in full. `finding_id` is the finding's id (`S1-1`),
its rule when only one finding has that rule (`S1`), or its number.

- `finding`: everything in the summary, plus `evidence`, `related` lines
  and `next_step`
- `source`: lines around `at`, with the cause `marked`.
  `changed_since_run` is set if the file was edited after the run.
- `call_path`, `circuit` (the ops around the finding), `state` (top 8)
- `comparison`: for E2 and P5 only. It gives each side's circuit, the gate
  the finding points at, its outcomes, the state after that gate and the
  fidelity between the two sides. It is `null` for other rules.

## inspect(run_id, at, stage="built", top_k=8)

Shows what a point added, and the state after it. For `at`, see
[expectations.md](expectations.md#points). `top_k` is at most 64.
`stage="built"` is the only stage this release accepts. The reply has
`hits` (each time the point added ops), `chosen`, `circuit` and `state`.
`state` has `top` amplitudes (`basis`, `magnitude`, `phase`,
`probability`), per-qubit Bloch vectors, and `skipped` when the state could
not be simulated. When a line built several circuits, the MCP tool picks
one for you; the CLI's `show --at ... --program ID` lets you choose.

## check_expectation(run_id, expectations=None, expect_file=None)

Give exactly one: `expectations` as an inline list, or `expect_file` (a
workspace path to `{"expectations": [...]}`). For the format, see
[expectations.md](expectations.md). The reply has `results` (each with `at`,
`kind`, `status` (`pass`, `fail` or `skipped`), `reason`, `fidelity` or
`total_variation`, and `largest_differences`), plus `first_failing`,
`passed`, `failed` and `skipped`. A `skipped` result is not a pass.

## diff_runs(run_a, run_b)

Compares two runs. `programs` has one entry per changed circuit pair, with
`first_divergent_op`, `at_a`/`at_b` (the line on each side), `op_a`/`op_b`,
`size_delta`, `depth_delta`, `shots`, `counts_total_variation`, and the
largest `outcome_deltas` as `[bitstring, probability_a, probability_b]`. `only_in_a` and
`only_in_b` list circuits found in only one run. `findings_only_in_a` and
`findings_only_in_b` list findings as `RULE file:line`: with the old run as
`a`, a fixed finding is in `findings_only_in_a`, and a new one is in
`findings_only_in_b`.

## compare_circuits(run_id, left, right)

Compares two circuits in one run, selected by recorded ID or unique name.
The `before` and `after` entries include outcomes, shot totals when available,
and the states at the starting cursors. `distance` is the total variation
distance between the outcome distributions.
