"""Comparison arithmetic: global phase, total variation, gate alignment."""

from __future__ import annotations

import numpy as np
from qisdebug.core.compare import align_ops, compare_distributions, compare_states, normalize_counts
from qisdebug.core.model import Op


def test_global_phase_matches() -> None:
    """States equal up to global phase compare as matching (the 0.2 bug)."""
    state = np.array([1, 1j]) / np.sqrt(2)
    assert compare_states(state, -1j * state).matched


def test_distribution_distance() -> None:
    """Total variation distance between a fair coin and a biased one."""
    result = compare_distributions({"0": 0.5, "1": 0.5}, normalize_counts({"0": 80, "1": 20}))
    assert abs(result.total_variation - 0.3) < 1e-12 and not result.matched


def test_alignment_finds_a_swapped_gate() -> None:
    """align_ops reports a replaced cx between two otherwise equal sequences."""

    def op(name: str, qubits: list[int]) -> Op:
        return Op(program="p", index=0, name=name, qubits=qubits, clbits=[])

    changes = align_ops([op("h", [0]), op("cx", [0, 1])], [op("h", [0]), op("cx", [1, 0])])
    assert [(c.kind, c.a_start, c.b_start) for c in changes] == [("replace", 1, 1)]
