"""What each check is called, what it looks for, and what it counts.

Every surface shows a check by its id *and* its name, and explains it in
one line, so ``E1`` never appears alone. The noun is what the check
examines; a check that found nothing of the kind to examine reports
``n/a: no <things> in this run`` rather than ``ok``, so a check that did
nothing is never mistaken for one that passed.

Names, descriptions, finding messages and next steps mark code by putting
it between two backtick characters; the window and the terminal view draw
it as code, and text output keeps the backticks.
"""

from __future__ import annotations

from typing import NamedTuple


class CheckInfo(NamedTuple):
    """A check's name, a one-line description, and what it examines (singular, plural).

    ``absent`` replaces ``no <things> in this run`` when that would be
    false: S2-S5 examine only measured circuits that were run or
    transpiled, so a run whose measured circuit was only drawn does have a
    measured circuit.
    """

    title: str
    summary: str
    one: str
    many: str
    absent: str | None = None


ABSENT_MEASURED = "no measured circuits were run or transpiled"

CATALOGUE: dict[str, CheckInfo] = {
    "S1": CheckInfo(
        "Unused derived circuit",
        "A circuit returned by `compose`, `copy`, `assign_parameters`, `inverse`, `power`, "
        "or `from_qasm_str` called on a circuit, is never used.",
        "derived circuit",
        "derived circuits",
    ),
    "S2": CheckInfo(
        "Second register from `measure_all()`",
        "`measure_all()` on a circuit that already has classical bits adds a second register.",
        "measured circuit",
        "measured circuits",
        ABSENT_MEASURED,
    ),
    "S3": CheckInfo(
        "Gate after final measurement",
        "A gate on a qubit after its last measurement cannot change any result.",
        "measured circuit",
        "measured circuits",
        ABSENT_MEASURED,
    ),
    "S4": CheckInfo(
        "Overwritten classical bit",
        "A classical bit is measured into twice before anything reads the first result.",
        "measured circuit",
        "measured circuits",
        ABSENT_MEASURED,
    ),
    "S5": CheckInfo(
        "Measured qubit never touched",
        "A measured qubit got no gate while the qubits measured with it all did.",
        "measured circuit",
        "measured circuits",
        ABSENT_MEASURED,
    ),
    "S6": CheckInfo(
        "Parameters bound by position",
        "A list of values given to `assign_parameters` or in a Sampler or Estimator PUB binds "
        "in name order, not the order the parameters were created; given to a SparsePauliOp, "
        "in no fixed order.",
        "positional binding",
        "positional bindings",
    ),
    "S7": CheckInfo(
        "Observable not mapped to the layout",
        "An Estimator observable was not mapped with `apply_layout` "
        "after transpiling moved qubits.",
        "Estimator run of a transpiled circuit",
        "Estimator runs of transpiled circuits",
    ),
    "S8": CheckInfo(
        "Reset of an entangled qubit",
        "A `reset` on a qubit entangled with others acts like measuring it, so their "
        "superposition is lost.",
        "reset of a used qubit",
        "resets of used qubits",
    ),
    "S9": CheckInfo(
        "Circuit that does nothing",
        "No gate before the first measurement changes the state, so every shot reads all zeros.",
        "circuit with a multi-qubit gate that ran",
        "circuits with a multi-qubit gate that ran",
    ),
    "S10": CheckInfo(
        "Ancilla not uncomputed",
        "An AncillaRegister qubit is still entangled with qubits a later gate makes interfere, "
        "so it had to be returned to |0⟩ first.",
        "circuit with an unmeasured ancilla that ran",
        "circuits with an unmeasured ancilla that ran",
    ),
    "S11": CheckInfo(
        "Control state read the wrong way",
        "A gate's `ctrl_state` is never met on any run, while the same state read in the other "
        "direction is: `ctrl_state` strings are little-endian, the rightmost character is the "
        "first control.",
        "gate with an open control that ran",
        "gates with an open control that ran",
    ),
    "S12": CheckInfo(
        "Original qubit number on a transpiled circuit",
        "An instruction added to a transpiled circuit names a qubit by your circuit's number, "
        "but transpiling moved that qubit to another one.",
        "instruction added after transpile",
        "instructions added after transpile",
    ),
    "S13": CheckInfo(
        "Pauli phase lost",
        "A Pauli operator's phase was given as an array or a fraction, or dropped when "
        "its qubits were selected.",
        "Pauli whose phase could be lost",
        "Paulis whose phase could be lost",
    ),
    "S14": CheckInfo(
        "Gate named like a standard gate",
        "A gate of your own has the name of a standard gate or a backend instruction but "
        "does something else, so simulators, backends and the transpiler run theirs instead.",
        "circuit that ran",
        "circuits that ran",
    ),
    "S15": CheckInfo(
        "Standard gate renamed",
        "A standard gate was renamed after it was built; a copy, a transpile or QPY gives it "
        "back its standard name.",
        "renamed standard gate",
        "renamed standard gates",
    ),
    "S16": CheckInfo(
        "Condition on a bit not written yet",
        "An `if_test`, `switch` or `while_loop` reads classical bits before anything measures "
        "into them, so it takes the same branch in every shot.",
        "circuit with a condition on classical bits",
        "circuits with a condition on classical bits",
    ),
    "S17": CheckInfo(
        "Circuit changed by saving it",
        "QPY or OpenQASM 3 stored a gate of the circuit as a different one, without an error.",
        "saved circuit",
        "saved circuits",
    ),
    "P1": CheckInfo(
        "Gates added after transpile",
        "The transpiled copy that ran lacks gates added to its source circuit afterwards.",
        "run of a transpiled circuit",
        "runs of transpiled circuits",
    ),
    "P2": CheckInfo(
        "Transpiled for a different backend",
        "A circuit transpiled for one backend ran on a backend with a different target.",
        "run of a circuit transpiled for a backend",
        "runs of circuits transpiled for a backend",
    ),
    "P3": CheckInfo(
        "Impossible or unlikely counts",
        "An ideal backend returned an outcome the built circuit cannot produce (P3), or counts "
        "far less likely than shot noise allows (P4).",
        "run with counts",
        "runs with counts",
    ),
    "P4": CheckInfo(
        "Counts that do not fit the circuit",
        "The counts are far less likely than shot noise allows under the exact probabilities.",
        "run with counts",
        "runs with counts",
    ),
    "P5": CheckInfo(
        "Transpiled circuit does something else",
        "The circuit a transpile returned does not do what the circuit it was given does "
        "(compared from the all-zeros start, up to global phase and layout).",
        "transpile",
        "transpiles",
    ),
    "P6": CheckInfo(
        "Gates added after the run",
        "Gates added to a circuit after it last ran never ran; its results come from the "
        "circuit without them.",
        "circuit that ran",
        "circuits that ran",
    ),
    "P7": CheckInfo(
        "Classical bits nothing measured",
        "A circuit sampled for counts has classical bits no measurement writes, so they read "
        "0 in every shot.",
        "sampled circuit",
        "sampled circuits",
    ),
    "P8": CheckInfo(
        "Measurements in an Estimator circuit",
        "An Estimator ran a circuit whose measurements collapse qubits its observables or later "
        "gates depend on, so the values are not those of the circuit without them.",
        "Estimator run",
        "Estimator runs",
    ),
    "P9": CheckInfo(
        "Noise on gates that never ran",
        "A noise model adds errors to gates the circuit that ran does not contain, so its gates "
        "ran without noise.",
        "noisy run",
        "noisy runs",
    ),
    "P10": CheckInfo(
        "Estimator value that does not fit the circuit",
        "An ideal Estimator returned a value that is not the observable's on the circuit it was "
        "given, by more than its precision allows.",
        "Estimator circuit",
        "Estimator circuits",
    ),
    "C1": CheckInfo(
        "Bit order in a counts lookup",
        "Your code read a counts key whose bits look reversed. Qiskit's count keys are "
        "little-endian, read right to left: the rightmost character is classical bit 0.",
        "counts lookup",
        "counts lookups",
    ),
    "C2": CheckInfo(
        "Statevector read after a measurement",
        "Your code read get_statevector() from a circuit that measures, so the state is one "
        "random outcome's collapse, not the superposition before the measurements.",
        "statevector read",
        "statevector reads",
    ),
    "C3": CheckInfo(
        "Counts key no outcome can have",
        "Your code read a counts key whose width or spaces no key of the result has, so it "
        "reads 0 whatever the circuit does.",
        "counts lookup",
        "counts lookups",
    ),
    "C4": CheckInfo(
        "Exact comparison of equivalent objects",
        "`==` found two Operators, Statevectors or SparsePauliOps different, though they are "
        "equal up to a global phase or the order of their terms.",
        "comparison that found equivalent objects different",
        "comparisons that found equivalent objects different",
    ),
    "C5": CheckInfo(
        "Order of `marginal_counts` indices",
        "`marginal_counts` ignores the order of the indices it is given; its keys keep the "
        "circuit's bit order.",
        "`marginal_counts` call",
        "`marginal_counts` calls",
    ),
    "E1": CheckInfo(
        "Your assertions",
        "Each `assert_state`, `assert_distribution` or `assert_equivalent` call holds for the "
        "circuit as it was at that line.",
        "assertion",
        "assertions",
    ),
    "E2": CheckInfo(
        "Differs from the baseline run",
        "A circuit gives different outcomes from the same circuit in the baseline run "
        "(`qisdebug run --save-baseline`, then `--baseline`).",
        "circuit with a baseline",
        "circuits with a baseline",
    ),
}


def info(rule: str) -> CheckInfo:
    """Return what is known about ``rule``, or a plain entry for a check not listed here."""
    return CATALOGUE.get(rule, CheckInfo(rule, "", "item", "items"))


def absent(rule: str) -> str:
    """Return why ``rule`` had nothing to examine, as ``no assertions in this run``."""
    entry = info(rule)
    return entry.absent or f"no {entry.many} in this run"


def counted(rule: str, number: int) -> str:
    """Return ``number`` of the things ``rule`` examines, as ``2 assertions``."""
    entry = info(rule)
    return f"{number} {entry.one if number == 1 else entry.many}"


def checked(status: str) -> bool:
    """Return whether a coverage status means the check examined something."""
    return not status.startswith(("skipped", "n/a"))
