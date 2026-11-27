# Contributing to QisDebug

Thanks for considering a contribution. QisDebug is a debugging and observability
tool for Qiskit, and its value comes from being reliable across Qiskit
versions and unobtrusive in real projects — contributions that keep it that
way are especially welcome.

## Status

QisDebug is being rebuilt for 1.0 on the `rewrite/1.0` branch. The 0.2 code
has been removed there, and the design that replaces it is
[`docs/designs/qisdebug_1_0_design.md`](https://github.com/kriss-u/QisDebug/blob/rewrite/1.0/docs/designs/qisdebug_1_0_design.md).
Its Detailed Implementation Plan lists every file each stage creates or
changes. A contribution should name the stage and the files it implements.

## Ground rules

- Every patch QisDebug installs onto Qiskit internals must check that the
  target still exists before patching it. A missing target is recorded in the
  run's coverage record and skipped, never raised.
- Recording never changes the circuit, options or job a backend receives, and
  never submits extra jobs to a remote or hardware backend. Reference results
  come from a separate shadow simulation of the recorded circuit.
- Don't require users to change their existing circuit-building or execution
  code. `QISDEBUG=1` and `qisdebug run` must keep working on unmodified
  scripts.
- Qiskit types stay in `qisdebug.qiskit`. `qisdebug.core` imports nothing
  from qiskit or from the CLI, GUI or MCP packages, and those surfaces never
  import each other. `import-linter` enforces this.
- The CLI, GUI and MCP server only read run files through `core.query`.
  Findings are produced by checks, never computed in a surface.
- A new check starts with a pattern: add a buggy/fixed pair under
  `bench/patterns/` with its expected finding, then write the check that makes
  it pass.

See [CLAUDE.md](https://github.com/kriss-u/QisDebug/blob/main/CLAUDE.md) for the full design rules.

## Getting set up

```bash
git clone https://github.com/kriss-u/QisDebug.git
cd QisDebug
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install
```

`pre-commit install` sets up the commit-message check and runs pylint and
pyright on each commit, so problems surface locally before CI.

See [INSTALL.md](https://github.com/kriss-u/QisDebug/blob/main/INSTALL.md) for details on optional extras.

## Development workflow

1. Create a branch off `rewrite/1.0` while the rewrite is in progress
   (off `main` once 1.0 is released).
2. Make your change.
3. Add or update tests. Hooks are tested in isolation, one test module per
   hook, since they are the parts most likely to break across Qiskit
   releases. Checks are tested against the `bench/patterns/` corpus.
4. Run the test suite and lints:

   ```bash
   pytest
   pylint src tests
   pyright src tests
   ```

5. If you touched the public API, a hook's behavior or a check, update
   `README.md` and the docs.
6. Open a pull request describing what changed and why. Reference the Qiskit
   version(s) you tested against, especially if you touched a hook.

## Commit messages and releases

Commits and pull request titles follow
[Conventional Commits](https://www.conventionalcommits.org/). Releases are
fully automated: every push to `main` runs
[python-semantic-release](https://python-semantic-release.readthedocs.io/),
which reads the commits since the last tag, picks the next version, updates
`CHANGELOG.md`, tags the release, and publishes it to PyPI. Nobody edits the
version number by hand.

| Commit                                   | Effect on version         |
| ---------------------------------------- | ------------------------- |
| `fix: ...`, `perf: ...`                  | patch (`0.1.0` → `0.1.1`) |
| `feat: ...`                              | minor (`0.1.0` → `0.2.0`) |
| `feat!: ...` or a `BREAKING CHANGE:` footer | minor while on `0.x`, major from `1.0` on |
| `docs:`, `chore:`, `refactor:`, `test:`, `ci:`, `build:`, `style:` | no release |

Pull requests are squash-merged, so the PR title becomes the commit on
`main` and is what decides the release; CI rejects titles that don't follow
the convention. Pushing to the `beta` branch publishes prereleases such as
`0.2.0b1`.

Releases run only on pushes to `main` and `beta`. Work on `rewrite/1.0` and
other branches never publishes anything. Before the first 1.0 stage is merged
to `beta` or `main`, `major_on_zero` in `pyproject.toml` has to be set to
`true`, otherwise semantic-release turns the breaking change into 0.3.0.

The release job pushes its version-bump and changelog commit directly to the
protected `main` branch, so instead of the default `GITHUB_TOKEN` it mints a
short-lived token from a private GitHub App that is a bypass actor on the
`main` ruleset. The App needs only the *Contents: Read and write* repository
permission and is installed on this repository alone. The workflow reads its
Client ID from the `RELEASE_APP_CLIENT_ID` repository variable and its private
key from the `RELEASE_APP_PRIVATE_KEY` repository secret; if either is
missing, the release job fails before changing anything.

## Testing against multiple Qiskit versions

If you're changing a hook, test against both the pinned dev version and the
oldest supported version (`qiskit>=2.0`) if you can, since internals shift
between releases. If a Qiskit internal you're patching against has changed
shape, update the compatibility check for that patch rather than assuming the
new shape is universal.

## Reporting bugs

Open a GitHub issue with:

- The Qiskit, qiskit-aer, and Python versions you're using
- A minimal circuit that reproduces the issue
- What you expected vs. what QisDebug recorded (or the traceback, if it
  crashed)

## Code style

- Use Pydantic models for anything validated or written to a run file, and
  docstrings on all modules, classes and functions. In the recording hot path,
  use plain slotted records and convert them to Pydantic models once, when
  the run is built.
- Comments are reserved for non-obvious edge cases or tricky logic; avoid
  comments that restate what a line does.

## License

By contributing, you agree that your contributions will be licensed under the
project's [MIT License](https://github.com/kriss-u/QisDebug/blob/main/LICENSE).
