"""Version bounds: a check runs on every SDK version unless its adapter bounds it."""

from __future__ import annotations

import pytest
from _helpers import record_path
from pydantic import ValidationError
from qiskit import QuantumCircuit

from qisdebug.core import analyzer
from qisdebug.core.compat import Bound, Bounds
from qisdebug.core.config import Config
from qisdebug.qiskit.adapter import QiskitAdapter


def test_a_bound_needs_a_limit_and_its_limits_in_order() -> None:
    """A bound with no limit, or with since not before until, is refused."""
    with pytest.raises(ValidationError):
        Bound(package="qiskit", reason="none")
    with pytest.raises(ValidationError):
        Bound(package="qiskit", since="2.6", until="2.4", reason="backwards")
    with pytest.raises(ValidationError):
        Bound(package="qiskit", since="not a version", reason="unparsable")


def test_since_is_inclusive_and_until_exclusive() -> None:
    """``since`` is the first version that works, ``until`` the first that stopped working."""
    bound = Bound(package="qiskit", since="2.4", until="2.7", reason="why")
    assert bound.violation({"qiskit": "2.4.0"}) is None
    assert bound.violation({"qiskit": "2.6.3"}) is None
    assert bound.violation({"qiskit": "2.3.1"}) == "qiskit 2.3.1 is outside >=2.4,<2.7: why"
    assert bound.violation({"qiskit": "2.7.0"}) == "qiskit 2.7.0 is outside >=2.4,<2.7: why"
    assert bound.violation({"qiskit": "2.7.0rc1"}) is None


def test_an_unknown_version_leaves_the_check_on() -> None:
    """Only a version known to be outside turns a check off."""
    bound = Bound(package="qiskit-aer", since="0.17", reason="why")
    assert bound.violation({"qiskit": "2.6.3"}) is None
    assert bound.violation({"qiskit-aer": "a local build"}) is None


def test_every_bound_of_a_rule_must_hold() -> None:
    """A rule outside two of its bounds gives both reasons; an unbounded rule gives none."""
    bounds = Bounds(
        {
            "S10": [
                Bound(package="qiskit", since="2.4", reason="old QPY"),
                Bound(package="qiskit-aer", until="0.18", reason="new Aer"),
            ]
        }
    )
    versions = {"qiskit": "2.3.1", "qiskit-aer": "0.18.4"}
    assert bounds.outside("S10", versions) == (
        "qiskit 2.3.1 is outside >=2.4: old QPY; qiskit-aer 0.18.4 is outside <0.18: new Aer"
    )
    assert bounds.outside("S1", versions) is None


def test_the_shipped_bounds_load() -> None:
    """The Qiskit adapter's bounds file is valid."""
    assert isinstance(QiskitAdapter().bounds(), Bounds)


def _unused_copy() -> None:
    """S1's pattern: a copy that is never used."""
    qc = QuantumCircuit(1)
    qc.h(0)
    qc.copy()


def test_a_check_outside_its_bounds_is_skipped_with_the_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The analyzer skips a bounded check on a recorded version outside it, naming the bound."""
    path = record_path(_unused_copy)
    retired = Bounds({"S1": [Bound(package="qiskit", until="2.0", reason="retired")]})
    monkeypatch.setattr(QiskitAdapter, "bounds", lambda _adapter: retired)
    run = analyzer.analyze(path)
    assert not [f for f in run.findings if f.rule == "S1"]
    status = run.coverage.checks["S1"]
    assert status.startswith("skipped: qiskit ") and status.endswith("is outside <2.0: retired")

    forced = analyzer.analyze(path, force=True, config=Config(ignore_bounds=True))
    assert [f.rule for f in forced.findings if f.rule == "S1"] == ["S1"]
