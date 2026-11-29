# Coding agents

qisdebug gives an agent the same findings a person gets, in replies small
enough to keep in context. Two ways in, with the same workflow:

- **The skill**, `skills/qisdebug/SKILL.md`, for agents with a shell. It
  teaches the workflow with CLI commands and `--json`.
- **The MCP server**, `qisdebug-mcp`, for agents that call tools.

qisdebug never decides what a program should do. Findings without an
expectation come from rules about Qiskit usage; anything about the intended
algorithm comes from expectations the agent writes.

## The MCP server

```bash
pip install --pre "qisdebug[mcp]"
qisdebug-mcp --root /path/to/project
```

`--root` defaults to the directory the server starts in. Scripts outside
it are refused, and runs are kept in `.qisdebug/runs/` under it. For Claude
Code:

```bash
claude mcp add qisdebug -- qisdebug-mcp --root /path/to/project
```

Other clients take the same command and arguments in their MCP server
configuration.

### The six tools

| Tool | Does | CLI equivalent |
| --- | --- | --- |
| `run(script, args=[], timeout_s=120, baseline=None)` | Records and analyses a script in a child process; returns the run id, verdict counts, findings with `file:line`, skipped checks and the last 40 lines of output. `script_failed` is true when the script exited non-zero, and `script_raised` gives its exception and line; `skipped_checks` then has a `script` entry, and when no check ran it lists every check's reason, so it is never empty for a script that did not finish. With `baseline` (a run id, or `saved` for the script's saved baseline), circuits whose outcomes changed are E2 findings, and `baseline_diff` gives each circuit's first differing gate | `qisdebug run --json --baseline-run RUN` |
| `list_runs(limit=10)` | Recent runs with their verdicts | `qisdebug runs --json` |
| `get_finding(run_id, finding_id)` | One finding with evidence, source excerpt, circuit excerpt and the state there; for E2 and P5 also `comparison`: each side's circuit, the gate the finding points at there, its outcomes and the state just after it, with the two states' fidelity | `qisdebug show RUN --finding ID --json` |
| `inspect(run_id, at, top_k=8)` | What a line (`file:line`, `file:line#k`, `circuit:op`) added, and the top amplitudes after it | `qisdebug show RUN --at POINT --json` |
| `check_expectation(run_id, expectations)` | Evaluates expected states, distributions, marginals or equivalence at points; returns each result and `first_failing` | `qisdebug check RUN --expect FILE --json` |
| `diff_runs(run_a, run_b)` | The first instruction that differs, with the line on each side, and the findings that appeared or went away | `qisdebug diff A B --json` |

Every reply is cut to about 8 KB (the longest list loses its tail first,
and the reply names what was cut), never contains a full statevector, and
is scrubbed for secrets again before it is sent. A tool that cannot answer
(a script that is not there, a line that added nothing) fails the call
(`isError`) with the reason, rather than returning it as a result. A script that runs past
its timeout is stopped with `SIGTERM`, then `SIGKILL` five seconds later,
together with any processes it started.

## The workflow

1. `run` the script. Read `findings` (problems first) and every
   `skipped: ...` entry in the coverage. With `script_failed`, the script
   did not finish: report where it raised before anything else.
2. For a finding, `get_finding` gives the line and the evidence. Fix it,
   `run` again with `baseline` set to the first run, and check that the
   finding moved to `findings_only_in_a`.
3. With no findings but wrong behaviour, the circuit is probably valid but
   wrong. `inspect` a few lines to see what they built, then
   `check_expectation` with the states the algorithm should reach there.
   `first_failing` is where it departs; add points between the last pass and
   the first failure until it is one line.

## Rules for agents

- Basis labels and count keys put qubit 0 on the **right**.
- A skipped check is not a pass. Never report code as correct while a check
  the question depends on was skipped; say which and why.
- Warnings are leads, not conclusions: check them against the code.
- Ask for top-k amplitudes and marginals, never full statevectors.
