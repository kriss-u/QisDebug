"""Rule behaviour on small circuits, beyond what the corpus covers."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pytest
from _helpers import record_and_analyze, rules, two_registers
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.exceptions import QiskitError
from qiskit.primitives import BitArray, StatevectorSampler
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.quantum_info import Clifford, DensityMatrix, Operator, Statevector

SIM = BasicSimulator()


def _run_counts(qc: QuantumCircuit) -> dict[str, int]:
    return SIM.run(qc, shots=200, seed_simulator=3).result().get_counts()


def _run(qc: QuantumCircuit) -> None:
    SIM.run(qc, shots=200, seed_simulator=3).result().get_counts()


def test_clean_bell_circuit_has_no_findings() -> None:
    """A correct circuit produces no findings; checks with something to examine report ok.

    The others say n/a, never ok: this run derived no circuits, transpiled
    nothing and read no counts, so S1, S6, S7, P1, P2 and C1 had nothing to do.
    A check bounded out on the installed Qiskit says skipped, with its bound.
    """

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    run = record_and_analyze(body)
    assert run.findings == []
    checks = run.coverage.checks
    assert {rule for rule, s in checks.items() if s.startswith("ok")} >= {"S2", "S3", "S4", "S5"}
    assert checks["P3"] == "ok: 1 run with counts checked"
    assert checks["S1"] == "n/a: no derived circuits in this run"
    unbounded = {rule: s for rule, s in checks.items() if " is outside " not in s}
    assert all(s.startswith(("ok", "n/a")) for s in unbounded.values()), checks


def test_retranspiling_after_extending_is_not_stale() -> None:
    """P1 stays quiet when a circuit is extended and transpiled again before the second run."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.measure([0, 1], [0, 1])
        _run(transpile(qc, SIM, seed_transpiler=1))
        qc2 = QuantumCircuit(2, 2)
        qc2.h(0)
        qc2.cx(0, 1)
        qc2.measure([0, 1], [0, 1])
        _run(transpile(qc2, SIM, seed_transpiler=1))

    assert "P1" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_stale_transpile_says_where_it_transpiled_and_which_lines_added_gates() -> None:
    """P1 stays on the run line, and its message names the transpile line and each added gate."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        isa = transpile(qc, SIM, seed_transpiler=1)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        isa.measure([0, 1], [0, 1])
        SIM.run(isa, shots=200, seed_simulator=3).result()

    (finding,) = [f for f in record_and_analyze(body).findings if f.rule == "P1"]
    transpiled, cx_at, measure_at = finding.related[:3]
    assert finding.at is not None and finding.at.line == measure_at.line + 2
    assert f"transpiled at line {transpiled.line}," in finding.message
    assert f"(`cx` at line {cx_at.line}; `measure` at line {measure_at.line})" in finding.message


def test_a_measured_copy_of_a_stale_transpile_is_still_p1() -> None:
    """Running ``isa.measure_all(inplace=False)`` runs the stale transpile, so P1 still fires."""

    def body() -> None:
        qc = QuantumCircuit(3)
        qc.h(0)
        qc.cx(0, 1)
        isa = transpile(qc, SIM, seed_transpiler=1)
        qc.cx(1, 2)
        measured = isa.measure_all(inplace=False)
        assert measured is not None
        StatevectorSampler(seed=1).run([measured]).result()

    assert rules(record_and_analyze(body)) == [("P1", "problem")]


def test_measure_all_not_inplace_counts_as_a_measured_circuit() -> None:
    """S2 to S5 examine a circuit measured through ``measure_all(inplace=False)``."""

    def body() -> None:
        qc = QuantumCircuit(2)
        qc.h(0)
        qc.cx(0, 1)
        measured = qc.measure_all(inplace=False)
        assert measured is not None
        StatevectorSampler(seed=1).run([measured]).result()

    run = record_and_analyze(body)
    assert run.findings == []
    for rule in ("S2", "S3", "S4", "S5"):
        assert run.coverage.checks[rule] == "ok: 1 measured circuit checked"


def test_c1_reads_a_sampler_register_against_that_register() -> None:
    """Reading register b's counts left to right is C1, and the message names b."""

    def body() -> None:
        pub = StatevectorSampler(seed=1).run([two_registers()]).result()[0]
        pub.data["b"].get_counts().get("10", 0)

    findings = [f for f in record_and_analyze(body).findings if f.rule == "C1"]
    assert len(findings) == 1 and "`counts['10']` (register `b`)" in findings[0].message
    assert findings[0].message.endswith(
        "Qiskit count keys are little-endian, read right to left: `'01'` means b[0]=1, b[1]=0"
    )


