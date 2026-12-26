"""The Qiskit adapter: installs the hook layers for a session.

Layers: ``construction`` (appends, compose, derived circuits), ``transpile``
(pass-manager runs), ``execution`` (backends and primitives), ``results``
(counts lookups), ``uses`` (circuits handed to ``Statevector`` and the like),
``operators`` (Pauli phases that may be lost, values given to an operator as
a list), ``exports`` (circuits written as QPY or OpenQASM 3) and ``objects``
(comparisons of quantum objects and renamed standard gates). Each layer that cannot
find its patch targets is reported as not attached, with the missing
targets listed in the run's coverage.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from functools import cache
from pathlib import Path
from types import ModuleType
from typing import Any

from ..core.adapter import (
    Amplitudes, Evolved, InstallReport, Instruction, PartialMeasurement, Skip, Tracked,
)
from ..core.budget import Budget
from ..core.checks import CheckContext, CheckResult
from ..core.compat import Bounds
from ..core.config import Config
from ..core.model import ComparedKind, Op, SourceLoc
from ..core.recorder import Recorder
from ..core.source import SourceLocator
from . import (
    ancillas, checks, conditions, convert, estimates, hooks, names, shadow, state_checks,
)
from .compat import distribution_version, resolve, when_imported
from .hooks import construction, execution, exports, objects, operators, results, transpile, uses

BOUNDS_FILE = "bounds.json"


def _attach(
    report: InstallReport,
    layer: str,
    absent: str,
    install: Callable[..., tuple[bool, list[str]]],
    *classes: Any,
) -> None:
    """Install one hook layer on ``classes``, or mark it missing when any of them is absent."""
    if any(cls is None for cls in classes):
        report.hooks[layer] = False
        report.missing.append(absent)
        return
    applied, missing = install(*classes)
    report.missing.extend(missing)
    report.hooks[layer] = applied


def _install_objects(
    operator_cls: Any, statevector_cls: Any, sparse_cls: Any, instruction_cls: Any
) -> tuple[bool, list[str]]:
    """Install the ``objects`` hooks: comparisons of quantum objects and renamed standard gates."""
    from qiskit.circuit.library import get_standard_gate_name_mapping

    gates = get_standard_gate_name_mapping().values()
    standard = frozenset(getattr(gate, "base_class", type(gate)) for gate in gates)
    compared: dict[ComparedKind, Any] = {
        "Operator": operator_cls,
        "Statevector": statevector_cls,
        "SparsePauliOp": sparse_cls,
    }
    return objects.install(compared, instruction_cls, standard)


class QiskitRecording:
    """Implements :class:`qisdebug.core.adapter.Recording`: hooks and live Qiskit circuits."""

    def __init__(self) -> None:
        """Start with nothing installed."""
        self._stop_watching: Callable[[], None] | None = None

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

        _attach(
            report,
            "transpile",
            "PassManager",
            transpile.install,
            resolve("qiskit.transpiler.passmanager", "PassManager"),
        )

        applied, missing = execution.install(resolve)
        report.missing.extend(missing)
        report.hooks["execution"] = applied

        runtime = sys.modules.get(execution.RUNTIME_MODULE)
        if runtime is None:
            self._stop_watching = when_imported(
                execution.RUNTIME_MODULE, lambda module: _attach_runtime(recorder, module)
            )
        else:
            applied, missing = execution.install_runtime(runtime)
            report.missing.extend(missing)
            report.hooks["execution.ibm_runtime"] = applied

        result_cls = resolve("qiskit.result.result", "Result")
        counts_cls = resolve("qiskit.result.counts", "Counts")
        if result_cls is None or counts_cls is None:
            report.hooks["results"] = False
            report.missing.append("Result/Counts")
        else:
            applied, missing = results.install(
                result_cls,
                counts_cls,
                resolve("qiskit.primitives.containers.bit_array", "BitArray"),
                resolve("qiskit.primitives.containers.sampler_pub_result", "SamplerPubResult"),
            )
            report.missing.extend(missing)
            report.hooks["results"] = applied

        _attach(
            report,
            "uses",
            "QuantumCircuit/Clifford",
            uses.install,
            circuit_cls,
            resolve("qiskit.quantum_info.operators.symplectic.clifford", "Clifford"),
        )
        _attach(
            report,
            "operators",
            "Pauli/SparsePauliOp",
            operators.install,
            resolve("qiskit.quantum_info.operators.symplectic.pauli", "Pauli"),
            resolve("qiskit.quantum_info.operators.symplectic.sparse_pauli_op", "SparsePauliOp"),
        )
        applied, missing = exports.install()
        report.missing.extend(missing)
        report.hooks["exports"] = applied

        _attach(
            report,
            "objects",
            "Operator/Statevector/SparsePauliOp/Instruction",
            _install_objects,
            resolve("qiskit.quantum_info.operators.operator", "Operator"),
            resolve("qiskit.quantum_info.states.statevector", "Statevector"),
            resolve("qiskit.quantum_info.operators.symplectic.sparse_pauli_op", "SparsePauliOp"),
            resolve("qiskit.circuit.instruction", "Instruction"),
        )

        hooks.CONTEXT = hooks.HookContext(recorder=recorder, locator=locator, config=config)
        return report

    def uninstall(self) -> None:
        """Detach the hooks from the session; the core restores the patches."""
        if self._stop_watching is not None:
            self._stop_watching()
            self._stop_watching = None
        hooks.CONTEXT = None

    def sdk_version(self) -> str | None:
        """Return the installed Qiskit version."""
        return distribution_version("qiskit")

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

    def extras(self) -> dict[str, str]:
        """Return versions of optional Qiskit packages that are installed."""
        found = {}
        for name in ("qiskit-aer", "qiskit-ibm-runtime"):
            version = distribution_version(name)
            if version is not None:
                found[name] = version
        return found


class QiskitAdapter(QiskitRecording):
    """Implements :class:`qisdebug.core.adapter.Adapter` for Qiskit."""

    name = "qiskit"
    sdk_package = "qiskit"

    def bounds(self) -> Bounds:
        """Return the Qiskit versions each bounded check works on, from ``bounds.json``."""
        return _bounds()

    def exact_distribution(
        self, circuit_b64: str, parameter_values: list[list[float]] | None, budget: Budget
    ) -> dict[str, float] | Skip:
        """Return a recorded circuit's exact outcome distribution, keyed like Qiskit counts."""
        return shadow.exact_distribution(circuit_b64, parameter_values, budget)

    def bound_as(self, circuit_b64: str, values: dict[str, float], ran_b64: str) -> str | Skip:
        """Return a transpile's input with the parameters that were bound in ``ran_b64`` bound."""
        return shadow.bound_as(circuit_b64, values, ran_b64)

    def checks(self) -> list[tuple[str, Callable[[CheckContext], CheckResult]]]:
        """Return the Qiskit-specific checks (S7-S11, S14, S16, P2, P5, P10)."""
        return [
            *checks.CHECKS,
            *state_checks.CHECKS,
            *ancillas.CHECKS,
            *names.CHECKS,
            *conditions.CHECKS,
            *estimates.CHECKS,
        ]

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

    def partial_measurement(
        self, circuit_b64: str, upto: int, budget: Budget, top_k: int
    ) -> PartialMeasurement | Skip | None:
        """Return ideal conditional states of the unmeasured wires."""
        return shadow.partial_measurement(circuit_b64, upto, budget, top_k)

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


@cache
def _bounds() -> Bounds:
    """Read the bounds shipped next to this module once."""
    return Bounds.load(Path(__file__).with_name(BOUNDS_FILE))


def _attach_runtime(recorder: Recorder, module: ModuleType) -> None:
    """Patch the IBM Runtime primitives once the user's program imports them."""
    try:
        applied, missing = execution.install_runtime(module)
    except Exception as error:  # a changed runtime package is a coverage gap, not a crash
        recorder.hook_error("execution", error)
        applied, missing = False, [f"{execution.RUNTIME_MODULE} primitives"]
    recorder.add_hooks({"execution.ibm_runtime": applied}, missing)
