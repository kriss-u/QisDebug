"""Recording execution on backends and primitives, without changing what runs.

The wrappers record the call (what circuit version, which backend and
target, the shots and seeds) and pass the user's arguments through
untouched. Results are recorded when the user reads ``job.result()``.

Only the outermost ``run`` is recorded. ``GenericBackendV2.run`` delegates to
an inner simulator, and the ``Backend*V2`` primitives call ``backend.run`` on
a worker thread; the reentry guard covers the first, and the second is never
recorded because a worker thread has no user frame to attribute it to.

The IBM Runtime primitives are patched when the user's program imports
``qiskit_ibm_runtime``, not at session start, since importing it costs about
half a second. A dry run returns mock data and is passed through unrecorded.
"""

from __future__ import annotations

import functools
import sys
import time
from collections.abc import Callable, Mapping
from typing import Any, Literal

import numpy as np

from ...core import patches
from ...core.model import Backend, Execution, ExecItem
from ...core.recorder import new_id
from .. import compat, convert
from . import HookContext, Reentry, active

RESULT_TAG = "_qisdebug_execution"
PUB_TAG = "_qisdebug_pub"
BITS_TAG = "_qisdebug_bits"
LAYOUT_TAG = "_qisdebug_layout_applied"
OBSERVABLES = (
    ("qiskit.quantum_info.operators.symplectic.sparse_pauli_op", "SparsePauliOp"),
    ("qiskit.quantum_info", "SparseObservable"),
)
_mapped: dict[int, Any] = {}
Kind = Literal["backend", "sampler", "estimator"]

BACKENDS = (
    ("qiskit.providers.basic_provider.basic_simulator", "BasicSimulator"),
    ("qiskit.providers.fake_provider.generic_backend_v2", "GenericBackendV2"),
    ("qiskit_aer.backends.aerbackend", "AerBackend"),
)
PRIMITIVES: tuple[tuple[str, str, Kind], ...] = (
    ("qiskit.primitives", "StatevectorSampler", "sampler"),
    ("qiskit.primitives", "StatevectorEstimator", "estimator"),
    ("qiskit.primitives", "BackendSamplerV2", "sampler"),
    ("qiskit.primitives", "BackendEstimatorV2", "estimator"),
    ("qiskit_aer.primitives", "SamplerV2", "sampler"),
    ("qiskit_aer.primitives", "EstimatorV2", "estimator"),
)
RUNTIME_MODULE = "qiskit_ibm_runtime"
RUNTIME_PRIMITIVES: tuple[tuple[str, Kind], ...] = (
    ("SamplerV2", "sampler"),
    ("EstimatorV2", "estimator"),
)
IDEAL = frozenset(
    {
        "BasicSimulator",
        "StatevectorSampler",
        "StatevectorEstimator",
        "AerSimulator",
        "QasmSimulator",
        "StatevectorSimulator",
        "UnitarySimulator",
    }
)
OPTION_KEYS = ("shots", "seed_simulator", "method", "memory", "seed")


def install(resolve: Callable[[str, str], Any]) -> tuple[bool, list[str]]:
    """Patch every backend and primitive that is importable; return whether any applied."""
    applied = False
    missing: list[str] = []
    for module, name in BACKENDS:
        owner = resolve(module, name)
        if owner is None:
            continue
        if patches.patch(owner, "run", _backend_wrapper):
            applied = True
        else:
            missing.append(f"{name}.run")
    for module, name, kind in PRIMITIVES:
        owner = resolve(module, name)
        if owner is None:
            continue
        if patches.patch(owner, "run", _primitive_factory(kind)):
            applied = True
        else:
            missing.append(f"{name}.run")
    _mapped.clear()
    for module, name in OBSERVABLES:
        owner = resolve(module, name)
        if owner is not None and not patches.patch(owner, "apply_layout", _apply_layout_wrapper):
            missing.append(f"{name}.apply_layout")
    return applied, missing


def install_runtime(module: Any) -> tuple[bool, list[str]]:
    """Patch the IBM Runtime primitives in the imported ``qiskit_ibm_runtime`` module."""
    applied = False
    missing: list[str] = []
    for name, kind in RUNTIME_PRIMITIVES:
        owner = getattr(module, name, None)
        if patches.patch(owner, "run", _primitive_factory(kind, _runtime_backend)):
            applied = True
        else:
            missing.append(f"{RUNTIME_MODULE}.{name}.run")
    return applied, missing


