"""S12: an instruction added to a transpiled circuit by a qubit number transpiling moved."""

from __future__ import annotations

from _helpers import record_and_analyze
from qiskit import QuantumCircuit, transpile
from qiskit.providers.fake_provider import GenericBackendV2
from qiskit.providers.basic_provider import BasicSimulator

from qisdebug.core.model import Finding, Run

BACKEND = GenericBackendV2(num_qubits=5, seed=1)
SIM = BasicSimulator()


def _s12(run: Run) -> list[Finding]:
    """Return ``run``'s S12 findings."""
    return [f for f in run.findings if f.rule == "S12"]


def _placed(layout: list[int]) -> QuantumCircuit:
    """Return ``x(0)``, ``cx(0, 1)`` with two classical bits, transpiled onto ``layout``."""
    qc = QuantumCircuit(2, 2)
    qc.x(0)
    qc.cx(0, 1)
    return transpile(qc, BACKEND, initial_layout=layout, seed_transpiler=1)


def _run(qc: QuantumCircuit) -> None:
    """Run ``qc`` on an ideal simulator."""
    SIM.run(qc, shots=10, seed_simulator=1).result()


def test_measuring_an_idle_qubit_by_the_original_number_is_a_problem() -> None:
    """Qubits 0 and 1 moved to 3 and 4; measuring 0 and 1 reads two idle qubits."""

    def body() -> None:
        tqc = _placed([3, 4])
        tqc.measure([0, 1], [0, 1])
        _run(tqc)

    [finding] = _s12(record_and_analyze(body))
    assert finding.severity == "problem"
    assert "moved your circuit's qubit 0 to qubit 3" in finding.message
    assert finding.evidence == {"qubit": 0, "placed": 3, "holder": None}


def test_a_qubit_that_holds_another_of_yours_is_a_warning() -> None:
    """Swapped onto [1, 0]: qubit 0 holds your qubit 1, which may be meant."""

    def body() -> None:
        tqc = _placed([1, 0])
        tqc.measure(0, 0)
        _run(tqc)

    [finding] = _s12(record_and_analyze(body))
    assert finding.severity == "warning" and finding.evidence["holder"] == 1


def test_measure_all_and_the_layouts_own_qubits_are_not_reported() -> None:
    """``measure_all()`` names no qubit, and qubits 3 and 4 are where the layout put yours."""

    def body() -> None:
        tqc = _placed([3, 4])
        tqc.measure_all()
        _run(tqc)
        other = _placed([3, 4])
        other.measure([3, 4], [0, 1])
        _run(other)

    run = record_and_analyze(body)
    assert not _s12(run)
    assert run.coverage.checks["S12"].startswith("ok")


def test_a_layout_that_kept_the_qubits_in_place_is_not_reported() -> None:
    """Transpiling onto [0, 1] moves nothing, so the original numbers are right."""

    def body() -> None:
        tqc = _placed([0, 1])
        tqc.measure([0, 1], [0, 1])
        _run(tqc)

    assert not _s12(record_and_analyze(body))


def test_a_measured_copy_of_the_transpiled_circuit_is_checked() -> None:
    """``copy()`` of the transpiled circuit still ran what was transpiled."""

    def body() -> None:
        tqc = _placed([3, 4]).copy()
        tqc.measure(1, 1)
        _run(tqc)

    assert [f.evidence["qubit"] for f in _s12(record_and_analyze(body))] == [1]
