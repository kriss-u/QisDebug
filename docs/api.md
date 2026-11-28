# Public API

Most uses need no Python API at all: `QISDEBUG=1 python script.py` or
`qisdebug run script.py` record unchanged code, and the CLI, the window, the
terminal view and the MCP server read the results. The functions below are for recording part
of a script, leaving assertions in code, and reading run files from Python.

| Name | Use |
| --- | --- |
| `start(run_dir=None, config=None, view=None)` | Start recording in this process; does nothing if already recording. `view="tui"` or `"gui"` opens the run in that view when recording ends |
| `end()` | Stop, write the run file and return its path (None if not recording) |
| `recording()` | Whether a session is recording |
| `assert_state`, `assert_distribution`, `assert_equivalent` | Expectations in code: one check when not recording, an E1 finding when they fail |
| `load_run(path)` | Read a run file into a validated `Run` |
| `Config` | Session settings: run directory, memory cap for exact simulation, redaction patterns, `raise_on_assert`, include and exclude globs, `view` |
| `Run`, `Finding`, `Severity` | The run file's model and its findings |
| `QisDebugError`, `RunNotFoundError`, `RunSchemaError`, `ExtraMissingError`, `AssertionFailedError` | Errors; all are `QisDebugError` |

Everything under `qisdebug.core`, `qisdebug.qiskit`, `qisdebug.cli`,
`qisdebug.gui`, `qisdebug.tui` and `qisdebug.mcp` is internal (see
{doc}`reference`). `qisdebug.core.query` is the read API every surface
shares, and `qisdebug.core.viewer` what the window and the terminal view
share; both are documented there, and may change between releases.

## `qisdebug`

```{eval-rst}
.. automodule:: qisdebug
   :members:
   :show-inheritance:
```