def test_c1_reads_joined_sampler_counts_register_by_register() -> None:
    """``join_data()`` keys drop the spaces; reversing still happens within each register."""

    def body() -> None:
        pub = StatevectorSampler(seed=1).run([two_registers()]).result()[0]
        joined = pub.join_data()
        assert isinstance(joined, BitArray)
        joined.get_counts().get("101", 0)

    findings = [f for f in record_and_analyze(body).findings if f.rule == "C1"]
    assert len(findings) == 1
    assert findings[0].message.endswith("`'011'` means b[0]=1, b[1]=0, a[0]=1")


def test_c1_is_a_warning_that_asks() -> None:
    """A lookup cannot show intent, so C1 warns and asks instead of declaring a bug."""

    def body() -> None:
        _run_counts(two_registers()).get("10 1", 0)

    (finding,) = [f for f in record_and_analyze(body).findings if f.rule == "C1"]
    assert finding.severity == "warning"
    assert finding.message.startswith(
        "`counts['10 1']` can never occur, but `'01 1'` has ideal probability 1.00: "
        "did you mean `'01 1'`?"
    )


def test_c1_is_quiet_when_the_reversed_key_is_read_too() -> None:
    """A loop printing every outcome reads both '10' and '01': not a misread."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        counts = _run_counts(qc)
        for key in ("00", "01", "10", "11"):
            counts.get(key, 0)

    assert "C1" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_c1_reversed_read_counts_only_on_the_same_result() -> None:
    """Reading '01' from another run's counts does not excuse reading '10' here."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        _run_counts(qc).get("01", 0)
        _run_counts(qc).get("10", 0)

    assert rules(record_and_analyze(body)) == [("C1", "warning")]


def test_c1_spells_out_each_register_of_a_spaced_counts_key() -> None:
    """A backend's ``Counts`` key holds every register, last first, with a space between."""

    def body() -> None:
        counts = _run_counts(two_registers())
        counts.get("10 1", 0)

    findings = [f for f in record_and_analyze(body).findings if f.rule == "C1"]
    assert len(findings) == 1
    assert findings[0].message.endswith("`'01 1'` means b[0]=1, b[1]=0, a[0]=1")


def test_a_noisy_skip_says_how_to_get_the_check_to_run() -> None:
    """P3 on a noisy device is skipped with a next step, not silently."""
    from qiskit.providers.fake_provider import GenericBackendV2

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.measure([0, 1], [0, 1])
        GenericBackendV2(2, seed=1).run(qc, shots=50, seed_simulator=1).result()

    reason = record_and_analyze(body).coverage.checks["P3"]
    assert reason.startswith("skipped: noisy or non-ideal backend")
    assert "StatevectorSampler or AerSimulator" in reason


