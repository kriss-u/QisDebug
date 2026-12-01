"""Expectations check (E1, group "Your expectations"): what the circuit should do.

Two inputs, one evaluator:

* **Recorded assertions** (``assert_state``, ``assert_distribution``,
  ``assert_equivalent``) are evaluated on the circuit snapshot each one took.
  A failed assertion is an **E1** finding at the assertion's line.
* **Supplied expectations** (``qisdebug check RUN --expect FILE``, the MCP
  ``check_expectation`` tool) name points as ``file:line`` or
  ``file:function`` and are evaluated on the recorded circuit after that
  line, or after the function's last gate. They produce a report, not
  findings: the first failing point, in circuit order, is where the
  circuit departs from the intended algorithm.

qisdebug never decides what a program should do; these checks only compare
what ran with what someone wrote down.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .. import compare
from ..adapter import Adapter, Amplitudes, Skip
from ..budget import Budget
from ..locate import PointError, circuit_source, resolve
from ..model import Assertion, FindingTarget, SourceLoc
from .base import CheckContext, CheckResult, Detail, RunIndex, make_finding

ExpectationKind = Literal["state", "distribution", "marginals", "equivalent"]
Status = Literal["pass", "fail", "skipped"]
DEFAULT_ATOL: dict[str, float] = {
    "state": 1e-6,
    "distribution": 1e-3,
    "marginals": 1e-3,
    "equivalent": 0.0,
}
TOP = 5
NO_BYTES = "no recorded circuit bytes hold this point, and its ops can't be rebuilt"


class Expectation(BaseModel):
    """One expected property at one point of a run.

    Give exactly one of ``state`` (basis label to ``[re, im]`` or a real
    amplitude), ``distribution`` (key to probability), ``marginals`` (qubit
    index to the probability of reading 1) or ``equivalent_to`` (a QPY or
    OpenQASM file). Unknown keys are ignored, so expectation files may carry
    notes.
    """

    model_config = ConfigDict(extra="ignore")

    at: str
    program: str | None = None
    state: dict[str, list[float] | float] | None = None
    distribution: dict[str, float] | None = None
    marginals: dict[str, float] | None = None
    equivalent_to: str | None = None
    atol: float | None = Field(default=None, ge=0)
    label: str | None = None

    @model_validator(mode="after")
    def _one_property(self) -> Expectation:
        given = [self.state, self.distribution, self.marginals, self.equivalent_to]
        if sum(value is not None for value in given) != 1:
            raise ValueError(
                "give exactly one of state, distribution, marginals or equivalent_to"
            )
        return self

    @property
    def kind(self) -> ExpectationKind:
        """Return which property this expectation states."""
        if self.state is not None:
            return "state"
        if self.distribution is not None:
            return "distribution"
        return "marginals" if self.marginals is not None else "equivalent"


class ExpectationSet(BaseModel):
    """An expectations file: ``{"expectations": [...]}``."""

    model_config = ConfigDict(extra="ignore")

    expectations: list[Expectation]


class ExpectationResult(BaseModel):
    """How one expectation fared."""

    at: str
    label: str | None = None
    kind: ExpectationKind
    status: Status
    reason: str | None = None
    program: str | None = None
    upto_op: int | None = None
    fidelity: float | None = None
    total_variation: float | None = None
    max_difference: float | None = None
    largest_differences: list[tuple[str, float, float]] = Field(default_factory=list)
    source: SourceLoc | None = None


class ExpectationReport(BaseModel):
    """Every expectation's result, and the first failing point in circuit order."""

    results: list[ExpectationResult]
    first_failing: str | None = None
    passed: int = 0
    failed: int = 0
    skipped: int = 0


class _Measured(BaseModel):
    """The outcome of one comparison."""

    passed: bool
    reason: str | None = None
    fidelity: float | None = None
    total_variation: float | None = None
    max_difference: float | None = None
    largest_differences: list[tuple[str, float, float]] = Field(default_factory=list)


StateLabels = dict[str, list[float]] | dict[str, list[float] | float]


def _vector(expected: StateLabels, width: int) -> np.ndarray | str:
    """Return the expected amplitudes as a vector over ``width`` qubits, or why it does not fit."""
    vector = np.zeros(2**width, dtype=complex)
    for label, value in expected.items():
        key = label.replace(" ", "")
        if len(key) != width or set(key) - {"0", "1"}:
            return f"expected basis label '{label}' does not fit the circuit's {width} qubit(s)"
        amplitude = complex(value[0], value[1]) if isinstance(value, list) else complex(value)
        vector[int(key, 2)] = amplitude
    norm = float(np.linalg.norm(vector))
    if norm == 0:
        return "the expected state is all zeros"
    return vector / norm


