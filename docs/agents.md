# Coding agents

qisdebug gives an agent the same findings a person gets, in replies small
enough to keep in context. There are two interfaces to the same checks, and
one skill that teaches the workflow over either:

- **The MCP server**, `qisdebug-mcp`, for agents that call tools.
- **The CLI with `--json`**, for agents with a shell and no MCP connection.
- **The skill**, shipped in the package (`qisdebug skill install`),
  teaches an agent when to use qisdebug and how to read its replies. It
  uses the MCP tools when they are connected, and otherwise the CLI. It
  contains no analysis or server code of its own.

qisdebug never decides what a program should do. Findings without an
expectation come from rules about Qiskit usage; anything about the intended
algorithm comes from expectations the agent writes.

## The MCP server

Appearance is controlled by the MCP client. Use the client's theme settings
to choose Light, Dark, or System where available.

```bash
pip install "qisdebug[mcp]"
qisdebug-mcp --root /path/to/project
```

`--root` defaults to the directory the server starts in. Scripts outside
it are refused, and runs are kept in `.qisdebug/runs/` under it.

### Available tools

| Tool | Does | CLI equivalent |
| --- | --- | --- |
| `run(script, args=[], timeout_s=120, baseline=None, expect=None, save_baseline=False)` | Records and analyses a script in a child process; returns the run id, verdict counts, findings with `file:line`, skipped checks, the last 40 lines of output (`stderr_tail` holds only what the script wrote to stderr), and `qisdebug_version` and `python`, the install that answered. `script_failed` is true when the script exited non-zero, and `script_raised` gives its exception and line; `skipped_checks` then has a `script` entry, and when no check ran it lists every check's reason, so it is never empty for a script that did not finish. With `baseline` (a run id, `latest`, or `saved` for the script's saved baseline), circuits whose outcomes changed are E2 findings, and `baseline_diff` gives each circuit's first differing gate. `save_baseline` keeps the run as the script's saved baseline; `expect` evaluates an expectations file and returns the report under `expectations`. A glob (`*.py`, `controls/*.py`) runs every match and returns one row per script: its findings as `rule severity file:line`, skipped count and run id | `qisdebug run --json [--baseline-run RUN] [--save-baseline] [--expect FILE]`; `baseline="saved"` is `--baseline`; a glob has no CLI form |
| `list_runs(limit=10)` | Recent runs with their verdicts, and `qisdebug_version` and `python` | `qisdebug runs --json [--limit N]` |
| `get_finding(run_id, finding_id)` | One finding with evidence, source excerpt, circuit excerpt and the state there; for E2 and P5 also `comparison`: each side's circuit, the gate the finding points at there, its outcomes and the state just after it, with the two states' fidelity | `qisdebug show RUN --finding ID --json` |
| `inspect(run_id, at, stage="built", top_k=8)` | What a point (`file:line`, `file:function`, either with `#k`, or `circuit:op`) added, and the top amplitudes after it; `built` is the only stage this release accepts | `qisdebug show RUN --at POINT --json [--program ID]` |
| `check_expectation(run_id, expectations=None, expect_file=None)` | Evaluates expected states, distributions, marginals or equivalence at points, given inline or as an expectations file; returns each result and `first_failing` | `qisdebug check RUN --expect FILE --json` |
| `diff_runs(run_a, run_b)` | The first instruction that differs, with the line on each side, and the findings that appeared or went away (`findings_only_in_a` / `_b`, as `RULE file:line`) | `qisdebug diff A B --json` |
| `compare_circuits(run_id, left, right)` | Two circuits in the same run, selected by name or ID, with recorded shot totals, outcome distributions, and states at the starting cursors | `qisdebug compare RUN LEFT RIGHT --json` |

