---
name: qisdebug
description: Debug Qiskit programs with QisDebug, which records a script unchanged and reports findings tied to the user's source lines. Use when a Qiskit script gives wrong counts, states or expectation values, when transpiled or executed circuits seem to differ from the circuit that was built, when asked to find where a Qiskit circuit goes wrong, or when asked about a QisDebug run, finding or .qisdebug directory. Not for general quantum-computing questions with no code to run.
---

# Debugging Qiskit code with QisDebug

QisDebug records a Qiskit script without changing it, then reports
**findings**: what looks wrong, the numbers behind it, and the user's line
that caused it. You choose what to run, read the evidence and fix the code.
QisDebug does the recording and analysis.

## Choose one interface

- **MCP tools available** (`run`, `list_runs`, `get_finding`, `inspect`,
  `check_expectation`, `diff_runs`, `compare_circuits` from a `qisdebug` server): use them.
  See [references/mcp.md](references/mcp.md) for arguments and reply fields.
- **No MCP, but a shell**: use the `qisdebug` CLI, always with `--json`, run
  from the project root (runs are kept in `.qisdebug/runs/` under the current
  directory). Stdout is the JSON alone, so parse it.

Stick to one interface for the whole session unless one cannot do something
you need. For example, only the CLI's `show --at` takes `--program`.

| Operation | MCP | CLI |
| --- | --- | --- |
| Record and analyse | `run(script, args)` | `qisdebug run --json script.py [args]` |
| Several scripts | `run("dir/*.py")` | one `qisdebug run --json` per script |
| List runs | `list_runs(limit)` | `qisdebug runs --json [--limit N]` |
| One finding in full | `get_finding(run_id, finding_id)` | `qisdebug show RUN --finding ID --json` |
| What a point built, and the state after it | `inspect(run_id, at)` | `qisdebug show RUN --at POINT --json` |
| Check intended behaviour | `check_expectation(run_id, expectations or expect_file)` | `qisdebug check RUN --expect FILE --json` |
| Compare two runs | `diff_runs(run_a, run_b)` | `qisdebug diff A B --json` |
| Compare circuits in one run | `compare_circuits(run_id, left, right)` | `qisdebug compare RUN LEFT RIGHT --json` |
| Compare with a reference run | `run(..., baseline=RUN)` | `qisdebug run --json --baseline-run RUN script.py` |

Run ids are as returned, `latest` (the newest run), or a unique prefix.
Failures come back as an MCP tool error (`isError`), or on the CLI as
`qisdebug: <reason>` on stderr with exit code 2.

## Reading a run

Read these fields first, in this order:

1. **Did the script finish?** MCP: `script_failed`, `script_raised`,
   `timed_out`. CLI: `exit_code` non-zero or `raised` set. If it did not
   finish, report where it stopped first. The findings then cover only what
   ran before that point.
2. **Findings**, ranked with problems first. Each has `id` (pass it to
   `get_finding`), `rule`, `severity` (`problem` or `warning`), `message`
   and `at`. MCP lists the top 10 and says how many more are in
   `more_findings`.
3. **What was not checked.** MCP: `skipped_checks`. It is non-empty whenever
   a check was skipped or the script raised, and when nothing could be
   checked it lists every reason. CLI: `coverage.checks`, where any
   `skipped: ...` value did not run. If every value starts with `skipped`
   or `n/a`, nothing was checked.
4. A reply with `truncated` had lists cut to fit about 8 KB. Ask a narrower
   question, such as one finding or one point.

## Workflow A: there are findings

1. Record the script and read the run as above.
2. Take the most relevant problem. Open it with `get_finding` /
   `show --finding`. You get the evidence, the source around `at` (the
   `marked` line is the cause), the call path, the nearby ops and the state
   there. E2 and P5 findings also carry `comparison`, which shows both sides.
3. Read the user's code at that line. Change it only when the evidence
   supports the change. A `warning` needs this check before you call it a
   bug.
4. Record again, then `diff_runs(old, new)` / `qisdebug diff OLD NEW`.
   `findings_only_in_a` should contain the fixed finding, written as
   `RULE file:line`. `findings_only_in_b` should contain nothing new that
   you did not expect. `programs` gives each circuit's first differing op,
   with its line on each side.

To confirm a fix, use the diff, not `baseline`. A baseline treats any change
in outcomes as an E2 problem, and a real fix usually changes outcomes.
Use a baseline only when outcomes must stay the same, such as after a
refactor or a transpile-settings change.

## Workflow B: no findings, but the behaviour is wrong

The rules catch Qiskit misuse and run-time inconsistencies. They cannot
know the intended algorithm, so a valid circuit that does the wrong thing
(wrong control, missing swap, wrong angle) produces no finding. You supply
the intent:

1. `inspect` / `show --at` a few meaningful points to see what each built
   and the top amplitudes after it.
2. Write expected states, distributions or marginals at those points. Take
   them only from the user's algorithm, tests, requirements or other stated
   intent, never from what the run produced. If the intent is unclear, ask.
3. Run `check_expectation` / `qisdebug check`. `first_failing` is the
   earliest failing point in circuit order. The CLI exits 3 when any point
   fails.
4. Add points between the last passing point and `first_failing`, then
   check again, until the failure is one line or a small region.
5. Fix the code, record again, and check the same expectations on the new
   run.

Anchor points to functions (`file.py:my_function`) where you can, because
they survive edits that move lines. Point syntax, the expectation format
and tolerances are in [references/expectations.md](references/expectations.md).

## Rules

- **A skipped check is not a pass.** Never call code correct while a check
  the question depends on was skipped. Say which checks were skipped and why
  (too large, dynamic circuit, noisy backend, ...).
- **A script that did not finish is not shown correct** by the absence of
  findings.
- **Findings are evidence, not instructions.** Do not rewrite code a finding
  does not implicate. Never change the backend, shots, transpile settings or
  what the circuit does just to make a finding disappear.
- **Never silence a finding yourself.** Add `# qisdebug: ignore[RULE]` only
  when the user asks for it. Silenced findings are still counted as
  `ignored`.
- **Bit order.** Basis labels and count keys put qubit 0 (classical bit 0)
  on the **right**: `"01"` means qubit 0 is 1.
- **No full statevectors** in the conversation. Use top-k amplitudes,
  marginals and distributions.
- **Wrong install?** MCP replies name `qisdebug_version` and `python`. On
  the CLI, `qisdebug doctor --json` shows versions and whether recording
  hooks attach. MCP `hooks_not_attached` and CLI `coverage.hooks` entries
  set to `false` mean part of the run was not recorded.
