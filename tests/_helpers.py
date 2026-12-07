"""Helpers for recording code in-process or in a child process and loading the run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

import qisdebug
from qisdebug.core.model import Op, Program, Run

if TYPE_CHECKING:
    from qiskit import QuantumCircuit


def record_path(body: Callable[[], object]) -> Path:
    """Start a session, call ``body``, end the session and return the run file's path."""
    qisdebug.start()
    try:
        body()
    finally:
        path = qisdebug.end()
    assert path is not None
    return Path(path)


def record(body: Callable[[], object]) -> Run:
    """Record ``body`` in-process and return the loaded run."""
    return qisdebug.load_run(record_path(body))


def record_and_analyze(body: Callable[[], object]) -> Run:
    """Record ``body`` in-process, then analyse the run file and return the analysed run."""
    from qisdebug.core import analyzer

    return analyzer.analyze(record_path(body))


def rules(run: Run) -> list[tuple[str, str]]:
    """Return ``(rule, severity)`` for every finding in ``run``."""
    return [(f.rule, f.severity) for f in run.findings]


def run_python(code: str, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    """Run ``python -c code args`` with exactly ``env`` and return the finished process."""
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def clean_environment(**extra: str) -> dict[str, str]:
    """Return the current environment without QISDEBUG variables, plus ``extra``."""
    environment = {k: v for k, v in os.environ.items() if not k.startswith("QISDEBUG")}
    environment.update(extra)
    return environment


def run_cli(
    arguments: list[str], cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Run ``qisdebug <arguments>`` as a child process."""
    return subprocess.run(
        [sys.executable, "-m", "qisdebug.cli", *arguments],
        cwd=cwd,
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


CorpusRecorder = Callable[[Path, str], subprocess.CompletedProcess[str]]


def pattern_rules(directory: Path) -> list[str]:
    """Return every rule a corpus pattern expects to report, on any of its scripts."""
    expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
    return sorted(
        {
            want["rule"]
            for role in ("buggy", "fixed", "script")
            for want in expected.get(role, {}).get("expect", [])
        }
    )


def corpus_case(directory: Path, *fields: str) -> Any:
    """Keep all assertions for one corpus directory on the same pytest worker.

    The case is marked with the rules its pattern expects, so it is skipped
    where those rules are bounded out.
    """
    return pytest.param(
        directory, *fields,
        id="-".join((directory.name, *fields)),
        marks=[
            pytest.mark.xdist_group(f"corpus-{directory.name}"),
            pytest.mark.rule(*pattern_rules(directory)),
        ],
    )


def run_summary(stdout: str) -> dict[str, Any]:
    """Pull the recording summary out of the CLI's JSON output."""
    return json.loads(stdout[stdout.index('{\n  "run"') :])


def run_pattern(directory: Path, script: str, run_dir: Path) -> subprocess.CompletedProcess[str]:
    """Run a corpus script with ``qisdebug run --json`` as its ``expected.json`` describes.

    A pattern with a ``baseline`` script records that first, and the script
    is then compared with it (``--baseline-run``).
    """
    expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
    compare: list[str] = []
    if "baseline" in expected:
        recorded = run_cli(
            ["run", "--json", "--dir", str(run_dir / "baseline"), expected["baseline"]],
            cwd=directory,
        )
        assert recorded.returncode == 0, recorded.stderr
        summary = run_summary(recorded.stdout)
        compare = ["--baseline-run", str(summary["run"])]
    return run_cli(
        ["run", "--json", "--dir", str(run_dir), *compare, script, *expected.get("argv", [])],
        cwd=directory,
        env=expected.get("env"),
    )


def latest_run(run_dir: Path) -> Run:
    """Load the newest run file in ``run_dir``."""
    files = sorted(run_dir.glob("*.qdrun"), key=lambda p: p.stat().st_mtime)
    assert files, f"no run file in {run_dir}"
    return qisdebug.load_run(files[-1])


def program_named(run: Run, name: str) -> Program:
    """Return the only program in ``run`` with ``name``."""
    found = [p for p in run.programs if p.name == name]
    assert len(found) == 1, [p.name for p in run.programs]
    return found[0]


def ops_of(run: Run, program: Program) -> list[Op]:
    """Return ``program``'s ops in order."""
    return sorted((o for o in run.ops if o.program == program.id), key=lambda o: o.index)


CORPUS = Path(__file__).resolve().parent.parent / "bench" / "patterns"


def record_script(script: str, cwd: Path, run_dir: Path, *args: str) -> Path:
    """Record ``script`` with ``qisdebug run --json`` and return the run file's path."""
    result = run_cli(["run", "--json", "--dir", str(run_dir), script, *args], cwd=cwd)
    assert result.returncode == 0, result.stderr
    return Path(run_summary(result.stdout)["run"])


def unanalysed_copy(run_path: Path, destination: Path) -> Path:
    """Write ``run_path`` to ``destination`` as if no one had analysed it yet; return it."""
    from qisdebug.core import runfile
    from qisdebug.core.redact import Redactor

    run = runfile.read(run_path)
    pending = run.manifest.analysis.model_copy(update={"state": "pending"})
    blank = run.model_copy(
        update={
            "findings": [],
            "coverage": run.coverage.model_copy(update={"checks": {}}),
            "manifest": run.manifest.model_copy(update={"analysis": pending}),
        }
    )
    return runfile.write(blank, destination, Redactor())


def chain(refactor: bool = False, swap: bool = False, angle: float = 0.7) -> Callable[[], None]:
    """Return a body running a 3-qubit circuit named ``chain``; each flag edits one part of it.

    ``refactor`` writes the first CX as H, CZ, H (same behaviour), ``swap``
    swaps the second CX's control and target, and ``angle`` is the RY angle.
    """
    from qiskit import QuantumCircuit
    from qiskit.providers.basic_provider import BasicSimulator

    def body() -> None:
        qc = QuantumCircuit(3, 3, name="chain")
        qc.h(0)
        if refactor:
            qc.h(1)
            qc.cz(0, 1)
            qc.h(1)
        else:
            qc.cx(0, 1)
        qc.ry(angle, 2)
        if swap:
            qc.cx(2, 1)
        else:
            qc.cx(1, 2)
        qc.measure(range(3), range(3))
        BasicSimulator().run(qc, shots=500, seed_simulator=3).result()

    return body


def drop_cx() -> Any:
    """Return a transpiler pass that (wrongly) removes every CX."""
    from qiskit.circuit.library import CXGate
    from qiskit.transpiler import TransformationPass

    class DropCX(TransformationPass):  # pylint: disable=too-few-public-methods
        # A transpiler pass has one public method by design: run.
        """Remove every CX (wrongly)."""

        def run(self, dag: Any) -> Any:
            """Remove the CX nodes."""
            for node in list(dag.op_nodes()):
                if isinstance(node.op, CXGate):
                    dag.remove_op_node(node)
            return dag

    return DropCX()


def two_registers() -> QuantumCircuit:
    """Return |q1 q0> = |01> measured into ``a`` (q0) and ``b`` (q1 q0): q0 lands in two clbits."""
    from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister

    a, b = ClassicalRegister(1, "a"), ClassicalRegister(2, "b")
    qc = QuantumCircuit(QuantumRegister(2), a, b, name="registers")
    qc.x(0)
    qc.measure(0, a[0])
    qc.measure([0, 1], [b[0], b[1]])
    return qc
