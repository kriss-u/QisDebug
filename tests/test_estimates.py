"""P10: an ideal Estimator's values against the exact ones."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest
from _helpers import record, record_and_analyze
from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.primitives import BackendEstimatorV2, StatevectorEstimator
from qiskit.quantum_info import SparsePauliOp, Statevector

from qisdebug.core.budget import Budget
from qisdebug.core.config import Config
from qisdebug.core.model import Finding, Run
from qisdebug.qiskit import convert, estimates, shadow

aer = pytest.importorskip("qiskit_aer")
aer_primitives = pytest.importorskip("qiskit_aer.primitives")


def _found(run: Run) -> list[Finding]:
    """Return ``run``'s P10 findings."""
    return [f for f in run.findings if f.rule == "P10"]


def _swept() -> QuantumCircuit:
    """Return RY(phi) on qubit 0 controlling RY(theta) on qubit 1."""
    qc = QuantumCircuit(2)
    qc.ry(Parameter("phi"), 0)
    qc.cry(Parameter("theta"), 0, 1)
    return qc


def _layered() -> tuple[QuantumCircuit, SparsePauliOp]:
    """Return an entangled 3-qubit circuit with two parameters, and a Hamiltonian on it."""
    a, b = Parameter("a"), Parameter("b")
    qc = QuantumCircuit(3)
    qc.ry(a, 0)
    qc.cx(0, 1)
    qc.rx(b, 1)
    qc.cx(1, 2)
    return qc, SparsePauliOp(["ZZI", "IXX", "IYI", "III"], np.array([1.0, -0.5, 0.25, 2.0]))


def test_aer_ignoring_a_swept_controlled_angle_is_a_problem() -> None:
    """The finding counts the wrong values and names Aer's fault."""

    def body() -> None:
        values = [[math.pi, 0.0], [math.pi, math.pi]]
        aer_primitives.EstimatorV2().run([(_swept(), SparsePauliOp("ZI"), values)]).result()

    (finding,) = _found(record_and_analyze(body))
    assert finding.severity == "problem"
    assert finding.evidence["wrong"] == 1 and finding.evidence["checked"] == 2
    assert "1 where the circuit gives -1 (value 2)" in finding.message
    assert "#2323" in finding.next_step


@pytest.mark.parametrize("precision", [0.0, 0.05])
@pytest.mark.parametrize(
    "make",
    [
        lambda: StatevectorEstimator(seed=11),
        lambda: aer_primitives.EstimatorV2(options={"run_options": {"seed_simulator": 11}}),
        lambda: BackendEstimatorV2(
            backend=aer.AerSimulator(), options={"seed_simulator": 11}
        ),
    ],
)
def test_right_values_are_quiet_whatever_the_estimator(make: Any, precision: float) -> None:
    """Exact, noisy-by-request and sampled values all pass, over a broadcast grid."""
    if precision == 0.0:
        precision = 0.02 if isinstance(make(), BackendEstimatorV2) else 0.0

    def body() -> None:
        qc, hamiltonian = _layered()
        grid = np.random.default_rng(3).uniform(0, 6, size=(5, 1, 2))
        observables = [hamiltonian, SparsePauliOp("ZII"), SparsePauliOp("IIZ")]
        make().run([(qc, observables, grid)], precision=precision).result()

    run = record_and_analyze(body)
    item = run.executions[0].items[0]
    assert item.bindings_shape == [5, 1] and item.observables_shape == [3]
    assert item.evs is not None and len(item.evs) == 15
    assert not _found(run)
    assert run.coverage.checks["P10"] == "ok: 1 Estimator circuit checked"


def test_a_sampled_value_with_no_reported_error_is_not_a_finding() -> None:
    """Shots that all agree report a standard error of 0 for a value that is only nearly 1."""

    def body() -> None:
        qc = QuantumCircuit(1)
        qc.ry(0.05, 0)
        estimator = BackendEstimatorV2(backend=aer.AerSimulator())
        estimator.run([(qc, SparsePauliOp("Z"))], precision=0.1).result()

    assert not _found(record_and_analyze(body))


