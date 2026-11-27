"""The shadow simulator and the analysis budget."""

from __future__ import annotations

import time

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit import Parameter

from qisdebug.core.adapter import Skip
from qisdebug.core.budget import Budget
from qisdebug.core.config import Config
from qisdebug.qiskit import convert, shadow


def _b64(qc: QuantumCircuit) -> str:
    data = convert.qpy_b64(qc)
    assert data is not None
    return data


def test_keys_follow_qiskit_counts_layout() -> None:
    """Keys are per register, last register first, bit 0 rightmost, as Qiskit's counts."""
    qc = QuantumCircuit(QuantumRegister(2), ClassicalRegister(1, "a"), ClassicalRegister(1, "b"))
    qc.x(0)
    qc.measure(0, 0)
    qc.measure(1, 1)
    assert shadow.exact_distribution(_b64(qc), None, Budget(Config())) == {"0 1": 1.0}


def test_idle_wires_are_not_simulated() -> None:
    """A 40-qubit circuit touching two qubits fits a tiny budget."""
    qc = QuantumCircuit(40, 2)
    qc.h(0)
    qc.cx(0, 39)
    qc.measure([0, 39], [0, 1])
    result = shadow.exact_distribution(_b64(qc), None, Budget(Config(max_sim_memory=1024)))
    assert isinstance(result, dict) and set(result) == {"00", "11"}
    assert abs(result["00"] - 0.5) < 1e-12 and abs(result["11"] - 0.5) < 1e-12


def test_dynamic_and_too_large_circuits_are_skipped() -> None:
    """Mid-circuit measurement is dynamic; a circuit over the budget says how much it needed."""
    dynamic = QuantumCircuit(1, 2)
    dynamic.measure(0, 0)
    dynamic.x(0)
    dynamic.measure(0, 1)
    skipped = shadow.exact_distribution(_b64(dynamic), None, Budget(Config()))
    assert isinstance(skipped, Skip) and "dynamic" in skipped.reason

    wide = QuantumCircuit(30, 1)
    wide.h(range(30))
    wide.measure(0, 0)
    large = shadow.exact_distribution(_b64(wide), None, Budget(Config(max_sim_memory=2**20)))
    assert isinstance(large, Skip) and "too large" in large.reason and "GB" in large.reason


def test_parameter_bindings_are_averaged() -> None:
    """A sampler PUB with two bindings averages their distributions."""
    theta = Parameter("theta")
    qc = QuantumCircuit(1, 1)
    qc.ry(theta, 0)
    qc.measure(0, 0)
    result = shadow.exact_distribution(_b64(qc), [[0.0], [3.141592653589793]], Budget(Config()))
    assert (
        isinstance(result, dict) and abs(result["0"] - 0.5) < 1e-9 and abs(result["1"] - 0.5) < 1e-9
    )


def test_budget_uses_config_override_and_reports_timeout() -> None:
    """max_sim_memory overrides the default cap; a zero-length timeout has expired."""
    assert Budget(Config(max_sim_memory=123)).max_bytes == 123
    assert Budget(Config(), memory=4096).max_bytes == 1024
    budget = Budget(Config(analysis_timeout=1e-6))
    time.sleep(0.01)
    assert budget.expired()
    assert not Budget(Config()).expired()
