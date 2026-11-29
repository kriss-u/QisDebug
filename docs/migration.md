# Migrating from 0.2

{doc}`whats-new` summarises what changed and why; this page maps each 0.2
name to its 1.0 replacement.

1.0 is a rewrite. 0.2 recorded a timeline per circuit and let you replay
it; 1.0 records a run file per session and reports findings. Code written
against 0.2 needs changes, but most of it gets shorter: 1.0 needs no
qisdebug lines in your script at all.

## Rolling back

```bash
pip install "qisdebug<1"
```

0.2's documentation is in the
[0.2.0 README](https://github.com/kriss-u/QisDebug/blob/v0.2.0/README.md).

## Starting and stopping

| 0.2 | 1.0 |
| --- | --- |
| `debug = qisdebug.QisDebug(); debug.start()` | `qisdebug.start()`, or no code at all: `QISDEBUG=1 python script.py` or `qisdebug run script.py` |
| `debug.end()` | `qisdebug.end()`, which returns the run file's path |
| `QisDebugConfig`, `debug.configure(...)` | `qisdebug.Config(...)` passed to `start(config=...)`, or `QISDEBUG_DIR`, `QISDEBUG_INCLUDE`, `QISDEBUG_EXCLUDE` |
| `ActivationReport` returned by `start()` | `qisdebug doctor` reports which hook layers attach; each run's coverage records it |
| Several `QisDebug` instances | One session per process |

## Reading what was recorded

| 0.2 | 1.0 |
| --- | --- |
| `debug.get(qc)`, `debug.timelines()`, `debug.circuits()` | `qisdebug.load_run(path)` returns the whole run (`Run`): programs, ops with source lines, transpiles, executions, findings |
| `Timeline.events`, `GateEvent`, `TranspilePassEvent`, `ExecutionSubmittedEvent`, other event classes | `Run.ops`, `Run.transpiles` (with per-pass records), `Run.executions` |
| `Timeline.snapshots`, `StateSnapshotEvent` | States are computed on demand from the recorded circuit: `qisdebug show --at FILE:LINE`, or the window's state pane |
| `debug.export(...)` | The run file itself (`.qisdebug/runs/*.qdrun`, gzip JSON); `qisdebug dump RUN` prints it |
| `debug.clear()` | Delete run files you no longer need |
| `debug.diff(a, b)` | `qisdebug diff RUN_A RUN_B` |
| `TimelineNotFoundError` | `RunNotFoundError` |
| `TelemetryEvent`, `NoteEvent`, `PropertySetChanges` | Removed; a run's `coverage` records hook errors and missing patch targets |

## Viewing

| 0.2 | 1.0 |
| --- | --- |
| `debug.show()`, `debug.show(frontend="gui")` | `qisdebug run --gui script.py`, or `qisdebug show --gui` for an earlier run |
| `debug.show(frontend="cli")`, the Textual TUI | `qisdebug run --tui script.py` or `qisdebug show --tui` (the `tui` extra): the window's panes and keys in the terminal. `qisdebug show`, `--finding` and `--at` print reports |
| `timeline.show()` notebook widget | `!qisdebug show {path}` in a cell |
| `viz` extra | `gui` extra (and `tui` for the terminal view) |

## Breakpoints

Live pause is removed: `add_breakpoint`, `wait_for_breakpoint`, `resume`,
`GateMatchCondition`, `WatchThresholdCondition`, `SeqThresholdCondition`,
`AnomalyCondition`, `BreakpointCondition` and `BreakpointHit` have no 1.0
replacement. Stepping now happens after the run, over the recording: the
window's cursor steps by instruction, line and function, and
`qisdebug show --at FILE:LINE#K` gives the state after any turn of a loop.
To stop when the state is wrong, write an `assert_state` (with
`Config(raise_on_assert=True)` to raise at `end()`).

## MCP

0.2's 26 tools are replaced by six findings-first tools (see {doc}`agents`).
The `mcp` extra now needs `mcp>=2,<3`.

## Still `QisDebugError`

`QisDebugError` is still the base of every error qisdebug raises.
