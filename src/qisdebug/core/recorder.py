"""In-memory recording for one session.

Hooks call into a :class:`Recorder` while the user's program runs. Ops, the
high-volume record, are kept as small slotted records; everything is turned
into the validated models of :mod:`.model` once, by :meth:`Recorder.build_run`
at the end of the session. All mutation happens under one lock, because user
code may build circuits on several threads.
"""

from __future__ import annotations

import threading
import time
import uuid
import weakref
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, NamedTuple, TypeVar

from pydantic import BaseModel

from .model import (
    Assertion,
    ComparisonNote,
    Coverage,
    Execution,
    ExportNote,
    HookError,
    IgnoreComment,
    Lineage,
    Manifest,
    MarginalNote,
    Op,
    OperatorBinding,
    OpOrigin,
    ParamValue,
    PauliNote,
    Program,
    ProgramSpec,
    Read,
    RenameNote,
    Run,
    SourceLoc,
    StateRead,
    Transpile,
    Use,
)

MAX_HOOK_ERRORS = 50

Observed = (
    Read
    | StateRead
    | Use
    | Assertion
    | PauliNote
    | ComparisonNote
    | RenameNote
    | OperatorBinding
    | MarginalNote
    | ExportNote
)
# The kind subscribers are told for each observed record.
KINDS: dict[type, str] = {
    Read: "read",
    StateRead: "read",
    Use: "use",
    Assertion: "assertion",
    PauliNote: "pauli",
    ComparisonNote: "comparison",
    RenameNote: "rename",
    OperatorBinding: "operator_binding",
    MarginalNote: "marginal",
    ExportNote: "export",
}
Record = TypeVar("Record", bound=BaseModel)


def new_id() -> str:
    """Return a short random id for a program, transpile or execution."""
    return uuid.uuid4().hex[:12]


class OpRecord(NamedTuple):
    """One appended instruction, before conversion to :class:`~.model.Op`.

    ``position`` and ``call`` are assigned by :meth:`Recorder.add_ops`; hooks
    pass 0 and leave ``call`` out. (A namedtuple field cannot be called
    ``index``: that would shadow ``tuple.index``.)
    """

    program: str
    position: int
    name: str
    qubits: tuple[int, ...]
    clbits: tuple[int, ...]
    params: tuple[ParamValue, ...]
    at: SourceLoc | None
    callers: tuple[SourceLoc, ...]
    origin: OpOrigin
    call: int = 0


@dataclass(slots=True)
class ProgramRecord:
    """A tracked program and what is needed to check its op count at the end."""

    model: Program
    baseline: int
    probe: Callable[[], int | None] | None = None
    version: int = 0


@dataclass
class _Observed:
    """What the user's code did with circuits, results and operators: lookups, uses, assertions."""

    records: dict[type, list[Any]] = field(default_factory=dict)

    def add(self, record: Observed) -> str:
        """File ``record`` under its type and return its kind, for subscribers."""
        self.records.setdefault(type(record), []).append(record)
        return KINDS[type(record)]

    def of(self, kind: type[Record]) -> list[Record]:
        """Return the records of one type, in the order they were made."""
        return list(self.records.get(kind, []))


@dataclass
class _State:
    """Everything the recorder accumulates."""

    programs: dict[str, ProgramRecord] = field(default_factory=dict)
    ops: list[OpRecord] = field(default_factory=list)
    lineage: list[Lineage] = field(default_factory=list)
    transpiles: list[Transpile] = field(default_factory=list)
    executions: list[Execution] = field(default_factory=list)
    observed: _Observed = field(default_factory=_Observed)


