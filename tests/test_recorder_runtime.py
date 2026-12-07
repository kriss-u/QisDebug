"""IBM Runtime primitives: patched on import, recorded like Qiskit's, and never contacting IBM."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from qiskit import QuantumCircuit
from qiskit.providers.fake_provider import GenericBackendV2

from _helpers import record, record_script

import qisdebug
from qisdebug.qiskit.compat import when_imported
from qisdebug.qiskit.hooks import execution

pytest.importorskip("qiskit_ibm_runtime")

RUNTIME_SCRIPT = textwrap.dedent(
    """
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import SparsePauliOp
    from qiskit.transpiler import generate_preset_pass_manager
    from qiskit_ibm_runtime import EstimatorV2, SamplerV2
    from qiskit_ibm_runtime.fake_provider import FakeManilaV2

    device = FakeManilaV2()
    pm = generate_preset_pass_manager(backend=device, optimization_level=1, seed_transpiler=1)
    bell = QuantumCircuit(2)
    bell.h(0)
    bell.cx(0, 1)
    measured = bell.copy()
    measured.measure_all()
    SamplerV2(mode=device).run([pm.run(measured)], shots=200).result()
    isa = pm.run(bell)
    zz = SparsePauliOp("ZZ").apply_layout(isa.layout)
    EstimatorV2(mode=device).run([(isa, zz)]).result()
    """
)


def _bell() -> QuantumCircuit:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure_all()
    return qc


def test_runtime_primitives_imported_after_the_session_starts_are_recorded(
    tmp_path: Path, run_dir: Path
) -> None:
    """A script that imports qiskit_ibm_runtime itself gets its Sampler and Estimator recorded."""
    script = tmp_path / "runtime_script.py"
    script.write_text(RUNTIME_SCRIPT, encoding="utf-8")
    run = qisdebug.load_run(record_script(str(script), tmp_path, run_dir))

    assert run.coverage.hooks["execution.ibm_runtime"] is True
    sampler, estimator = run.executions
    assert sampler.at is not None and estimator.at is not None
    assert (sampler.kind, sampler.at.line) == ("sampler", 15)
    assert (estimator.kind, estimator.at.line) == ("estimator", 18)
    for recorded in (sampler, estimator):
        assert recorded.success is True
        assert recorded.backend.noisy and not recorded.backend.ideal
        assert recorded.backend.name == "fake_manila"
        assert recorded.backend.target is not None and recorded.backend.target.coupling
    assert sampler.backend.cls.startswith(("Sampler(", "SamplerV2("))
    (sampled,) = sampler.items
    assert sampled.shots == 200 and sum((sampled.counts or {}).values()) == 200
    (estimated,) = estimator.items
    assert estimated.evs is not None and len(estimated.evs) == 1
    assert estimated.observables_layout_applied is True


def test_runtime_primitives_already_imported_are_patched_at_session_start() -> None:
    """With qiskit_ibm_runtime imported first, a run on AerSimulator is recorded as ideal."""
    pytest.importorskip("qiskit_aer")
    from qiskit_aer import AerSimulator
    from qiskit_ibm_runtime import SamplerV2

    def body() -> None:
        sampler = SamplerV2(mode=AerSimulator())
        sampler.options.simulator.seed_simulator = 3
        sampler.run([_bell()], shots=100).result()

    run = record(body)
    assert run.coverage.hooks["execution.ibm_runtime"] is True
    (recorded,) = run.executions
    assert recorded.kind == "sampler" and recorded.backend.ideal
    assert sum((recorded.items[0].counts or {}).values()) == 100


def test_the_patches_are_removed_when_the_session_ends() -> None:
    """After the session, SamplerV2.run is the runtime's own method again."""
    from qiskit_ibm_runtime import SamplerV2

    original = SamplerV2.run
    record(lambda: None)
    assert SamplerV2.run is original


def test_a_dry_run_is_passed_through_unrecorded() -> None:
    """A dry run returns mock data, so it reaches the primitive but is not recorded."""
    calls: list[bool] = []

    def run(_self: object, _pubs: object, *, dry_run: bool = False) -> SimpleNamespace:
        calls.append(dry_run)
        return SimpleNamespace(result=lambda: None)

    wrapped = execution._primitive_factory("sampler")(run)  # pylint: disable=protected-access
    recorded = record(lambda: wrapped(object(), [_bell()], dry_run=True))
    assert calls == [True] and not recorded.executions


def test_a_remote_backend_is_described_without_fetching_from_ibm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the name and an already-built target are read; properties are never fetched."""
    from qiskit_ibm_runtime import IBMBackend

    def no_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the hook asked IBM for backend properties")

    monkeypatch.setattr(IBMBackend, "properties", no_network)
    backend = object.__new__(IBMBackend)
    backend.name = "ibm_test"
    primitive = SimpleNamespace(_backend=backend)

    unbuilt = execution._runtime_backend(primitive)  # pylint: disable=protected-access
    assert unbuilt.name == "ibm_test" and unbuilt.target is None
    assert unbuilt.noisy and not unbuilt.ideal

    device = GenericBackendV2(3, coupling_map=[[0, 1], [1, 2]], seed=1)
    backend._target = device.target  # pylint: disable=protected-access
    built = execution._runtime_backend(primitive)  # pylint: disable=protected-access
    assert built.target is not None and built.target.num_qubits == 3


@pytest.fixture(name="watched_module")
def _watched_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """Return the name of a fresh importable module, removed from ``sys.modules`` afterwards."""
    name = "qisdebug_watched_module"
    (tmp_path / f"{name}.py").write_text("VALUE = 7\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, name, raising=False)
    return name


def test_when_imported_calls_back_once_the_module_has_loaded(watched_module: str) -> None:
    """The callback sees the finished module, the loader is untouched, and watching stops."""
    seen: list[int] = []
    when_imported(watched_module, lambda module: seen.append(module.VALUE))
    module = __import__(watched_module)
    assert seen == [7]
    assert type(module.__loader__).__name__ == "SourceFileLoader"
    assert not any(type(f).__name__ == "_AfterImport" for f in sys.meta_path)


def test_when_imported_does_nothing_after_it_is_cancelled(watched_module: str) -> None:
    """A cancelled watch never calls back."""
    seen: list[ModuleType] = []
    stop = when_imported(watched_module, seen.append)
    stop()
    __import__(watched_module)
    assert not seen


def test_a_failing_callback_never_fails_the_import(watched_module: str) -> None:
    """Installing hooks on import must not break the user's import."""

    def broken(_module: ModuleType) -> None:
        raise RuntimeError("hook install failed")

    when_imported(watched_module, broken)
    assert __import__(watched_module).VALUE == 7