Any `run_id` may be `latest`, the newest run. Every reply is cut to about 8 KB (the longest list loses its tail first,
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
   `run` again, and `diff_runs(old, new)`: the finding should be in
   `findings_only_in_a`, and nothing unexpected in `findings_only_in_b`.
   Don't confirm a fix with `baseline`: a fix that changes outcomes is
   reported as E2 against the buggy run. A baseline is for changes that must
   keep outcomes the same, such as a refactor.
3. With no findings but wrong behaviour, the circuit is probably valid but
   wrong. `inspect` a few lines to see what they built, then
   `check_expectation` with the states the algorithm should reach there.
   `first_failing` is where it departs; add points between the last pass and
   the first failure until it is one line. Anchor to functions
   (`"at": "qpe.py:inverse_qft"`, the state after that function's last gate)
   where you can: unlike line numbers, they survive the fix.
4. To check a whole folder, `run("*.py")` and open the rows with findings.

## Rules for agents

- Basis labels put qubit 0 on the **right**. Count keys are little-endian
  too: the rightmost character is classical bit 0.
- A skipped check is not a pass. Never report code as correct while a check
  the question depends on was skipped; say which and why.
- Warnings are leads, not conclusions: check them against the code.
- Never add a `# qisdebug: ignore` comment to make a finding go away unless
  the user asks for it. A finding silenced that way is still counted under
  `ignored` (`verdict.ignored` in MCP replies).
- Ask for top-k amplitudes and marginals, never full statevectors.

## Setting up an agent

The skill ships inside the `qisdebug` package. It is a folder in the
[Agent Skills](https://agentskills.io/) format, so `SKILL.md` and its
`references/` work unchanged in every agent that reads that format.
`agents/openai.yaml` only adds a display name for OpenAI's apps; other
agents ignore it.

Each agent needs two things: the skill folder where it looks for skills,
and, for the MCP tools, the `qisdebug-mcp` command in its MCP configuration.
Without the MCP server the skill still works through the CLI, as long as
the agent has a shell.

```bash
qisdebug skill install --agent claude        # or codex, antigravity
qisdebug skill install --agent claude --global   # for all your projects
```

This copies the skill into the current project, or with `--global` into
your home folder:

| `--agent` | Project | `--global` | MCP server |
| --- | --- | --- | --- |
| `claude` (Claude Code) | `.claude/skills/qisdebug/` | `~/.claude/skills/qisdebug/` | `claude mcp add` |
| `codex` (OpenAI Codex) | `.agents/skills/qisdebug/` | `~/.agents/skills/qisdebug/` | `codex mcp add` |
| `antigravity` (Google Antigravity) | `.agents/skills/qisdebug/` | `~/.gemini/config/skills/qisdebug/` | `mcp_config.json` |

Codex and Antigravity both read `.agents/skills/` in a project, so one
install there serves both. A copy keeps the version you installed; after
upgrading qisdebug, run the command again with `--force`. With `--link` the
install is a symlink to the folder in the package instead, so it follows
upgrades, but it breaks if that Python environment is removed. `--force`
replaces only an earlier install of the qisdebug skill, never another folder
of the same name. `qisdebug skill path` prints the shipped folder, for
agents not listed here.

Registering the MCP server:

```bash
# Claude Code
claude mcp add qisdebug -- qisdebug-mcp --root /path/to/project
# OpenAI Codex (writes ~/.codex/config.toml)
codex mcp add qisdebug -- qisdebug-mcp --root /path/to/project
```

Antigravity reads `.agents/mcp_config.json` in the project, or
`~/.gemini/config/mcp_config.json` for all projects:

```json
{
  "mcpServers": {
    "qisdebug": {
      "command": "qisdebug-mcp",
      "args": ["--root", "/path/to/project"]
    }
  }
}
```

Other agents that read Agent Skills (Gemini CLI, Cursor, VS Code and
others) take the same folder (`qisdebug skill path`) and the same MCP
command; see their documentation for where. These locations belong to the agents, not to qisdebug, and have
moved between releases. If the skill does not show up, check the agent's
own list of active skills.
