"""``pytest --qisdebug``: record each test's Qiskit activity and link failures to findings.

With the option set, every test's call phase is recorded into its own run
file, named after the test id. When a test fails, its run is analysed at
once and the report gains a ``qisdebug`` section with the run file and its
problem findings. The other runs are analysed when the test session
finishes, and the terminal summary lists every run with problems.

Analysis happens in the pytest process, after each recording has ended;
nothing is analysed while a test runs. A test that starts and ends its own
session (or a ``QISDEBUG=1`` session already recording) is left alone.
"""

from __future__ import annotations

import re
from collections.abc import Generator
from pathlib import Path

import pytest

from .core import analyzer, session
from .core.config import Config
from .core.model import Run

RUN_KEY = pytest.StashKey[Path]()
NAME_LENGTH = 80


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add ``--qisdebug`` and ``--qisdebug-dir``."""
    group = parser.getgroup("qisdebug")
    group.addoption(
        "--qisdebug",
        action="store_true",
        default=False,
        help="record each test with qisdebug and show findings for failing tests",
    )
    group.addoption(
        "--qisdebug-dir",
        default=None,
        help="directory for the run files (default: QISDEBUG_DIR or .qisdebug/runs)",
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register the recorder when ``--qisdebug`` is given."""
    if config.getoption("qisdebug"):
        directory = config.getoption("qisdebug_dir")
        run_dir = Path(directory) if directory else Config.from_env().run_dir
        config.pluginmanager.register(TestRecorder(run_dir.resolve()), "qisdebug-recorder")


def _run_name(nodeid: str) -> str:
    """Return a file-name-safe version of a test id."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", nodeid).strip("_")[:NAME_LENGTH] or "test"


def _problem_lines(run: Run) -> list[str]:
    return [
        f"{f.id} {f.rule} {f.at.file}:{f.at.line}: {f.message}" if f.at else f"{f.id}: {f.message}"
        for f in run.findings
        if f.severity == "problem"
    ]


class TestRecorder:
    """The hooks that record one run per test and report on them."""

    __test__ = False

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.pending: list[tuple[str, Path]] = []
        self.with_problems: list[tuple[str, Path, int]] = []

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_call(self, item: pytest.Item) -> Generator[None, object, object]:
        """Record the test's call phase into a run file of its own."""
        if session.recording():
            return (yield)
        origin = session.Origin(name=_run_name(item.nodeid))
        session.start(run_dir=self.run_dir, origin=origin)
        try:
            return (yield)
        finally:
            path = session.stop("off")
            if path is not None:
                item.stash[RUN_KEY] = path

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(
        self, item: pytest.Item, call: pytest.CallInfo[None]
    ) -> Generator[None, pytest.TestReport, pytest.TestReport]:
        """Add the run file and its problem findings to a failing test's report."""
        report: pytest.TestReport = yield
        path = item.stash.get(RUN_KEY, None)
        if call.when != "call" or path is None:
            return report
        if not report.failed:
            self.pending.append((item.nodeid, path))
            return report
        run = self._analyze(item.nodeid, path)
        lines = [f"run file: {path}"]
        if run.manifest.analysis.state != "done":
            lines.append(f"analysis {run.manifest.analysis.state}: {run.manifest.analysis.error}")
        problems = _problem_lines(run)
        lines.extend(problems or ["no problem findings"])
        report.sections.append(("qisdebug", "\n".join(lines)))
        return report

    def _analyze(self, nodeid: str, path: Path) -> Run:
        run = analyzer.analyze(path)
        problems = sum(f.severity == "problem" for f in run.findings)
        if problems:
            self.with_problems.append((nodeid, path, problems))
        return run

    def pytest_sessionfinish(self) -> None:
        """Analyse the runs of the tests that passed."""
        for nodeid, path in self.pending:
            self._analyze(nodeid, path)
        self.pending.clear()

    def pytest_terminal_summary(self, terminalreporter: pytest.TerminalReporter) -> None:
        """List every recorded test with problem findings."""
        terminalreporter.section("qisdebug")
        terminalreporter.write_line(f"run files: {self.run_dir}")
        if not self.with_problems:
            terminalreporter.write_line("no problem findings")
        for nodeid, path, count in self.with_problems:
            terminalreporter.write_line(f"{nodeid}: {count} problem(s) -> {path}")