class Recorder:
    """Thread-safe store for what the hooks observe during one session."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._state = _State()
        self._coverage = Coverage()
        self._local = threading.local()
        self._subscribers: list[Callable[[str, Any], None]] = []
        self.started = time.time()

    @contextmanager
    def suspended(self) -> Generator[None, None, None]:
        """Stop recording on this thread for the duration of the block."""
        self._local.depth = getattr(self._local, "depth", 0) + 1
        try:
            yield
        finally:
            self._local.depth -= 1

    def is_suspended(self) -> bool:
        """Return whether recording is suspended on this thread."""
        return getattr(self._local, "depth", 0) > 0

    def subscribe(self, callback: Callable[[str, Any], None]) -> None:
        """Call ``callback(kind, record)`` for every record added from now on."""
        with self._lock:
            self._subscribers.append(callback)

    def _notify(self, kind: str, record: Any) -> None:
        for callback in self._subscribers:
            try:
                callback(kind, record)
            except Exception as error:  # a subscriber must never break recording
                self.hook_error("subscriber", error)

    def add_program(
        self,
        spec: ProgramSpec,
        baseline: int,
        live: Any = None,
        measure: Callable[[Any], int] | None = None,
    ) -> str:
        """Start tracking a program; ``live``/``measure`` let its op count be checked at the end."""
        program_id = new_id()
        probe: Callable[[], int | None] | None = None
        if live is not None and measure is not None:
            reference = weakref.ref(live)

            def probe_count() -> int | None:
                target = reference()
                return None if target is None else measure(target)

            probe = probe_count
        model = Program(id=program_id, **spec.model_dump())
        with self._lock:
            self._state.programs[program_id] = ProgramRecord(model, baseline, probe)
        self._notify("program", model)
        return program_id

    def has_program(self, program_id: str) -> bool:
        """Return whether ``program_id`` is tracked by this session."""
        with self._lock:
            return program_id in self._state.programs

    def resize_program(self, program_id: str, spec: ProgramSpec) -> None:
        """Update a program's width and registers after the user added bits."""
        with self._lock:
            record = self._state.programs.get(program_id)
            if record is not None:
                record.model.num_qubits = spec.num_qubits
                record.model.num_clbits = spec.num_clbits
                record.model.qregs = spec.qregs
                record.model.cregs = spec.cregs

    def version(self, program_id: str) -> int:
        """Return ``program_id``'s length as recorded so far, in the units of an op's ``index``.

        That is the instructions the circuit held when it was first seen plus
        the ops recorded on it since, so ``op.index < version`` selects the
        ops present at that moment even for a circuit first seen non-empty,
        such as a transpiled copy.
        """
        with self._lock:
            record = self._state.programs.get(program_id)
            return 0 if record is None else record.baseline + record.version

    def add_ops(self, program_id: str, ops: list[OpRecord]) -> None:
        """Append ops to a program; their ``index`` is assigned here."""
        if not ops:
            return
        with self._lock:
            record = self._state.programs.get(program_id)
            if record is None:
                return
            start = record.baseline + record.version
            call = len(self._state.ops) + 1
            indexed = [
                op._replace(position=start + offset, call=call) for offset, op in enumerate(ops)
            ]
            record.version += len(indexed)
            self._state.ops.extend(indexed)
        for op in indexed:
            self._notify("op", op)

    def add_lineage(self, edge: Lineage) -> None:
        """Record that one program was derived from another."""
        with self._lock:
            self._state.lineage.append(edge)
        self._notify("lineage", edge)

    def parent_of(self, child_id: str, via: str) -> str | None:
        """Return the program ``child_id`` was derived from through ``via``, if any."""
        with self._lock:
            for edge in reversed(self._state.lineage):
                if edge.child == child_id and edge.via == via:
                    return edge.parent
        return None

    def transpile_source(self, program_id: str) -> str | None:
        """Return the program transpiled into ``program_id``, looking through copies and binds."""
        with self._lock:
            edges = {edge.child: edge for edge in self._state.lineage}
        edge = edges.get(program_id)
        while edge is not None and edge.same_gates:
            edge = edges.get(edge.parent)
        return edge.parent if edge is not None and edge.via == "transpile" else None

    def add_transpile(self, record: Transpile) -> Transpile:
        """Record a pass-manager run; the caller may keep filling in ``record``."""
        with self._lock:
            self._state.transpiles.append(record)
        self._notify("transpile", record)
        return record

    def add_execution(self, record: Execution) -> Execution:
        """Record a run call; the caller fills in results when they arrive."""
        with self._lock:
            self._state.executions.append(record)
        self._notify("execution", record)
        return record

    def observe(self, record: Observed) -> None:
        """Record something the user's code did with a circuit, a result or an operator.

        That is a counts key or statevector it read from a result, a circuit
        it handed on (``Statevector(qc)``), an expectation from an
        ``assert_*`` call, a Pauli whose phase may not be the one it meant, a
        ``==`` that called equivalent objects different, a standard gate it
        renamed, values it gave an operator as a list, a marginal it took, or
        a circuit it wrote to a file format.
        """
        with self._lock:
            kind = self._state.observed.add(record)
        self._notify(kind, record)

    def assertion_count(self) -> int:
        """Return how many assertions have been recorded."""
        with self._lock:
            return len(self._state.observed.of(Assertion))

    def hook_error(self, hook: str, error: BaseException) -> None:
        """Record an exception a hook swallowed, so the gap shows in coverage."""
        message = f"{type(error).__name__}: {error}"[:300]
        with self._lock:
            errors = self._coverage.hook_errors
            if len(errors) < MAX_HOOK_ERRORS:
                errors.append(HookError(hook=hook, message=message))

    def set_hooks(self, hooks: dict[str, bool], missing: list[str]) -> None:
        """Record which hook layers attached and which patch targets were missing."""
        with self._lock:
            self._coverage.hooks = dict(hooks)
            self._coverage.missing_targets = list(missing)

    def add_hooks(self, hooks: dict[str, bool], missing: list[str]) -> None:
        """Add hook layers that attached after the session started, such as on a later import."""
        with self._lock:
            self._coverage.hooks.update(hooks)
            self._coverage.missing_targets.extend(missing)

    def build_run(self, manifest: Manifest, ignores: Sequence[IgnoreComment] = ()) -> Run:
        """Convert everything recorded, and the files' ignore comments, into a validated run."""
        with self._lock:
            state = self._state
            coverage = self._coverage.model_copy(deep=True)
            programs = []
            for program_id, record in state.programs.items():
                record.model.ops_recorded = record.version
                programs.append(record.model)
                if record.probe is not None:
                    actual = record.probe()
                    if actual is not None:
                        coverage.op_count_match[program_id] = (
                            actual == record.baseline + record.version
                        )
            ops = [
                Op(
                    program=op.program,
                    index=op.position,
                    name=op.name,
                    qubits=list(op.qubits),
                    clbits=list(op.clbits),
                    params=list(op.params),
                    at=op.at,
                    callers=list(op.callers),
                    origin=op.origin,
                    call=op.call,
                )
                for op in state.ops
            ]
            return Run(
                manifest=manifest,
                programs=programs,
                lineage=list(state.lineage),
                ops=ops,
                transpiles=list(state.transpiles),
                executions=list(state.executions),
                reads=state.observed.of(Read),
                state_reads=state.observed.of(StateRead),
                uses=state.observed.of(Use),
                paulis=state.observed.of(PauliNote),
                comparisons=state.observed.of(ComparisonNote),
                renames=state.observed.of(RenameNote),
                operator_bindings=state.observed.of(OperatorBinding),
                marginals=state.observed.of(MarginalNote),
                exports=state.observed.of(ExportNote),
                assertions=state.observed.of(Assertion),
                ignores=list(ignores),
                coverage=coverage,
            )