def test_broadcast_values_are_matched_to_their_observable() -> None:
    """A single wrong value in a grid is found at its own index."""

    def body() -> None:
        qc, hamiltonian = _layered()
        values = np.array([[0.1, 0.2], [1.0, 2.0], [3.0, 0.4]])
        pub: Any = (qc, [[hamiltonian], [SparsePauliOp("ZII")]], values)
        StatevectorEstimator().run([pub]).result()

    item = record(body).executions[0].items[0]
    assert item.bindings_shape == [3] and item.observables_shape == [2, 1]
    # A private helper: the pairing is what decides which value is called wrong.
    placed = estimates._placed(item)  # pylint: disable=protected-access
    assert placed is not None
    assert [(v.binding, v.observable) for v in placed] == [
        (0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (2, 1),
    ]


@pytest.mark.parametrize("where", ["backend_options", "run_options"])
def test_a_noise_model_skips_the_check(where: str) -> None:
    """Noise given to Aer's Estimator either way makes the run noisy, never wrong."""
    noise = pytest.importorskip("qiskit_aer.noise")

    def body() -> None:
        model = noise.NoiseModel()
        model.add_all_qubit_quantum_error(noise.depolarizing_error(0.3, 1), ["x"])
        qc = QuantumCircuit(1)
        qc.x(0)
        estimator = aer_primitives.EstimatorV2(options={where: {"noise_model": model}})
        estimator.run([(qc, SparsePauliOp("Z"))]).result()

    run = record_and_analyze(body)
    assert not _found(run)
    assert run.coverage.checks["P10"].startswith("skipped: noisy")


def test_a_long_sweep_is_checked_in_part_and_says_so() -> None:
    """More parameter values than the limit are sampled across the sweep, ends included."""

    def body() -> None:
        qc = QuantumCircuit(1)
        qc.ry(Parameter("t"), 0)
        sweep = np.linspace(0, 3, 100)[:, None]
        pub: Any = (qc, SparsePauliOp("Z"), sweep)
        StatevectorEstimator().run([pub]).result()

    status = record_and_analyze(body).coverage.checks["P10"]
    assert status.startswith("ok") and "checked 16 of 100 sets of parameter values" in status


def test_a_measured_circuit_is_left_to_p8() -> None:
    """Measurements change what Aer's Estimator returns; P10 says it skipped them."""

    def body() -> None:
        qc = QuantumCircuit(2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure_all()
        aer_primitives.EstimatorV2().run([(qc, SparsePauliOp("XX"))]).result()

    run = record_and_analyze(body)
    assert not _found(run)
    assert "has measurements" in run.coverage.checks["P10"]


def test_expectation_values_match_qiskit_on_idle_and_active_qubits() -> None:
    """Paulis agree with Statevector, idle qubits included; projectors give probabilities."""
    qc = QuantumCircuit(4)
    qc.h(1)
    qc.t(1)
    qc.cx(1, 3)
    qc.ry(0.7, 3)
    data = convert.qpy_b64(qc)
    assert data is not None
    labels = ["ZIYI", "XIXI", "IZIZ", "IIIX", "YIZI"]
    terms = [{label: 1.0} for label in labels]
    found = shadow.expectation_values(data, None, terms, Budget(Config()))
    assert isinstance(found, list)
    state = Statevector(qc)
    wanted = [float(np.real(state.expectation_value(SparsePauliOp(label)))) for label in labels]
    assert np.allclose([estimate.value for estimate in found], wanted)
    projectors = [{"IIII": 1.0}, {"I0I1": 1.0}, {"II1I": 1.0}]
    projected = shadow.expectation_values(data, None, projectors, Budget(Config()))
    assert isinstance(projected, list)
    assert np.allclose([e.value for e in projected], [1.0, 0.0, 0.5])