@dataclass(frozen=True)
class _Subject:
    """The circuit prefix an expectation is about, and how to simulate it."""

    adapter: Adapter
    circuit_b64: str
    upto: int | None
    budget: Budget

    def state(self) -> Amplitudes | Skip:
        """Return the prefix's statevector."""
        return self.adapter.prefix_state(self.circuit_b64, self.upto, self.budget)

    def distribution(self) -> dict[str, float] | Skip:
        """Return the prefix's outcome distribution."""
        return self.adapter.prefix_distribution(self.circuit_b64, self.upto, self.budget)

    def equivalent(self, reference_b64: str) -> bool | Skip:
        """Return whether the prefix implements ``reference_b64``'s unitary."""
        return self.adapter.equivalent(self.circuit_b64, reference_b64, self.budget, self.upto)


def _measure_state(
    subject: _Subject,
    expected: StateLabels,
    atol: float,
) -> _Measured | Skip:
    actual = subject.state()
    if isinstance(actual, Skip):
        return actual
    width = int(round(np.log2(len(actual))))
    vector = _vector(expected, width)
    if isinstance(vector, str):
        return _Measured(passed=False, reason=vector)
    result = compare.compare_states(vector, actual, atol=atol, top=TOP)
    return _Measured(
        passed=result.matched,
        fidelity=result.fidelity,
        largest_differences=result.largest_differences,
    )


def _measure_distribution(
    subject: _Subject, expected: dict[str, float], atol: float
) -> _Measured | Skip:
    actual = subject.distribution()
    if isinstance(actual, Skip):
        return actual
    result = compare.compare_distributions(expected, actual, atol=atol, top=TOP)
    return _Measured(
        passed=result.matched,
        total_variation=result.total_variation,
        largest_differences=result.largest_differences,
    )


def _measure_marginals(
    subject: _Subject, expected: dict[str, float], atol: float
) -> _Measured | Skip:
    actual = subject.state()
    if isinstance(actual, Skip):
        return actual
    width = int(round(np.log2(len(actual))))
    probabilities = np.abs(actual) ** 2
    indices = np.arange(len(actual))
    differences = []
    for qubit_text, want in expected.items():
        qubit = int(qubit_text)
        if not 0 <= qubit < width:
            return _Measured(passed=False, reason=f"qubit {qubit} is not in the circuit")
        p1 = float(probabilities[(indices >> qubit) & 1 == 1].sum())
        differences.append((f"q{qubit}", float(want), p1))
    differences.sort(key=lambda item: abs(item[1] - item[2]), reverse=True)
    largest = max((abs(e - a) for _, e, a in differences), default=0.0)
    return _Measured(
        passed=largest <= atol,
        max_difference=largest,
        largest_differences=[d for d in differences[:TOP] if abs(d[1] - d[2]) > 0],
    )


def _measure_equivalent(subject: _Subject, reference_b64: str) -> _Measured | Skip:
    outcome = subject.equivalent(reference_b64)
    if isinstance(outcome, Skip):
        return outcome
    return _Measured(passed=outcome, reason=None if outcome else "the unitaries differ")


def _assertion_outcome(
    adapter: Adapter, assertion: Assertion, budget: Budget
) -> _Measured | Skip:
    if assertion.circuit_b64 is None:
        return Skip(reason="the circuit could not be serialized when the assertion ran")
    subject = _Subject(adapter, assertion.circuit_b64, None, budget)
    if assertion.kind == "equivalent":
        if assertion.reference_b64 is None:
            return Skip(reason="the reference circuit was not recorded")
        return _measure_equivalent(subject, assertion.reference_b64)
    expected = assertion.expected or {}
    if assertion.kind == "state":
        states = {k: v for k, v in expected.items() if isinstance(v, list)}
        return _measure_state(subject, states, assertion.atol)
    probabilities = {k: float(v) for k, v in expected.items() if not isinstance(v, list)}
    return _measure_distribution(subject, probabilities, assertion.atol)


def _assertion_message(assertion: Assertion, measured: _Measured) -> str:
    name = f"`assert_{assertion.kind}`" + (f" '{assertion.label}'" if assertion.label else "")
    if measured.reason:
        return f"{name} failed: {measured.reason}"
    if measured.fidelity is not None:
        return (
            f"{name} failed: fidelity with the expected state is {measured.fidelity:.4f} "
            f"(needs at least {1 - assertion.atol:.6g})"
        )
    if measured.total_variation is not None:
        return (
            f"{name} failed: total variation distance {measured.total_variation:.4f} "
            f"from the expected distribution (allowed {assertion.atol:.4g})"
        )
    return f"{name} failed"


