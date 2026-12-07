"""P8 (measurements in an Estimator circuit) and P9 (noise on gates that never ran)."""

from __future__ import annotations

import pytest
from _helpers import record_and_analyze
from qiskit import QuantumCircuit, transpile
from qiskit.primitives import StatevectorEstimator
from qiskit.quantum_info import SparsePauliOp

from qisdebug.core.model import Finding, Run

aer = pytest.importorskip("qiskit_aer")
noise = pytest.importorskip("qiskit_aer.noise")
primitives = pytest.importorskip("qiskit_aer.primitives")


def _rule(run: Run, rule: str) -> list[Finding]:
    return [f for f in run.findings if f.rule == rule]


def _bell() -> QuantumCircuit:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    return qc


def test_z_observables_on_qubits_measured_last_are_unaffected() -> None:
    """Measuring in Z does not change ``ZZ``, so nothing is reported."""

    def body() -> None:
        qc = _bell()
        qc.measure_all()
        primitives.EstimatorV2().run([(qc, SparsePauliOp("ZZ"))]).result()

    run = record_and_analyze(body)
    assert not _rule(run, "P8") and run.coverage.checks["P8"] == "ok: 1 Estimator run checked"


def test_a_gate_after_a_measurement_is_reported_even_for_z() -> None:
    """A mid-circuit measurement followed by a gate on that qubit changes every observable."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.h(0)
        qc.measure(0, 0)
        qc.h(0)
        primitives.EstimatorV2().run([(qc, SparsePauliOp("Z"))]).result()

    [finding] = _rule(record_and_analyze(body), "P8")
    assert "after their measurement" in finding.message


def test_an_estimator_that_refused_the_circuit_is_not_reported() -> None:
    """``StatevectorEstimator`` raises on measurements, which is loud enough already."""

    def body() -> None:
        qc = _bell()
        qc.measure_all()
        try:
            StatevectorEstimator().run([(qc, SparsePauliOp("XX"))]).result()
        except Exception:  # the refusal is the behaviour under test
            pass

    assert not _rule(record_and_analyze(body), "P8")


def _noisy(*gates: tuple[str, int]) -> object:
    model = noise.NoiseModel()
    for name, size in gates:
        model.add_all_qubit_quantum_error(noise.depolarizing_error(0.1, size), [name])
    return model


def test_two_qubit_noise_on_a_gate_that_never_ran_is_a_warning() -> None:
    """Single-qubit noise applies, but every two-qubit gate that ran is noiseless."""

    def body() -> None:
        simulator = aer.AerSimulator(noise_model=_noisy(("cx", 2), ("sx", 1)), seed_simulator=1)
        qc = _bell()
        qc.measure_all()
        device = transpile(qc, basis_gates=["ecr", "rz", "sx", "x"], seed_transpiler=1)
        simulator.run(device, shots=20).result().get_counts()

    [finding] = _rule(record_and_analyze(body), "P9")
    assert finding.severity == "warning"
    assert "no 2-qubit gate that ran has noise (`ecr`)" in finding.message
    assert "`cx`" in finding.message


def test_noise_on_the_gates_that_ran_is_not_reported() -> None:
    """A noise model on the basis the circuit was transpiled to is what was meant."""

    def body() -> None:
        simulator = aer.AerSimulator(noise_model=_noisy(("ecr", 2), ("sx", 1)), seed_simulator=1)
        qc = _bell()
        qc.measure_all()
        device = transpile(qc, basis_gates=["ecr", "rz", "sx", "x"], seed_transpiler=1)
        simulator.run(device, shots=20).result().get_counts()

    run = record_and_analyze(body)
    assert not _rule(run, "P9") and not _rule(run, "P2")


def test_noise_set_on_an_aer_primitive_is_checked() -> None:
    """Noise given to Aer's Sampler through its backend options reaches the check."""

    def body() -> None:
        sampler = primitives.SamplerV2(
            options={"backend_options": {"noise_model": _noisy(("cx", 2))}}
        )
        qc = _bell()
        qc.measure_all()
        device = transpile(qc, basis_gates=["ecr", "rz", "sx", "x"], seed_transpiler=1)
        sampler.run([device], shots=20).result()

    assert [f.severity for f in _rule(record_and_analyze(body), "P9")] == ["problem"]
