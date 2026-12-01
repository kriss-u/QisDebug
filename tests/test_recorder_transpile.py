"""Transpile hook: passes, snapshots, layout, target and lineage."""

from __future__ import annotations

from qiskit import QuantumCircuit, transpile
from qiskit.providers.fake_provider import GenericBackendV2
from qiskit.transpiler import generate_preset_pass_manager

from _helpers import record

from qisdebug.qiskit.convert import circuit_from_b64


def _ghz() -> QuantumCircuit:
    qc = QuantumCircuit(3, name="ghz")
    qc.h(0)
    qc.cx(0, 1)
    qc.cx(1, 2)
    return qc


def test_single_transpile_records_passes_layout_target_and_lineage() -> None:
    """A device transpile records passes, the device coupling, the layout and a lineage edge."""
    device = GenericBackendV2(3, coupling_map=[[0, 1], [1, 0], [1, 2], [2, 1]], seed=1)
    holder: list[QuantumCircuit] = []

    def body() -> None:
        qc = _ghz()
        holder.append(transpile(qc, device, seed_transpiler=3))
        qc.x(0)

    run = record(body)
    (record_,) = run.transpiles
    source = next(p for p in run.programs if p.id == record_.input)
    assert source.name == "ghz"
    assert record_.input == source.id and record_.input_version == 3
    assert source.ops_recorded == 4
    assert record_.passes and any(p.changed for p in record_.passes)
    assert all(p.circuit_b64 is None for p in record_.passes if not p.changed)
    assert record_.target is not None and record_.target.coupling == [
        (0, 1),
        (1, 0),
        (1, 2),
        (2, 1),
    ]
    assert record_.layout is not None and len(record_.layout.initial) == 3
    assert record_.output_b64 is not None
    assert circuit_from_b64(record_.output_b64).count_ops() == holder[0].count_ops()
    (edge,) = [e for e in run.lineage if e.via == "transpile"]
    assert edge.parent == source.id and edge.child == record_.output and edge.parent_version == 3


def test_a_preset_pass_manager_run_records_the_target_it_was_built_for() -> None:
    """``generate_preset_pass_manager(backend=...).run`` records the backend's target."""
    device = GenericBackendV2(3, coupling_map=[[0, 1], [1, 2]], seed=1)

    def body() -> None:
        import qiskit.transpiler

        manager = qiskit.transpiler.generate_preset_pass_manager(
            optimization_level=1, backend=device, seed_transpiler=3
        )
        manager.run(_ghz())

    (record_,) = record(body).transpiles
    assert record_.target is not None and record_.target.num_qubits == 3
    assert record_.target.coupling == [(0, 1), (1, 2)]


def test_a_preset_pass_manager_from_bases_records_them() -> None:
    """Built from ``basis_gates`` and ``coupling_map``, the target is those two."""

    def body() -> None:
        import qiskit.transpiler

        manager = qiskit.transpiler.generate_preset_pass_manager(
            1, basis_gates=["cx", "rz", "sx", "x"], coupling_map=[[0, 1], [1, 2]]
        )
        manager.run(_ghz())

    (record_,) = record(body).transpiles
    assert record_.target is not None
    assert record_.target.basis is not None and "cx" in record_.target.basis


def test_generate_preset_pass_manager_is_restored_after_the_session() -> None:
    """Every namespace holds Qiskit's own function again once the session ends."""
    import qiskit
    import qiskit.transpiler

    record(lambda: None)
    assert qiskit.transpiler.generate_preset_pass_manager is generate_preset_pass_manager
    assert qiskit.generate_preset_pass_manager is generate_preset_pass_manager


def test_transpile_internals_are_not_recorded_as_user_construction() -> None:
    """Circuits the pass manager builds internally do not appear as programs."""
    run = record(lambda: transpile(_ghz(), basis_gates=["rz", "sx", "cx"], seed_transpiler=1))
    names = sorted(p.name or "" for p in run.programs)
    assert names == ["ghz", "ghz"]
    assert run.transpiles[0].target is not None and run.transpiles[0].target.basis == [
        "cx",
        "rz",
        "sx",
    ]


def test_batched_transpile_records_each_circuit_without_passes() -> None:
    """transpile([a, b]) records one entry per circuit, marked batched, with no per-pass detail."""
    run = record(
        lambda: transpile([_ghz(), _ghz()], basis_gates=["rz", "sx", "cx"], seed_transpiler=1)
    )
    assert len(run.transpiles) == 2
    assert all(t.batched and not t.passes and t.output for t in run.transpiles)
