"""The Qiskit adapter: installs the four hook layers for a session.

Layers: ``construction`` (appends, compose, derived circuits), ``transpile``
(pass-manager runs), ``execution`` (backends and primitives) and ``results``
(counts lookups). Each layer that cannot find its patch targets is reported
as not attached, with the missing targets listed in the run's coverage.
"""

from __future__ import annotations

from collections.abc import Callable

from ..core.adapter import InstallReport, Skip
from ..core.budget import Budget
from ..core.checks import CheckContext, CheckResult
from ..core.config import Config
from ..core.recorder import Recorder
from ..core.source import SourceLocator
from . import checks, hooks, shadow
from .compat import distribution_version, resolve
from .hooks import construction, execution, results, transpile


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
        """Return the Qiskit-specific checks (R7, R9)."""
        return list(checks.CHECKS)

    def extras(self) -> dict[str, str]:
        """Return versions of optional Qiskit packages that are installed."""
        found = {}
        for name in ("qiskit-aer", "qiskit-ibm-runtime"):
            version = distribution_version(name)
            if version is not None:
                found[name] = version
        return found
