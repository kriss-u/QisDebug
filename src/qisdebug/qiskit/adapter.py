"""The Qiskit adapter: installs the four hook layers for a session.

Layers: ``construction`` (appends, compose, derived circuits), ``transpile``
(pass-manager runs), ``execution`` (backends and primitives) and ``results``
(counts lookups). Each layer that cannot find its patch targets is reported
as not attached, with the missing targets listed in the run's coverage.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from ..core.adapter import Amplitudes, Evolved, InstallReport, Instruction, Skip, Tracked
from ..core.budget import Budget
from ..core.checks import CheckContext, CheckResult
from ..core.config import Config
from ..core.model import Op, SourceLoc
from ..core.recorder import Recorder
from ..core.source import SourceLocator
from . import checks, convert, hooks, shadow, state_checks
from .compat import distribution_version, resolve
from .hooks import construction, execution, results, transpile, uses


class QiskitAdapter:
    """Implements :class:`qisdebug.core.adapter.Adapter` for Qiskit."""

    name = "qiskit"

    def install(self, recorder: Recorder, locator: SourceLocator, config: Config) -> InstallReport:
        """Patch Qiskit and point the hooks at ``recorder``."""
        report = InstallReport()
        circuit_cls = resolve("qiskit.circuit.quantumcircuit", "QuantumCircuit")
        if circuit_cls is None:
            report.hooks["construction"] = False
            report.missing.append("QuantumCircuit")
        else:
            applied, missing = construction.install(circuit_cls)
            report.missing.extend(missing)
            report.hooks["construction"] = applied
            report.hooks["construction.gate_methods"] = (
                applied and construction.reached_by_gate_methods(circuit_cls)
            )

        pass_manager_cls = resolve("qiskit.transpiler.passmanager", "PassManager")
        if pass_manager_cls is None:
            report.hooks["transpile"] = False
            report.missing.append("PassManager")
        else:
            applied, missing = transpile.install(pass_manager_cls)
            report.missing.extend(missing)
            report.hooks["transpile"] = applied

        applied, missing = execution.install(resolve)
        report.missing.extend(missing)
        report.hooks["execution"] = applied

        result_cls = resolve("qiskit.result.result", "Result")
        counts_cls = resolve("qiskit.result.counts", "Counts")
        if result_cls is None or counts_cls is None:
            report.hooks["results"] = False
            report.missing.append("Result/Counts")
        else:
            applied, missing = results.install(result_cls, counts_cls)
            report.missing.extend(missing)
            report.hooks["results"] = applied

        clifford_cls = resolve("qiskit.quantum_info.operators.symplectic.clifford", "Clifford")
        if circuit_cls is None or clifford_cls is None:
            report.hooks["uses"] = False
            report.missing.append("QuantumCircuit/Clifford")
        else:
            applied, missing = uses.install(circuit_cls, clifford_cls)
            report.missing.extend(missing)
            report.hooks["uses"] = applied

        hooks.CONTEXT = hooks.HookContext(recorder=recorder, locator=locator, config=config)
        return report

    def uninstall(self) -> None:
        """Detach the hooks from the session; the core restores the patches."""
        hooks.CONTEXT = None

    def sdk_version(self) -> str | None:
        """Return the installed Qiskit version."""
        return distribution_version("qiskit")

    def exact_distribution(
        self, circuit_b64: str, parameter_values: list[list[float]] | None, budget: Budget
    ) -> dict[str, float] | Skip:
        """Return a recorded circuit's exact outcome distribution, keyed like Qiskit counts."""
        return shadow.exact_distribution(circuit_b64, parameter_values, budget)

    def checks(self) -> list[tuple[str, Callable[[CheckContext], CheckResult]]]:
        """Return the Qiskit-specific checks (S7, S8, S9, P2, P5)."""
        return [*checks.CHECKS, *state_checks.CHECKS]

    def track(self, circuit: object, at: SourceLoc | None) -> Tracked | None:
        """Return the program behind ``circuit``, its length and QPY bytes, while recording."""
        context = hooks.CONTEXT
        data = getattr(circuit, "data", None)
        if context is None or data is None or not hasattr(circuit, "num_qubits"):
            return None
        with hooks.Reentry(), context.recorder.suspended():
            program = context.ensure_program(circuit, at)
            return Tracked(program=program, length=len(data), circuit_b64=convert.qpy_b64(circuit))

    def serialize(self, circuit: object) -> str | None:
        """Return ``circuit`` as base64 QPY, without recording anything it does."""
        context = hooks.CONTEXT
        if context is None:
            return convert.qpy_b64(circuit)
        with hooks.Reentry(), context.recorder.suspended():
            return convert.qpy_b64(circuit)

    def load_circuit_file(self, path: Path) -> str:
        """Read a QPY or OpenQASM file and return its circuit as base64 QPY."""
        return shadow.load_circuit_file(path)

    def circuit_length(self, circuit_b64: str) -> int | Skip:
        """Return how many instructions a recorded circuit holds."""
        return shadow.circuit_length(circuit_b64)

    def prefix_state(self, circuit_b64: str, upto: int | None, budget: Budget) -> Amplitudes | Skip:
        """Return the state after ``upto`` instructions, qubit 0 the lowest bit."""
        return shadow.prefix_state(circuit_b64, upto, budget)

    def evolve(
        self,
        circuit_b64: str,
        start: tuple[int, Amplitudes] | None,
        upto: int,
        budget: Budget,
        still_wanted: Callable[[], bool],
    ) -> Evolved | Skip:
        """Return the state after ``upto`` instructions, stepped from ``start``."""
        return shadow.evolve(circuit_b64, start, upto, budget, still_wanted)

    def prefix_distribution(
        self, circuit_b64: str, upto: int | None, budget: Budget
    ) -> dict[str, float] | Skip:
        """Return the outcome distribution after ``upto`` instructions."""
        return shadow.prefix_distribution(circuit_b64, upto, budget)

    def equivalent(
        self, a_b64: str, b_b64: str, budget: Budget, upto: int | None = None
    ) -> bool | Skip:
        """Return whether ``a`` (its first ``upto`` instructions) and ``b`` agree up to phase."""
        return shadow.equivalent(a_b64, b_b64, budget, upto)

    def rebuild(self, ops: list[Op], num_qubits: int, num_clbits: int) -> str | Skip:
        """Rebuild a circuit from recorded standard-gate ops."""
        return shadow.rebuild(ops, num_qubits, num_clbits)

    def draw(
        self, circuit_b64: str, upto: int | None, dark: bool, start: int = 0, paste: bool = False
    ) -> bytes | Skip:
        """Return Qiskit's matplotlib drawing of instructions ``start`` to ``upto`` as PNG bytes."""
        return shadow.draw(circuit_b64, upto, dark, start, paste)

    def instructions(self, circuit_b64: str) -> list[Instruction] | Skip:
        """Return a recorded circuit's instructions, read back from its QPY bytes."""
        return shadow.instructions(circuit_b64)

    def draw_text(self, circuit_b64: str, upto: int | None) -> str | Skip:
        """Return Qiskit's text drawing of a prefix, unfolded."""
        return shadow.draw_text(circuit_b64, upto)

    def extras(self) -> dict[str, str]:
        """Return versions of optional Qiskit packages that are installed."""
        found = {}
        for name in ("qiskit-aer", "qiskit-ibm-runtime"):
            version = distribution_version(name)
            if version is not None:
                found[name] = version
        return found
