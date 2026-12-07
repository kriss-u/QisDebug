"""S6 on Sampler and Estimator PUBs: parameter values given as a list bind in sorted order."""

from __future__ import annotations

import numpy as np
from _helpers import record_and_analyze
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter, ParameterVector
from qiskit.primitives import StatevectorEstimator, StatevectorSampler
from qiskit.primitives.containers.bindings_array import BindingsArray
from qiskit.primitives.containers.sampler_pub import SamplerPubLike
from qiskit.quantum_info import SparsePauliOp

from qisdebug.core.model import Finding, Run


def _s6(run: Run) -> list[Finding]:
    """Return ``run``'s S6 findings."""
    return [f for f in run.findings if f.rule == "S6"]


def _rotation() -> QuantumCircuit:
    """Return ``ry(theta)`` then ``rz(phi)``, measured, with theta created first."""
    theta, phi = Parameter("theta"), Parameter("phi")
    qc = QuantumCircuit(1)
    qc.ry(theta, 0)
    qc.rz(phi, 0)
    qc.measure_all()
    return qc


def _sample(pub: SamplerPubLike) -> None:
    """Run one PUB on the Sampler."""
    StatevectorSampler(seed=1).run([pub], shots=10).result()


def _listed(qc: QuantumCircuit, values: list[float] | BindingsArray) -> SamplerPubLike:
    """Return a PUB whose values are a plain list (the form S6 is about) or a ``BindingsArray``.

    Qiskit's ``BindingsArrayLike`` alias names only mappings, though
    ``BindingsArray.coerce`` accepts both, binding a list by position.
    """
    return (qc, values)  # pyright: ignore[reportReturnType]


def test_a_sampler_pub_list_out_of_creation_order_is_a_warning() -> None:
    """``[pi, 0]`` meant for (theta, phi) binds phi = pi; the finding names both orders."""

    def body() -> None:
        qc = _rotation()
        _sample(_listed(qc, [np.pi, 0.0]))

    run = record_and_analyze(body)
    [finding] = _s6(run)
    assert finding.severity == "warning"
    assert finding.message.startswith("this Sampler PUB gives its parameter values as a list")
    assert finding.evidence == {
        "binding_order": ["phi", "theta"],
        "creation_order": ["theta", "phi"],
    }


def test_an_estimator_pub_is_checked_the_same_way() -> None:
    """The values are the PUB's third entry, after the observable."""

    def body() -> None:
        qc = _rotation()
        bare = qc.remove_final_measurements(inplace=False)
        assert bare is not None
        pub = (bare, SparsePauliOp("Z"), [np.pi, 0.0])
        # Qiskit's EstimatorPubLike, like SamplerPubLike, names only mapping values.
        StatevectorEstimator().run([pub]).result()  # pyright: ignore[reportArgumentType]

    [finding] = _s6(record_and_analyze(body))
    assert finding.message.startswith("this Estimator PUB")


def test_named_values_are_not_reported() -> None:
    """A dict or a ``BindingsArray`` names each parameter, whatever the order."""

    def body() -> None:
        qc = _rotation()
        theta, phi = sorted(qc.parameters, key=lambda p: p.name, reverse=True)
        _sample((qc, {theta: np.pi, phi: 0.0}))
        _sample(_listed(qc, BindingsArray({(theta, phi): [np.pi, 0.0]})))

    assert not _s6(record_and_analyze(body))


def test_values_in_creation_order_are_not_reported() -> None:
    """A ``ParameterVector`` sorts by index, so its creation order is its binding order."""

    def body() -> None:
        angles = ParameterVector("a", 3)
        qc = QuantumCircuit(1)
        for angle in angles:
            qc.rx(angle, 0)
        qc.measure_all()
        _sample(_listed(qc, [0.1, 0.2, 0.3]))

    run = record_and_analyze(body)
    assert not _s6(run) and run.coverage.checks["S6"] == "ok: 1 positional binding checked"


def test_a_sweep_on_one_line_is_reported_once() -> None:
    """Every PUB of a loop over the same line is one finding."""

    def body() -> None:
        qc = _rotation()
        for angle in (0.0, 1.0, 2.0):
            _sample(_listed(qc, [angle, 0.0]))

    assert len(_s6(record_and_analyze(body))) == 1


def test_a_transpiled_circuit_keeps_its_source_creation_order() -> None:
    """The creation order comes from the circuit as built, before the transpile."""

    def body() -> None:
        qc = _rotation()
        isa = transpile(qc, basis_gates=["ry", "rz", "measure"])
        _sample(_listed(isa, [np.pi, 0.0]))

    assert len(_s6(record_and_analyze(body))) == 1
