# Contributing to QisDebug

Thanks for considering a contribution. QisDebug is a debugging and observability
tool for Qiskit, and its value comes from being reliable across Qiskit
versions and unobtrusive in real projects — contributions that keep it that
way are especially welcome.

## Status

QisDebug 1.0 is released. Its design is
[`docs/designs/qisdebug_1_0_design.md`](https://github.com/kriss-u/QisDebug/blob/main/docs/designs/qisdebug_1_0_design.md),
which a change should follow; a change that departs from it updates the
design document in the same pull request. A new check starts with a
buggy/fixed pair in `bench/patterns/` and its expected finding.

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
- Qiskit types stay in `qisdebug.qiskit`, the adapter. `qisdebug.core`
  imports only the standard library, numpy, pydantic and packaging. The CLI
  (`qisdebug.cli`), the window (`qisdebug.gui`), the terminal view
  (`qisdebug.tui`) and the MCP server (`qisdebug.mcp`) never import the
  adapter, Qiskit or each other; the CLI opens the window and the terminal
  view by starting `python -m qisdebug.gui` or `python -m qisdebug.tui`, not
  by importing them.
  Only `qisdebug.mcp.server` imports the MCP SDK. `lint-imports` enforces all
  of this, and CI imports `core` with no Qiskit installed.
- The surfaces only read run files through `qisdebug.core.query` (and the
  two interactive ones through `qisdebug.core.viewer` for the overview,
  newer runs and rerun). Findings, states and comparisons are computed there
  or in the checks, never in a surface. `tests/test_parity.py` checks that
  every corpus finding reads the same in the CLI text, the CLI JSON, the
  window's bridge, the terminal view and the MCP `get_finding` reply. A new
  field a surface shows goes into `core.query` first, and into every surface.
- Qiskit calls that read a run (simulation, drawing, loading QPY) go through
  `qisdebug.qiskit.shadow`, which runs them on one long-lived thread: the
  views call in from short-lived worker threads, and Qiskit crashed the
  interpreter when loading QPY on a fresh thread.

## Adding a check: corpus first

1. Add a pattern directory `bench/patterns/pNN_short_name/` with `buggy.py`
   (runs to completion and shows the symptom), `fixed.py` and
   `expected.json` naming the rule, severity and line that must fire, with
   `line_contains` so a moved line fails loudly. The format is in
   `bench/patterns/README.md`.
2. Run `pytest tests/test_corpus.py -k pNN`: it fails, because no check
   catches the bug yet.
3. Write the check in `qisdebug/core/checks/` (or `qisdebug/qiskit/checks.py`
   if it needs Qiskit semantics), add its id to `RULE_TIERS`, and make the
   pattern pass without new problems on any other pattern.
4. Give it a page, `docs/rules/<ID>.md`, labelled `(rule-<id>)=` so any
   page can link it as ``{ref}`rule-<id>` ``: what it detects, the run-time
   fact it needs, its pattern and its known false positives. Add its row to
   the table in `docs/rules.md` and its id to that page's hidden toctree.
5. If the bug came from a real report, add it to `docs/real-world.md`.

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

1. Fork the repository and create a branch off `development`, the default
   branch. Every change goes to `development` first, fixes included.
2. Make your change.
3. Add or update tests. Hooks are tested in isolation, one test module per
   hook, since they are the parts most likely to break across Qiskit
   releases. Checks are tested against the `bench/patterns/` corpus.
4. Run the test suite and lints:

   ```bash
   pytest
   pylint src tests
   pyright src tests
   lint-imports
   ```

5. If you touched the public API, a hook's behavior or a check, update
   `README.md` and the docs.
6. Open a pull request into `development` describing what changed and why.
   Reference the Qiskit version(s) you tested against, especially if you
   touched a hook.
7. Give the pull request a [Conventional Commits](#commit-messages-and-releases)
   title; CI checks it. On your first pull request from a fork, a maintainer
   approves the checks before they run, as GitHub requires for outside
   contributors. Once they pass, the pull request is squash-merged into
   `development`.

### Releasing (maintainers)

`main` holds exactly what is on PyPI, and the repository requires linear
history, so no merge commit ever lands on `development` or `main`.

1. Open a pull request from `development` into `main` to run the checks.
2. When they pass, land it from the command line instead of the merge button:

   ```bash
   git fetch origin
   git push origin origin/development:main
   ```

   This fast-forwards `main`, so it keeps the same commits as `development`
   and GitHub marks the pull request merged. The merge button would squash
   or rebase them into new commits, and `development` could no longer
   fast-forward to `main`.
3. The push to `main` starts the release. Its last step fast-forwards
   `development` to the release commit.

A fix that cannot wait while `development` holds work not ready to release
may go to `main` in its own pull request. Afterwards, rebase `development`
onto `main` and push it with `--force-with-lease`.

### The architecture diagram

The diagram in the README and the user guide is
`docs/_static/architecture.svg`, rendered from
`docs/_static/architecture.mmd`. After editing the `.mmd`, render it again
and commit both files:

```bash
npx -y @mermaid-js/mermaid-cli -i docs/_static/architecture.mmd \
  -o docs/_static/architecture.svg \
  -c docs/_static/architecture.config.json -b "#F8F9FA"
```

The colours are the Himalayan Rhododendron palette: cobalt for recording,
copper for the run file, pine for analysis, rhododendron for findings and
amethyst for the views, step 50 for a panel and 200 for its boxes. The
light background keeps it readable in dark mode. The config turns off HTML
labels, so the SVG holds plain text that every viewer shows, and moves each
arrow's label off its line, keyed by the two nodes the arrow joins
(`L_script_hooks_0`); a new or renamed arrow needs its own entry there.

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
| `fix: ...`, `perf: ...`                  | patch (`1.0.0` → `1.0.1`) |
| `feat: ...`                              | minor (`1.0.0` → `1.1.0`) |
| `feat!: ...` or a `BREAKING CHANGE:` footer | major (`1.0.0` → `2.0.0`) |
| `docs:`, `chore:`, `refactor:`, `test:`, `ci:`, `build:`, `style:` | no release |

Pull requests are squash-merged, so the PR title becomes the commit that
reaches `main` and is what decides the release; CI rejects titles that don't follow
the convention. Pushing to the `beta` branch publishes prereleases such as
`1.1.0b1`. Bring `beta` up to date with `main` before starting a new
prerelease series, so its version is counted from the latest release.

Releases run only on pushes to `main` and `beta`; work on any other branch
never publishes anything.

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

A check that cannot work on some versions is bounded instead of special-cased:
its bounds live in the adapter's `bounds.json`
(`src/qisdebug/qiskit/bounds.json`), and the analyzer skips it, with the
reason, on runs recorded outside them. Don't write the bounds by hand. When
a new Qiskit comes out, run the probe with the development environment's
Python over the versions you want exact, then review and commit what it
writes:

```bash
python bench/compat/probe.py qiskit 2.0.3 2.1.2 2.2.3 2.3.1 2.4.0 2.5.2 2.6.3 --write
```

It installs this checkout with each version pinned (in environments it
builds with `uv`), runs the pattern corpus with `--ignore-bounds`, and turns
the rules whose patterns fail on the oldest or newest versions into `since`
or `until` limits. It keeps a bound's existing reason; for a new bound, edit
the reason it writes to say what changed in Qiskit. A rule that fails on
versions between working ones is reported for you to look at. Tests marked
`@pytest.mark.rule("S10")`, and every corpus case for the rules its pattern
expects, are skipped outside those bounds.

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
