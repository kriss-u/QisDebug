"""Execution hook: backends and primitives are recorded, and the job is never changed."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from qiskit import QuantumCircuit, qpy, transpile
from qiskit.circuit import Parameter
from qiskit.primitives import StatevectorEstimator, StatevectorSampler
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.providers.fake_provider import GenericBackendV2
from qiskit.quantum_info import SparsePauliOp

from _helpers import program_named, record

from qisdebug.qiskit.convert import circuit_from_b64


def _bell(name: str = "bell") -> QuantumCircuit:
    qc = QuantumCircuit(2, 2, name=name)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure([0, 1], [0, 1])
    return qc


def test_backend_run_records_counts_per_register_and_the_executed_version() -> None:
    """BasicSimulator.run records options, the program version, counts and an ideal flag."""

    def body() -> None:
        qc = _bell()
        BasicSimulator().run(qc, shots=100, seed_simulator=5).result().get_counts()

    run = record(body)
    (execution,) = run.executions
    (item,) = execution.items
    program = program_named(run, "bell")
    assert execution.kind == "backend" and execution.backend.ideal and not execution.backend.noisy
    assert execution.options["shots"] == 100 and execution.options["seed_simulator"] == 5
    assert item.program == program.id and item.version == 4
    assert item.counts is not None and sum(item.counts.values()) == 100
    assert item.counts_by_register == {"c": item.counts}
    assert execution.success is True and execution.duration is not None


def test_the_backend_receives_the_users_circuit_unchanged() -> None:
    """Recording never inserts instructions: the executed circuit's bytes equal the user's."""
    seen: list[str] = []
    original = BasicSimulator.run

    def spy(self: BasicSimulator, run_input: QuantumCircuit, **options: object) -> object:
        seen.append(repr(run_input.data))
        return original(self, run_input, **options)

    qc = _bell()
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(BasicSimulator, "run", spy)
        run = record(lambda: BasicSimulator().run(qc, shots=10, seed_simulator=1).result())
    assert seen == [repr(qc.data)]
    item = run.executions[0].items[0]
    assert item.circuit_b64 is not None
    assert circuit_from_b64(item.circuit_b64) == qc


def test_nested_backend_runs_are_recorded_once_as_the_outer_device() -> None:
    """GenericBackendV2.run delegates to a simulator; only the device call is recorded."""
    device = GenericBackendV2(2, coupling_map=[[0, 1], [1, 0]], seed=2)
    run = record(
        lambda: device.run(
            transpile(_bell(), device, seed_transpiler=1), shots=50, seed_simulator=1
        ).result()
    )
    assert len(run.executions) == 1
    backend = run.executions[0].backend
    assert (
        backend.cls.endswith("GenericBackendV2")
        and backend.target is not None
        and backend.target.coupling
    )


def test_sampler_records_pubs_with_parameters_and_register_counts() -> None:
    """StatevectorSampler pubs are recorded with parameter values and per-register counts."""
    theta = Parameter("theta")

    def body() -> None:
        qc = QuantumCircuit(1, 1, name="param")
        qc.ry(theta, 0)
        qc.measure(0, 0)
        StatevectorSampler(seed=3).run([(qc, {theta: np.array([0.0, 3.14159])})], shots=64).result()

    run = record(body)
    (execution,) = run.executions
    (item,) = execution.items
    assert execution.kind == "sampler" and execution.backend.ideal
    assert item.parameter_values == [[0.0], [3.14159]]
    assert (
        item.shots == 64 and item.counts_by_register is not None and "c" in item.counts_by_register
    )


def test_estimator_records_observables_and_expectation_values() -> None:
    """StatevectorEstimator pubs record observables, evs and stds."""

    def body() -> None:
        qc = QuantumCircuit(1, name="flip")
        qc.x(0)
        StatevectorEstimator().run([(qc, SparsePauliOp("Z"))]).result()

    run = record(body)
    item = run.executions[0].items[0]
    assert run.executions[0].kind == "estimator"
    assert item.observables == [{"Z": 1.0}]
    assert item.evs == [-1.0] and item.stds is not None


def test_failed_result_is_recorded_and_reraised() -> None:
    """An exception from job.result() reaches the user and is noted on the execution."""

    def raise_backend_error() -> object:
        raise RuntimeError("backend exploded")

    def failing_run(
        self: BasicSimulator, run_input: QuantumCircuit, **options: object
    ) -> SimpleNamespace:
        del self, run_input, options
        return SimpleNamespace(result=raise_backend_error)

    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(BasicSimulator, "run", failing_run)
        holder: list[object] = []

        def body() -> None:
            job = BasicSimulator().run(_bell("fails"), shots=10)
            with pytest.raises(RuntimeError, match="backend exploded"):
                job.result()
            holder.append(job)

        run = record(body)
    (execution,) = run.executions
    assert (
        execution.success is False
        and execution.error is not None
        and "backend exploded" in execution.error
    )


def test_qpy_round_trip_matches_qiskit() -> None:
    """The QPY bytes stored for an executed circuit load back to an equal circuit."""
    qc = _bell("roundtrip")
    run = record(lambda: BasicSimulator().run(qc, shots=1, seed_simulator=1).result())
    data = run.executions[0].items[0].circuit_b64
    assert data is not None and circuit_from_b64(data) == qc
    assert qpy.QPY_VERSION >= 10


def test_a_noise_model_passed_to_run_makes_the_run_noisy() -> None:
    """``AerSimulator().run(qc, noise_model=...)`` is not an ideal run, so P3 and P4 skip it."""
    aer = pytest.importorskip("qiskit_aer")
    noise = pytest.importorskip("qiskit_aer.noise")

    def body() -> None:
        model = noise.NoiseModel()
        model.add_all_qubit_quantum_error(noise.depolarizing_error(0.2, 1), ["h"])
        aer.AerSimulator().run(_bell(), shots=50, noise_model=model).result().get_counts()

    (execution,) = record(body).executions
    assert execution.backend.noisy and not execution.backend.ideal
