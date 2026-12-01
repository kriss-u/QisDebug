"""The shadow simulator and the analysis budget."""

from __future__ import annotations

import time
from types import SimpleNamespace

import numpy as np
import pytest
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit import Parameter

from _helpers import two_registers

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


def test_a_qubit_measured_into_two_clbits_gives_both_its_value() -> None:
    """Measuring q0 into a[0] and b[0] puts its value in both, instead of failing."""
    qc = two_registers()
    assert shadow.exact_distribution(_b64(qc), None, Budget(Config())) == {"01 1": 1.0}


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



def test_resets_before_any_gate_are_simulated_exactly() -> None:
    """Resetting qubits nothing has touched does nothing (Bugs4Q 25 resets every qubit first).

    A reset after a gate on the same qubit is still dynamic.
    """
    budget = Budget(Config())
    fresh = QuantumCircuit(3, 3)
    fresh.reset([0, 1, 2])
    fresh.x([0, 1])
    fresh.ccx(0, 1, 2)
    fresh.measure([0, 1, 2], [0, 1, 2])
    assert shadow.exact_distribution(_b64(fresh), None, budget) == {"111": 1.0}
    data = _b64(fresh)
    walked = shadow.evolve(data, None, 6, budget, lambda: True)
    whole = shadow.prefix_state(data, 6, budget)
    assert not isinstance(walked, Skip) and isinstance(whole, np.ndarray)
    assert np.allclose(walked.amplitudes, whole) and abs(whole[7]) > 0.99

    late = QuantumCircuit(1, 1)
    late.h(0)
    late.reset(0)
    late.measure(0, 0)
    skipped = shadow.exact_distribution(_b64(late), None, budget)
    assert isinstance(skipped, Skip) and "dynamic" in skipped.reason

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


def _mixed_circuit(width: int = 5, layers: int = 12) -> QuantumCircuit:
    """A circuit of one- and two-qubit gates with angles, ending in measurements."""
    qc = QuantumCircuit(width, width)
    for layer in range(layers):
        for q in range(width):
            qc.ry(0.3 + 0.1 * layer + q, q)
        for q in range(width - 1):
            if layer % 2:
                qc.cx(q, q + 1)
            else:
                qc.cp(0.7, q + 1, q)
    qc.barrier()
    qc.measure(range(width), range(width))
    return qc


@pytest.mark.parametrize("aer_walk", [10**6, 0])
def test_stepped_states_match_the_whole_prefix(
    monkeypatch: pytest.MonkeyPatch, aer_walk: int
) -> None:
    """Stepping forward and back from a known state gives the from-scratch state.

    Run once stepping gate by gate here, once walking with Aer (when it is
    installed), which handles anything longer than ``AER_WALK``.
    """
    if aer_walk == 0:
        pytest.importorskip("qiskit_aer")
    monkeypatch.setattr(shadow, "AER_WALK", aer_walk)
    data, budget = _b64(_mixed_circuit()), Budget(Config())
    known = None
    for upto in [7, 8, 30, 12, 0, 45, 44]:
        evolved = shadow.evolve(data, known, upto, budget, lambda: True)
        assert not isinstance(evolved, Skip) and evolved.reached == upto
        expected = shadow.prefix_state(data, upto, budget)
        assert isinstance(expected, np.ndarray)
        assert np.allclose(evolved.amplitudes, expected, atol=1e-10)
        known = (evolved.reached, evolved.amplitudes)


def test_a_walk_no_longer_wanted_stops_where_it_got_to(monkeypatch: pytest.MonkeyPatch) -> None:
    """When ``still_wanted`` turns false the walk stops, returning the state it reached."""
    monkeypatch.setattr(shadow, "AER_WALK", 10**6)
    data, budget = _b64(_mixed_circuit()), Budget(Config())
    asked = iter([True] * 10 + [False])
    evolved = shadow.evolve(data, None, 40, budget, lambda: next(asked))
    assert not isinstance(evolved, Skip) and evolved.reached == 10
    expected = shadow.prefix_state(data, 10, budget)
    assert isinstance(expected, np.ndarray) and np.allclose(evolved.amplitudes, expected)


def test_states_past_a_measurement_are_refused_without_simulating() -> None:
    """A measurement before the cursor is found by reading the instructions, not simulating."""
    data, budget = _b64(_mixed_circuit()), Budget(Config())
    walked = []

    def still_wanted() -> bool:
        walked.append(1)
        return True

    end = len(_mixed_circuit().data)
    evolved = shadow.evolve(data, None, end, budget, still_wanted)
    assert isinstance(evolved, Skip) and "measures" in evolved.reason and not walked



def test_shadow_work_runs_inline_where_threads_cannot_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no threads, simulations run on the caller's thread; the thread is tried once."""
    tries: list[int] = []

    def submit(*_: object, **__: object) -> None:
        tries.append(1)
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(shadow, "_SHADOW", SimpleNamespace(submit=submit))
    monkeypatch.setattr(shadow, "_NO_THREADS", shadow.threading.Event())
    bell = QuantumCircuit(2, 2)
    bell.h(0)
    bell.cx(0, 1)
    bell.measure([0, 1], [0, 1])
    data = convert.qpy_b64(bell)
    assert data is not None
    for _ in range(2):
        exact = shadow.exact_distribution(data, None, Budget(Config()))
        assert exact == pytest.approx({"00": 0.5, "11": 0.5})
    assert len(tries) == 1