def _apply_layout_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    """Mark observables produced by ``apply_layout`` so check S7 can tell mapped from unmapped."""

    @functools.wraps(original)
    def apply_layout(self: Any, *args: Any, **kwargs: Any) -> Any:
        result = original(self, *args, **kwargs)
        if active() is not None:
            try:
                setattr(result, LAYOUT_TAG, True)
            except (AttributeError, TypeError):
                _mapped[id(result)] = result
        return result

    return apply_layout


def layout_applied(observable: Any) -> bool:
    """Return whether ``observable`` came from ``apply_layout`` during this session."""
    return bool(getattr(observable, LAYOUT_TAG, False)) or id(observable) in _mapped


def describe_backend(backend: Any, run_options: dict[str, Any] | None = None) -> Backend:
    """Return what the run model needs to know about ``backend``.

    A noise model passed to ``run`` itself makes the run noisy, as one set
    on the backend does.
    """
    cls = type(backend).__name__
    noise_model = (run_options or {}).get("noise_model", _option(backend, "noise_model"))
    noisy = noise_model is not None or cls == "GenericBackendV2"
    name = convert.backend_name(backend)
    target = convert.target_of(backend, name)
    runs = _simulator_gates(backend) if noise_model is not None else None
    if target is not None and target.coupling is None and runs:
        target = target.model_copy(update={"basis": sorted(set(target.basis) | runs)})
    return Backend(
        name=name,
        cls=f"{type(backend).__module__}.{type(backend).__qualname__}",
        target=target,
        ideal=cls in IDEAL and not noisy,
        noisy=noisy,
        noise_gates=_noise_gates(noise_model),
    )


def _simulator_gates(backend: Any) -> set[str] | None:
    """Return the gates an Aer simulator runs with its method, if ``backend`` is one.

    A noise model narrows an ``AerSimulator``'s target to the noise model's
    basis gates, yet the simulator still runs every gate its method supports,
    so the narrowed target would report gates it runs as unsupported. Only
    a simulator without a coupling map is widened: one made with
    ``from_backend`` stands for its device, gates included.
    """
    if not type(backend).__module__.startswith("qiskit_aer"):
        return None
    basis = compat.resolve("qiskit_aer.backends.backend_utils", "BASIS_GATES")
    method = _option(backend, "method")
    if not isinstance(basis, Mapping) or method not in basis:
        return None
    return {str(gate) for gate in basis[method]}


def _noise_gates(noise_model: Any) -> dict[str, int | None] | None:
    """Return the instructions a noise model adds quantum errors to, with their qubit counts.

    ``measure`` is left out: it stands for readout errors as much as for
    errors on the measurement itself. The qubit count is None for a name
    that is not a standard gate.
    """
    names = getattr(noise_model, "noise_instructions", None)
    if names is None:
        return None
    from qiskit.circuit.library import get_standard_gate_name_mapping

    standard = get_standard_gate_name_mapping()
    return {
        str(name): getattr(standard.get(str(name)), "num_qubits", None)
        for name in names
        if name != "measure"
    }


def _option(backend: Any, key: str) -> Any:
    options = getattr(backend, "options", None)
    if options is None:
        return None
    try:
        return getattr(options, key, None)
    except AttributeError:
        return None


def _options(backend: Any, kwargs: dict[str, Any]) -> dict[str, float | int | str | bool | None]:
    found: dict[str, float | int | str | bool | None] = {}
    for key in OPTION_KEYS:
        value = kwargs.get(key, _option(backend, key))
        if isinstance(value, (bool, int, float, str)) or value is None:
            if value is not None:
                found[key] = value
    found["noise_model"] = kwargs.get("noise_model", _option(backend, "noise_model")) is not None
    return found


def _item(context: HookContext, circuit: Any, at: Any, shots: int | None) -> ExecItem:
    program_id = context.ensure_program(circuit, at)
    with context.recorder.suspended():
        circuit_b64 = convert.qpy_b64(circuit)
    source = _transpile_source(context, program_id)
    return ExecItem(
        program=program_id,
        version=context.recorder.version(program_id),
        source_version=None if source is None else context.recorder.version(source),
        circuit_b64=circuit_b64,
        shots=shots,
    )