def test_unused_copy_is_r1_but_used_copy_is_not() -> None:
    """S1 fires for a discarded copy and not for one that runs."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.x(0)
        qc.measure(0, 0)
        qc.copy()
        used = qc.copy()
        _run(used)

    assert rules(record_and_analyze(body)).count(("S1", "problem")) == 1


def test_single_parameter_binding_is_not_r6() -> None:
    """S6 needs two or more parameters; a single positional value is unambiguous."""
    theta = Parameter("theta")

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.ry(theta, 0)
        qc.measure(0, 0)
        _run(qc.assign_parameters([np.pi]))

    assert "S6" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_ancilla_measured_alone_is_not_r5() -> None:
    """S5 stays quiet unless the qubits measured with an untouched one share one setting line."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    assert "S5" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_correct_bit_order_read_is_not_c1() -> None:
    """C1 stays quiet for a key that has probability."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        assert SIM.run(qc, shots=10, seed_simulator=1).result().get_counts()["01"] == 10

    assert "C1" not in [rule for rule, _ in rules(record_and_analyze(body))]


@pytest.mark.parametrize("simulator", ["basic", "aer"])
def test_device_transpiled_circuit_on_a_simulator_is_not_a_mismatch(simulator: str) -> None:
    """P2 stays quiet when a circuit transpiled for a device runs on an ideal simulator."""
    if simulator == "aer":
        pytest.importorskip("qiskit_aer")
    from qiskit.providers.fake_provider import GenericBackendV2

    def body() -> None:
        qc = QuantumCircuit(3, 3)
        qc.h(0)
        qc.cx(0, 2)
        qc.measure(range(3), range(3))
        device = GenericBackendV2(3, coupling_map=[[0, 1], [1, 0], [1, 2], [2, 1]], seed=1)
        isa = transpile(qc, device, seed_transpiler=1)
        if simulator == "aer":
            from qiskit_aer import AerSimulator

            backend = AerSimulator()
        else:
            backend = BasicSimulator()
        backend.run(isa, shots=100, seed_simulator=1).result()

    run = record_and_analyze(body)
    assert "P2" not in [rule for rule, _ in rules(run)]
    assert run.coverage.checks["P2"].startswith("ok")


CONSUMERS: dict[str, Callable[[QuantumCircuit], object]] = {
    "Statevector": Statevector,
    "Statevector.from_instruction": Statevector.from_instruction,
    "Statevector.evolve": lambda circuit: Statevector.from_label("000").evolve(circuit),
    "DensityMatrix": DensityMatrix,
    "Operator": Operator,
    "to_gate": lambda circuit: circuit.to_gate(),
}


@pytest.mark.parametrize("consume", CONSUMERS.values(), ids=CONSUMERS.keys())
def test_handing_a_derived_circuit_to_quantum_info_is_a_use(
    consume: Callable[[QuantumCircuit], object],
) -> None:
    """``full = prep.compose(other)`` read by ``Statevector(full)`` and the like is not S1.

    1.0.0b2 reported S1 (a problem) here: only runs, transpiles and
    derivations counted as uses.
    """

    def body() -> None:
        prep = QuantumCircuit(3)
        prep.x(0)
        other = QuantumCircuit(3)
        other.h(range(3))
        full = prep.compose(other)
        assert full is not None
        consume(full)

    run = record_and_analyze(body)
    assert "S1" not in [rule for rule, _ in rules(run)]
    assert run.uses and run.uses[0].at is not None


def test_a_clifford_read_is_a_use_and_unused_results_still_are_found() -> None:
    """``Clifford(qc)`` is a use too; a compose result nobody reads is still S1."""

    def body() -> None:
        base = QuantumCircuit(2)
        base.h(0)
        extra = QuantumCircuit(2)
        extra.cx(0, 1)
        Clifford(base.compose(extra))
        base.compose(extra)

    run = record_and_analyze(body)
    assert [rule for rule, _ in rules(run)].count("S1") == 1
    assert [use.via for use in run.uses] == ["Clifford"]



def test_a_circuit_composed_in_place_is_used() -> None:
    """``qc.compose(inverse, inplace=True)`` uses ``inverse`` (Bugs4Q 27's fixed version)."""

    def body() -> None:
        qft = QuantumCircuit(2)
        qft.h(0)
        qft.cp(0.5, 1, 0)
        iqft = qft.inverse()
        qc = QuantumCircuit(2, 2)
        qc.h([0, 1])
        qc.compose(iqft, inplace=True)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    run = record_and_analyze(body)
    assert "S1" not in [rule for rule, _ in rules(run)]
    assert [use.via for use in run.uses] == ["compose"]


def test_a_measured_control_that_flips_a_later_measured_qubit_is_not_s3() -> None:
    """Teleportation's ``cx(1, 2)`` after measuring qubit 1 changes qubit 2 (Bugs4Q 21, fixed)."""

    def body() -> None:
        qc = QuantumCircuit(3, 3)
        qc.h(1)
        qc.cx(1, 2)
        qc.measure(1, 1)
        qc.cx(1, 2)
        qc.measure(2, 2)
        _run(qc)

    assert "S3" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_a_gate_whose_qubits_are_never_measured_again_is_s3() -> None:
    """With no later measurement on any of its qubits, the same ``cx`` cannot change the counts."""

    def body() -> None:
        qc = QuantumCircuit(3, 3)
        qc.h(1)
        qc.measure(1, 1)
        qc.cx(1, 2)
        _run(qc)

    assert "S3" in [rule for rule, _ in rules(record_and_analyze(body))]


def test_a_circuit_only_transpiled_is_checked_for_s3() -> None:
    """Transpiling states which circuit is meant to run, so S3 reads it though nothing ran."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.measure([0, 1], [0, 1])
        qc.x(0)
        transpile(qc, SIM, seed_transpiler=1)

    run = record_and_analyze(body)
    assert ("S3", "warning") in rules(run)
    finding = next(f for f in run.findings if f.rule == "S3")
    assert finding.message.endswith("cannot change any result when this circuit runs")


def test_a_circuit_only_built_is_not_read_by_s2_to_s5() -> None:
    """A circuit neither run nor transpiled may be a part, and n/a says what was missing."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.measure([0, 1], [0, 1])
        qc.x(0)

    run = record_and_analyze(body)
    assert run.findings == []
    for rule in ("S2", "S3", "S4", "S5"):
        assert run.coverage.checks[rule] == "n/a: no measured circuits were run or transpiled"


def test_a_bit_overwritten_in_a_circuit_only_transpiled_was_not_after_a_run() -> None:
    """S4 on a transpiled circuit that never ran says the bit is overwritten, not rerun."""

    def body() -> None:
        qc = QuantumCircuit(2, 1)
        qc.h(0)
        qc.measure(0, 0)
        qc.measure(1, 0)
        transpile(qc, SIM, seed_transpiler=1)

    finding = next(f for f in record_and_analyze(body).findings if f.rule == "S4")
    assert finding.evidence["after_run"] is False


def test_a_spare_qubit_beside_one_two_qubit_gate_is_not_s5() -> None:
    """One ``cx(0, 1)`` is not a loop cut short, so an idle measured qubit 2 is left alone.

    Bugs4Q 31 measures a spare third qubit this way.
    """

    def body() -> None:
        qc = QuantumCircuit(3, 3)
        qc.x(0)
        qc.cx(0, 1)
        qc.measure([0, 1, 2], [0, 1, 2])
        _run(qc)

    assert "S5" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_structure_checks_read_a_circuit_whose_results_never_came_back() -> None:
    """``result()`` raising (a mid-circuit measurement the sampler refuses) does not hide S3/S4."""

    def body() -> None:
        qc = QuantumCircuit(3, 2)
        qc.h(0)
        qc.measure(0, 0)
        qc.cx(0, 1)
        qc.measure(1, 0)
        qc.x(0)
        with pytest.raises(QiskitError, match="mid-circuit"):
            StatevectorSampler().run([qc], shots=10).result()

    found = [rule for rule, _ in rules(record_and_analyze(body))]
    assert "S3" in found and "S4" in found


def test_a_measurement_added_after_the_run_is_p6() -> None:
    """Bugs4Q 21 measures the teleported qubit only after running the circuit."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure(0, 0)
        _run(qc)
        qc.measure(1, 1)

    found = rules(record_and_analyze(body))
    assert [rule for rule, _ in found].count("P6") == 1


def test_a_circuit_run_again_after_growing_is_not_p6() -> None:
    """Running, adding gates and running again, or adding only a barrier, is fine."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.h(0)
        qc.measure(0, 0)
        _run(qc)
        qc.x(0)
        qc.measure(0, 0)
        _run(qc)
        qc.barrier()

    assert "P6" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_resetting_an_entangled_helper_qubit_is_s8() -> None:
    """Bugs4Q 30 resets Grover's helper qubits while they are still entangled."""

    def body() -> None:
        qc = QuantumCircuit(3, 2)
        qc.h([0, 1])
        qc.ccx(0, 1, 2)
        qc.reset(2)
        qc.h([0, 1])
        qc.measure([0, 1], [0, 1])
        _run(qc)

    found = rules(record_and_analyze(body))
    assert [rule for rule, _ in found].count("S8") == 1


def test_resetting_an_uncomputed_or_fresh_qubit_is_not_s8() -> None:
    """A helper qubit returned to |0⟩ first, or one nothing touched, can be reset."""

    def body() -> None:
        qc = QuantumCircuit(3, 2)
        qc.reset(2)
        qc.h([0, 1])
        qc.ccx(0, 1, 2)
        qc.ccx(0, 1, 2)
        qc.reset(2)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    run = record_and_analyze(body)
    assert "S8" not in [rule for rule, _ in rules(run)]
    assert run.coverage.checks["S8"].startswith("ok")


def test_controlled_gates_on_qubits_still_in_zero_are_s9() -> None:
    """Bugs4Q 39 applies only controlled gates to qubits nothing put out of |0⟩."""

    def body() -> None:
        qc = QuantumCircuit(3, 3)
        qc.cx(2, 1)
        qc.ccx(2, 1, 0)
        qc.measure([0, 1, 2], [0, 1, 2])
        _run(qc)

    found = [rule for rule, _ in rules(record_and_analyze(body))]
    assert found.count("S9") == 1


def test_a_circuit_followed_by_its_inverse_is_not_s9() -> None:
    """A mirror circuit ends in |00⟩ on purpose, but its gates do change the state on the way."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        qc.cx(0, 1)
        qc.h(0)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    assert "S9" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_from_qasm_str_on_a_circuit_with_its_result_dropped_is_s1() -> None:
    """Bugs4Q 5: ``qc.from_qasm_str(text)`` leaves ``qc`` empty and the loaded circuit unused."""
    text = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\ncreg c[1];\nmeasure q -> c;'

    def dropped() -> None:
        qc = QuantumCircuit()
        qc.from_qasm_str(text)

    def assigned() -> None:
        qc = QuantumCircuit.from_qasm_str(text)
        _run(qc)

    assert [rule for rule, _ in rules(record_and_analyze(dropped))] == ["S1"]
    assert "S1" not in [rule for rule, _ in rules(record_and_analyze(assigned))]


def test_a_circuit_that_never_measures_reads_all_zeros_without_p3() -> None:
    """Classical bits nothing writes read 0, so all-zeros counts are what the circuit gives."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        _run(transpile(qc, SIM))

    run = record_and_analyze(body)
    assert "P3" not in {rule for rule, _ in rules(run)}
    assert run.coverage.checks["P3"].startswith("ok")


def test_measurements_added_to_a_transpiled_circuit_are_part_of_what_p3_checks() -> None:
    """``measure_all()`` on transpile's result is compared with that circuit, not the input."""

    def body() -> None:
        qc = QuantumCircuit(2)
        qc.h(0)
        qc.cx(0, 1)
        isa = transpile(qc, SIM)
        isa.measure_all()
        _run(isa)

    run = record_and_analyze(body)
    assert "P3" not in {rule for rule, _ in rules(run)}
    assert run.coverage.checks["P3"].startswith("ok")


def test_a_circuit_passed_to_append_is_used() -> None:
    """``qc.append(sub.inverse(), ...)`` uses the inverse (found in the LintQ programs)."""

    def body() -> None:
        sub = QuantumCircuit(2)
        sub.h(0)
        sub.cx(0, 1)
        qc = QuantumCircuit(2, 2)
        qc.append(sub, [0, 1])
        qc.append(sub.inverse(), [0, 1])
        qc.measure([0, 1], [0, 1])
        _run(transpile(qc, SIM))

    run = record_and_analyze(body)
    assert "S1" not in [rule for rule, _ in rules(run)]
    assert [use.via for use in run.uses] == ["append", "append"]


def test_x_gates_writing_a_bit_string_are_not_s5() -> None:
    """``qc.x([0, 1])`` then measuring three qubits encodes ``011`` (the Qiskit textbook)."""

    def body() -> None:
        qc = QuantumCircuit(3, 3)
        qc.x([0, 1])
        qc.measure([0, 1, 2], [0, 1, 2])
        _run(qc)

    assert "S5" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_a_qubit_a_condition_skipped_in_the_middle_is_not_s5() -> None:
    """A loop with ``if bit: qc.h(i)`` inside leaves gaps on purpose (BB84 bases)."""

    def body() -> None:
        qc = QuantumCircuit(4, 4)
        for i, bit in enumerate("1011"):
            if bit == "1":
                qc.h(i)
        qc.measure(range(4), range(4))
        _run(qc)

    assert "S5" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_measurements_added_to_a_transpiled_copy_before_its_run_are_not_p6() -> None:
    """``circ = transpile(qc); circ.measure_all(); execute(circ)`` runs the measurements.

    ``execute`` transpiled again, so the run is of a circuit QisDebug first
    saw already holding instructions.
    """

    def body() -> None:
        qc = QuantumCircuit(2)
        qc.h(0)
        qc.cx(0, 1)
        circ = transpile(qc, SIM)
        circ.measure_all()
        _run(transpile(circ, SIM))

    assert "P6" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_a_circuit_measured_again_after_it_ran_is_s4_as_reused() -> None:
    """One circuit reused across a loop runs every earlier turn again; S4 says so."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        for _ in range(2):
            qc.h(0)
            qc.measure(0, 0)
            _run(qc)

    found = [f.message for f in record_and_analyze(body).findings if f.rule == "S4"]
    assert len(found) == 1
    assert "after the circuit ran" in found[0]


def test_a_gate_shown_on_a_unitary_simulator_is_not_s9() -> None:
    """``cx`` on |00⟩ run to print its matrix is a gate demo, not an idle circuit."""
    aer = pytest.importorskip("qiskit_aer")

    def body() -> None:
        qc = QuantumCircuit(2)
        qc.cx(0, 1)
        qc.append(aer.library.SaveUnitary(qc.num_qubits), qc.qubits)
        backend = aer.AerSimulator(method="unitary", shots=1)
        backend.run(transpile(qc, backend)).result().get_unitary()

    assert "S9" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_statevector_probabilities_reported_as_counts_are_not_p3() -> None:
    """get_counts returns the saved state's probabilities for an unmeasured circuit."""
    aer = pytest.importorskip("qiskit_aer")

    def body() -> None:
        qc = QuantumCircuit(2)
        qc.x(0)
        qc.x(1)
        qc.append(aer.library.SaveStatevector(qc.num_qubits), qc.qubits)
        backend = aer.AerSimulator(method="statevector", shots=1)
        counts = backend.run(transpile(qc, backend)).result().get_counts()
        assert counts == {"11": 1.0}

    assert "P3" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_reset_and_save_instructions_after_the_last_measurement_are_not_s3() -> None:
    """Resetting a qubit once it is read, or saving the state, cannot be a misplaced gate."""
    aer = pytest.importorskip("qiskit_aer")

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        qc.reset(1)
        qc.append(aer.library.SaveStatevector(2), [0, 1])
        aer.AerSimulator().run(qc, shots=100, seed_simulator=3).result().get_counts()

    assert "S3" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_single_qubit_gates_that_leave_zero_alone_are_not_s9() -> None:
    """``z`` (or ``t`` then ``tdg``) on ``|0⟩`` is shown on purpose; only controlled gates count."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.t(0)
        qc.tdg(0)
        qc.measure(0, 0)
        _run(qc)

    assert "S9" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_the_all_zeros_input_of_a_truth_table_is_not_s9() -> None:
    """A program that runs one circuit per input means the ``00`` row to read 0."""

    def body() -> None:
        for bits in ("00", "01", "10", "11"):
            qc = QuantumCircuit(3, 1)
            for qubit, bit in enumerate(bits):
                if bit == "1":
                    qc.x(qubit)
            qc.ccx(0, 1, 2)
            qc.measure(2, 0)
            _run(qc)

    assert "S9" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_s9_says_it_had_no_multi_qubit_circuit_when_there_was_none() -> None:
    """A run of single-qubit gates did run; S9's n/a must not say no circuit ran."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.h(0)
        qc.measure(0, 0)
        BasicSimulator().run(qc, shots=10, seed_simulator=1).result().get_counts()

    checks = record_and_analyze(body).coverage.checks
    assert checks["S9"] == "n/a: no circuits with a multi-qubit gate that ran in this run"
