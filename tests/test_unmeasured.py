"""P7: a circuit sampled for counts has classical bits no measurement writes."""

from __future__ import annotations

from _helpers import record_and_analyze
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.primitives import StatevectorEstimator, StatevectorSampler
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.quantum_info import SparsePauliOp

from qisdebug.core.model import Finding, Run

SIM = BasicSimulator()


def _p7(run: Run) -> list[Finding]:
    return [f for f in run.findings if f.rule == "P7"]


def _bell(*registers: ClassicalRegister) -> QuantumCircuit:
    """Return a Bell pair on register ``q`` with ``registers`` as its classical bits."""
    qc = QuantumCircuit(QuantumRegister(2, "q"), *registers)
    qc.h(0)
    qc.cx(0, 1)
    return qc


def test_a_sampled_circuit_with_no_measurement_is_a_problem() -> None:
    """Every shot reads zeros; the finding sits on the run and names the bits."""

    def body() -> None:
        StatevectorSampler(seed=1).run([_bell(ClassicalRegister(2, "c"))], shots=20).result()

    [finding] = _p7(record_and_analyze(body))
    assert finding.severity == "problem"
    assert "2 classical bit(s) and no measurement" in finding.message and "`00`" in finding.message


def test_backend_run_counts_the_same() -> None:
    """``backend.run`` returns the same all-zero counts and is checked the same way."""

    def body() -> None:
        SIM.run(_bell(ClassicalRegister(2, "c")), shots=20).result().get_counts()

    assert [f.severity for f in _p7(record_and_analyze(body))] == ["problem"]


def test_a_register_never_measured_into_is_a_warning() -> None:
    """Measurements into one register leave another at zero in every shot."""

    def body() -> None:
        qc = _bell(ClassicalRegister(2, "result"), ClassicalRegister(2, "spare"))
        qc.measure([0, 1], qc.cregs[0])
        StatevectorSampler(seed=1).run([qc], shots=20).result()

    [finding] = _p7(record_and_analyze(body))
    assert finding.severity == "warning"
    assert "`spare` is never measured into" in finding.message and "`result`" in finding.message


def test_measure_all_over_a_register_is_left_to_s2() -> None:
    """The register ``measure_all()`` leaves behind is S2's finding, not a second one."""

    def body() -> None:
        qc = _bell(ClassicalRegister(2, "c"))
        qc.measure_all()
        SIM.run(qc, shots=20).result().get_counts()

    run = record_and_analyze(body)
    assert not _p7(run) and [f.rule for f in run.findings] == ["S2"]


def test_bits_left_over_in_a_measured_register_are_not_reported() -> None:
    """``QuantumCircuit(3, 3)`` measuring two qubits is common and harmless."""

    def body() -> None:
        qc = QuantumCircuit(3, 3)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        SIM.run(qc, shots=20).result().get_counts()

    run = record_and_analyze(body)
    assert not _p7(run) and run.coverage.checks["P7"] == "ok: 1 sampled circuit checked"


def test_estimator_runs_and_circuits_without_bits_are_not_examined() -> None:
    """An Estimator needs no measurement, and a circuit without bits has none to leave unset."""

    def body() -> None:
        StatevectorEstimator().run([(_bell(), SparsePauliOp("ZZ"))]).result()

    run = record_and_analyze(body)
    assert run.coverage.checks["P7"] == "n/a: no sampled circuits in this run"


def test_a_saved_state_is_not_a_sampling_run() -> None:
    """A circuit that saves its state with ``save_statevector`` is simulated for that state."""
    from qiskit_aer import AerSimulator, library

    def body() -> None:
        qc = _bell(ClassicalRegister(2, "c"))
        qc.append(library.SaveStatevector(qc.num_qubits), qc.qubits)
        AerSimulator().run(qc).result().get_statevector()

    assert not _p7(record_and_analyze(body))


def test_a_state_read_from_the_run_is_not_a_sampling_run() -> None:
    """Aer's legacy ``statevector_simulator`` returns the state without a save instruction."""
    from qiskit_aer import Aer
    from qiskit_aer.backends.aerbackend import AerBackend

    def body() -> None:
        backend = Aer.get_backend("statevector_simulator")
        assert isinstance(backend, AerBackend)
        backend.run(_bell(ClassicalRegister(2, "c"))).result().get_statevector()

    assert not _p7(record_and_analyze(body))