def _transpile_source(context: HookContext, program_id: str) -> str | None:
    """Return the program transpiled into ``program_id``, looking through copies of it."""
    current: str | None = program_id
    while current is not None:
        source = context.recorder.parent_of(current, "transpile")
        if source is not None:
            return source
        current = context.recorder.parent_of(current, "copy")
    return None


def _backend_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def run(self: Any, run_input: Any, *args: Any, **kwargs: Any) -> Any:
        context = active()
        if context is None:
            return original(self, run_input, *args, **kwargs)
        # Fast frame access; inspect.stack() reads every frame's source.
        frame = sys._getframe(1)  # pylint: disable=protected-access
        site = context.site(frame)
        circuits = list(run_input) if isinstance(run_input, (list, tuple)) else [run_input]
        if site is None or not all(hasattr(c, "data") for c in circuits):
            return original(self, run_input, *args, **kwargs)
        with Reentry():
            record: Execution | None = None
            try:
                options = _options(self, kwargs)
                shots = options.get("shots")
                record = context.recorder.add_execution(
                    Execution(
                        id=new_id(),
                        kind="backend",
                        at=site[0],
                        backend=describe_backend(self, kwargs),
                        options=options,
                        items=[
                            _item(context, c, site[0], shots if isinstance(shots, int) else None)
                            for c in circuits
                        ],
                    )
                )
            except Exception as error:  # never let recording stop the user's job
                context.recorder.hook_error("execution", error)
            started = time.perf_counter()
            with context.recorder.suspended():
                job = original(self, run_input, *args, **kwargs)
            if record is not None:
                _intercept_backend_result(context, job, record, circuits, started)
        return job

    return run


def _intercept_backend_result(
    context: HookContext, job: Any, record: Execution, circuits: list[Any], started: float
) -> None:
    original_result = getattr(job, "result", None)
    if original_result is None:
        return
    state = {"done": False}

    @functools.wraps(original_result)
    def result(*args: Any, **kwargs: Any) -> Any:
        try:
            outcome = original_result(*args, **kwargs)
        except BaseException as error:
            if not state["done"]:
                state["done"] = True
                record.success = False
                record.error = f"{type(error).__name__}: {error}"[:300]
            raise
        if not state["done"]:
            state["done"] = True
            try:
                _ingest_backend_result(outcome, record, circuits, started)
                setattr(
                    outcome, RESULT_TAG, (record.id, [convert.program_id_of(c) for c in circuits])
                )
            except Exception as error:  # a result we can't read is a gap, not a crash
                context.recorder.hook_error("execution", error)
        return outcome

    job.result = result


def _ingest_backend_result(
    outcome: Any, record: Execution, circuits: list[Any], started: float
) -> None:
    record.success = bool(getattr(outcome, "success", True))
    record.duration = float(getattr(outcome, "time_taken", 0.0) or (time.perf_counter() - started))
    for index, (item, circuit) in enumerate(zip(record.items, circuits)):
        try:
            counts = {str(k): int(v) for k, v in dict(outcome.get_counts(index)).items()}
        except Exception:  # a result without counts (for example a statevector run)
            continue
        item.counts = counts
        _, cregs = convert.registers(circuit)
        item.counts_by_register = convert.split_counts(counts, cregs)
        item.shots = item.shots or sum(counts.values())