def recorded_assertions(context: CheckContext) -> CheckResult:
    """E1: an ``assert_*`` call whose expectation the circuit did not meet."""
    result = CheckResult()
    for assertion in context.run.assertions:
        measured = _assertion_outcome(context.adapter, assertion, context.budget)
        if isinstance(measured, Skip):
            result.skipped.append(measured.reason)
            continue
        result.saw(assertion.at)
        if measured.passed:
            continue
        evidence: dict[str, float | int | str | bool | None | list[str]] = {
            "assertion": assertion.id,
            "kind": assertion.kind,
            "atol": assertion.atol,
            "fidelity": measured.fidelity,
            "total_variation": measured.total_variation,
            "largest_differences": [
                f"{key}: expected {e:.4f}, got {a:.4f}"
                for key, e, a in measured.largest_differences
            ],
        }
        detail = Detail(
            next_step=(
                "Step back through the lines before this assertion "
                "(`qisdebug check` with expectations at earlier lines) to find where it diverges."
            ),
            target=FindingTarget(
                program=assertion.program, op_start=0, op_end=max(assertion.upto_op - 1, 0)
            ),
            evidence=evidence,
        )
        message = _assertion_message(assertion, measured)
        result.findings.append(make_finding("E1", "problem", message, assertion.at, detail))
    return result


CHECKS = [("E1", recorded_assertions)]


def evaluate(
    index: RunIndex,
    adapter: Adapter,
    expectations: list[Expectation],
    budget: Budget,
    base_dir: Path | None = None,
) -> ExpectationReport:
    """Evaluate supplied expectations on a recorded run; report the first failing point."""
    results: list[ExpectationResult] = []
    order: list[tuple[int, int, ExpectationResult]] = []
    for position, expectation in enumerate(expectations):
        result = _evaluate_one(index, adapter, expectation, budget, base_dir)
        results.append(result)
        if result.status == "fail":
            order.append((result.upto_op or 0, position, result))
    first = min(order, key=lambda entry: (entry[0], entry[1]))[2].at if order else None
    return ExpectationReport(
        results=results,
        first_failing=first,
        passed=sum(r.status == "pass" for r in results),
        failed=sum(r.status == "fail" for r in results),
        skipped=sum(r.status == "skipped" for r in results),
    )


def _evaluate_one(
    index: RunIndex,
    adapter: Adapter,
    expectation: Expectation,
    budget: Budget,
    base_dir: Path | None,
) -> ExpectationResult:
    kind = expectation.kind
    base = ExpectationResult(
        at=expectation.at, label=expectation.label, kind=kind, status="skipped"
    )
    try:
        point = resolve(index, expectation.at, expectation.program)
    except PointError as error:
        return base.model_copy(update={"reason": str(error)})
    base = base.model_copy(
        update={"program": point.program, "upto_op": point.upto, "source": point.at}
    )
    circuit_b64 = circuit_source(index, adapter, point.program, point.upto)
    if circuit_b64 is None:
        return base.model_copy(update={"reason": NO_BYTES})
    atol = DEFAULT_ATOL[kind] if expectation.atol is None else expectation.atol
    subject = _Subject(adapter, circuit_b64, point.upto, budget)
    measured = _measure(subject, expectation, atol, base_dir)
    if isinstance(measured, Skip):
        return base.model_copy(update={"reason": measured.reason})
    return base.model_copy(
        update={
            "status": "pass" if measured.passed else "fail",
            "reason": measured.reason,
            "fidelity": measured.fidelity,
            "total_variation": measured.total_variation,
            "max_difference": measured.max_difference,
            "largest_differences": measured.largest_differences,
        }
    )


def _measure(
    subject: _Subject, expectation: Expectation, atol: float, base_dir: Path | None
) -> _Measured | Skip:
    if expectation.state is not None:
        return _measure_state(subject, expectation.state, atol)
    if expectation.distribution is not None:
        return _measure_distribution(subject, expectation.distribution, atol)
    if expectation.marginals is not None:
        return _measure_marginals(subject, expectation.marginals, atol)
    path = Path(expectation.equivalent_to or "")
    if not path.is_absolute() and base_dir is not None:
        path = base_dir / path
    try:
        reference = subject.adapter.load_circuit_file(path)
    except Exception as error:  # an unreadable reference file is a skip, not a crash
        return Skip(reason=f"could not read {path} ({type(error).__name__}: {error})")
    return _measure_equivalent(subject, reference)