def _primitive_factory(
    kind: Kind, describe: Callable[[Any], Backend] | None = None
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    describe_primitive = describe or _primitive_backend

    def factory(original: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(original)
        def run(self: Any, pubs: Any, *args: Any, **kwargs: Any) -> Any:
            context = active()
            if context is None or kwargs.get("dry_run"):
                return original(self, pubs, *args, **kwargs)
            # Fast frame access; inspect.stack() reads every frame's source.
            frame = sys._getframe(1)  # pylint: disable=protected-access
            site = context.site(frame)
            if site is None:
                return original(self, pubs, *args, **kwargs)
            try:
                pubs = list(pubs)
            except TypeError:
                return original(self, pubs, *args, **kwargs)
            with Reentry():
                record: Execution | None = None
                try:
                    record = context.recorder.add_execution(
                        Execution(
                            id=new_id(),
                            kind=kind,
                            at=site[0],
                            backend=describe_primitive(self),
                            options={
                                k: v
                                for k, v in kwargs.items()
                                if isinstance(v, (int, float, str, bool))
                            },
                            items=_with_precision(
                                self,
                                kind,
                                [_pub_item(context, pub, kind, site[0], kwargs) for pub in pubs],
                            ),
                        )
                    )
                except Exception as error:  # never let recording stop the user's job
                    context.recorder.hook_error("execution", error)
                started = time.perf_counter()
                with context.recorder.suspended():
                    job = original(self, pubs, *args, **kwargs)
                if record is not None:
                    _intercept_primitive_result(context, job, record, kind, started)
            return job

        return run

    return factory


def _primitive_backend(primitive: Any) -> Backend:
    inner = getattr(primitive, "backend", None) or getattr(primitive, "_backend", None)
    if inner is not None and not callable(inner):
        run_options = _option(primitive, "run_options")
        described = describe_backend(inner, run_options if isinstance(run_options, dict) else None)
        return described.model_copy(update={"cls": f"{type(primitive).__name__}({described.cls})"})
    cls = type(primitive).__name__
    return Backend(
        name=cls,
        cls=f"{type(primitive).__module__}.{type(primitive).__qualname__}",
        ideal=cls in IDEAL,
    )


def _runtime_backend(primitive: Any) -> Backend:
    """Describe what an IBM Runtime primitive runs on, without contacting IBM.

    A remote ``IBMBackend`` builds its target from properties it fetches over
    the network, so only a target it has already built is used. A fake
    device runs with that device's noise.
    """
    cls = f"{type(primitive).__module__}.{type(primitive).__qualname__}"
    inner = getattr(primitive, "_backend", None)
    if inner is None:
        return Backend(name=type(primitive).__name__, cls=cls, noisy=True)
    remote = getattr(sys.modules.get(RUNTIME_MODULE), "IBMBackend", None)
    if isinstance(remote, type) and isinstance(inner, remote):
        name = convert.backend_name(inner)
        described = Backend(
            name=name,
            cls=f"{type(inner).__module__}.{type(inner).__qualname__}",
            target=convert.target_of(getattr(inner, "_target", None), name),
            noisy=True,
        )
    else:
        described = describe_backend(inner)
        described = described.model_copy(update={"noisy": described.noisy or not described.ideal})
    return described.model_copy(update={"cls": f"{type(primitive).__name__}({described.cls})"})


def _pub_item(
    context: HookContext, pub: Any, kind: Kind, at: Any, kwargs: dict[str, Any]
) -> ExecItem:
    circuit = _pub_circuit(pub)
    item = _item(context, circuit, at, None) if circuit is not None else ExecItem()
    try:
        if kind == "sampler":
            from qiskit.primitives.containers.sampler_pub import SamplerPub

            coerced = SamplerPub.coerce(pub, kwargs.get("shots"))
            item.shots = coerced.shots
        else:
            from qiskit.primitives.containers.estimator_pub import EstimatorPub

            item.observables_layout_applied = _observables_mapped(pub)
            coerced = EstimatorPub.coerce(pub, kwargs.get("precision"))
            item.precision = coerced.precision
            item.observables_shape = list(coerced.observables.shape)
            item.bindings_shape = list(coerced.parameter_values.shape)
            item.observables = [
                {str(k): float(v) for k, v in dict(term).items()}
                for term in np.asarray(coerced.observables.tolist(), dtype=object).ravel()
            ]
        if coerced.circuit.num_parameters:
            parameters = list(coerced.circuit.parameters)
            values = np.asarray(coerced.parameter_values.as_array(parameters), dtype=float)
            item.parameter_values = values.reshape(-1, coerced.circuit.num_parameters).tolist()
            item.positional_binding = _positional(pub, 1 if kind == "sampler" else 2)
            item.parameter_order = [str(p.name) for p in parameters]
    except Exception as error:  # an unusual PUB shape; the circuit is still recorded
        context.recorder.hook_error("execution", error)
    return item


def _default_precision(primitive: Any) -> float | None:
    """Return the precision an Estimator uses when a run names none, or None if unknown.

    IBM Runtime's ``default_shots`` takes the place of its precision.
    """
    options = getattr(primitive, "options", None)
    shots = getattr(options, "default_shots", None)
    if isinstance(shots, int) and shots > 0:
        return float(shots) ** -0.5
    for value in (
        getattr(primitive, "_default_precision", None),
        getattr(options, "default_precision", None),
    ):
        if isinstance(value, (int, float)):
            return float(value)
    return None


def _with_precision(primitive: Any, kind: Kind, items: list[ExecItem]) -> list[ExecItem]:
    """Give an Estimator's items that name no precision the one ``primitive`` uses."""
    if kind == "estimator":
        for item in items:
            if item.precision is None:
                item.precision = _default_precision(primitive)
    return items


def _positional(pub: Any, position: int) -> bool | None:
    """Return whether a PUB tuple's parameter values are a plain sequence, bound by position.

    A mapping or a ``BindingsArray`` names its parameters. A PUB object
    (``SamplerPub``) holds values already coerced, so how they were given
    cannot be told.
    """
    if not isinstance(pub, (tuple, list)) or len(pub) <= position:
        return None
    from qiskit.primitives.containers.bindings_array import BindingsArray

    values = pub[position]
    if values is None:
        return None
    return not isinstance(values, (Mapping, BindingsArray))


def _observables_mapped(pub: Any) -> bool:
    """Return whether every observable object in an Estimator PUB came from ``apply_layout``."""
    raw = (
        pub[1]
        if isinstance(pub, (tuple, list)) and len(pub) > 1
        else getattr(pub, "observables", None)
    )
    flat = list(np.asarray(raw, dtype=object).ravel()) if isinstance(raw, (list, tuple)) else [raw]
    return bool(flat) and all(layout_applied(observable) for observable in flat)


def _pub_circuit(pub: Any) -> Any | None:
    if hasattr(pub, "data") and hasattr(pub, "num_qubits"):
        return pub
    circuit = getattr(pub, "circuit", None)
    if circuit is not None and hasattr(circuit, "data"):
        return circuit
    if isinstance(pub, (tuple, list)) and pub and hasattr(pub[0], "data"):
        return pub[0]
    return None


def _intercept_primitive_result(
    context: HookContext, job: Any, record: Execution, kind: Kind, started: float
) -> None:
    original_result = getattr(job, "result", None)
    if original_result is None:
        return
    state = {"done": False}

    @functools.wraps(original_result)
    def result(*args: Any, **kwargs: Any) -> Any:
        try:
            outcome = original_result(*args, **kwargs)
        except BaseException as error:
            if not state["done"]:
                state["done"] = True
                record.success = False
                record.error = f"{type(error).__name__}: {error}"[:300]
            raise
        if not state["done"]:
            state["done"] = True
            try:
                record.success = True
                record.duration = time.perf_counter() - started
                for index, item in enumerate(record.items):
                    _ingest_pub(outcome[index], item, kind)
                    if kind == "sampler":
                        _tag_pub(outcome[index], record.id, index)
            except Exception as error:  # a result we can't read is a gap, not a crash
                context.recorder.hook_error("execution", error)
        return outcome

    job.result = result


def _tag_pub(pub_result: Any, execution_id: str, index: int) -> None:
    """Mark a Sampler PUB result and each register's bits with the run they came from.

    The results hook reads these marks to record which counts keys the
    user's code looks up (check C1).
    """
    _mark(pub_result, PUB_TAG, (execution_id, index))
    for name, bits in pub_result.data.items():
        _mark(bits, BITS_TAG, (execution_id, index, str(name)))


def _mark(target: Any, attribute: str, tag: tuple[Any, ...]) -> None:
    try:
        setattr(target, attribute, tag)
    except (AttributeError, TypeError):
        pass


def _ingest_pub(pub_result: Any, item: ExecItem, kind: Kind) -> None:
    data = pub_result.data
    if kind == "estimator":
        item.evs = [float(v) for v in np.asarray(data.evs, dtype=float).ravel()]
        stds = getattr(data, "stds", None)
        if stds is not None:
            item.stds = [float(v) for v in np.asarray(stds, dtype=float).ravel()]
        return
    by_register: dict[str, dict[str, int]] = {}
    for name, value in data.items():
        get_counts = getattr(value, "get_counts", None)
        if callable(get_counts):
            counts: Any = get_counts()
            by_register[str(name)] = {str(k): int(v) for k, v in dict(counts).items()}
    item.counts_by_register = by_register or None
    joined = pub_result.join_data()
    item.counts = {str(k): int(v) for k, v in dict(joined.get_counts()).items()}
    item.shots = int(joined.num_shots)
