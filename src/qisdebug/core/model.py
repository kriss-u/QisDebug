"""The run model: everything one recording session captured, as validated data.

These models are what a ``.qdrun`` file holds (see :mod:`.runfile`) and what
every surface reads. They contain only plain data -- names, integer indices,
numbers, strings and base64 circuit bytes -- so the core never depends on an
SDK's types. The recorder builds them once, at the end of a session, from its
lightweight in-memory records.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 10

Severity = Literal["problem", "warning"]
Group = Literal["structure", "pipeline", "results", "expectations"]
GROUP_TITLES: dict[str, str] = {
    "structure": "Circuit structure",
    "pipeline": "What ran",
    "results": "Reading results",
    "expectations": "Your expectations",
}
GROUP_ORDER: tuple[str, ...] = tuple(GROUP_TITLES)
GROUP_LETTERS: dict[str, Group] = {
    "S": "structure",
    "P": "pipeline",
    "C": "results",
    "E": "expectations",
}


def group_of(rule: str) -> Group:
    """Return the group a check belongs to, from the first letter of its id (S, P, C, E)."""
    return GROUP_LETTERS.get(rule[:1], "structure")
Stage = Literal["built", "transpiled", "executed"]
LineageVia = Literal[
    "copy",
    "assign_parameters",
    "compose",
    "inverse",
    "power",
    "remove_final_measurements",
    "transpile",
    "from_qasm_str",
    "from_qasm_file",
    "from_instructions",
]
ParamValue = float | str
OpOrigin = Literal["append", "compose", "derived"]
AssertionKind = Literal["state", "distribution", "equivalent"]
PauliNoteKind = Literal["phase", "selection"]
ComparedKind = Literal["Operator", "Statevector", "SparsePauliOp"]
ComparisonReason = Literal["global_phase", "terms"]
ExportFormat = Literal["qpy", "qasm3"]


class _Model(BaseModel):
    """Base for run-file models: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


class SourceLoc(_Model):
    """A position in the user's source code."""

    file: str
    line: int
    function: str
    sha256: str | None = None


class AnalysisState(_Model):
    """Where analysis of this run stands."""

    state: Literal["pending", "running", "done", "failed"] = "pending"
    pid: int | None = None
    started: float | None = None
    version: str | None = None
    error: str | None = None


class ScriptError(_Model):
    """The exception that ended the recorded script: its type, message and the user's line."""

    type: str
    message: str
    at: SourceLoc | None = None

    def describe(self) -> str:
        """Return one line saying the script raised, where, and what that means for the checks."""
        where = f" at {self.at.file}:{self.at.line}" if self.at is not None else ""
        return (
            f"the script raised {self.type}{where} ({self.message}); "
            "the checks saw only what ran before it"
        )


class Manifest(_Model):
    """Who recorded the run, how, and with what.

    ``raised`` is set when the script ended with an uncaught exception, so
    every surface can say the checks saw only what ran before it.
    ``exit_code`` is the script's exit status: ``qisdebug run`` writes it
    once the script has exited, and a session that ends with an uncaught
    exception sets 1 itself. It stays unset when nothing could know it,
    such as a session ended by ``qisdebug.end()``.
    """

    qisdebug: str
    python: str
    sdk: str
    adapter: str = "qisdebug.qiskit"
    sdk_version: str | None = None
    extras: dict[str, str] = Field(default_factory=dict)
    script: str | None = None
    argv: list[str] = Field(default_factory=list)
    cwd: str
    started: float
    ended: float | None = None
    started_by: Literal["start", "env", "run"] = "start"
    raised: ScriptError | None = None
    exit_code: int | None = None
    analysis: AnalysisState = Field(default_factory=AnalysisState)
    source_hashes: dict[str, str] = Field(default_factory=dict)
    recording_key: str | None = None
    recording_fingerprint: str | None = None


class Register(_Model):
    """A named register and the flat bit indices it covers.

    ``ancilla`` marks a register of scratch qubits that the program declared
    as such (Qiskit's ``AncillaRegister``).
    """

    name: str
    bits: list[int]
    ancilla: bool = False


class ProgramSpec(_Model):
    """What a hook knows about a circuit when it starts tracking it."""

    name: str | None = None
    num_qubits: int
    num_clbits: int
    qregs: list[Register] = Field(default_factory=list)
    cregs: list[Register] = Field(default_factory=list)
    created_at: SourceLoc | None = None


class Program(ProgramSpec):
    """One circuit object the user built, copied, bound or transpiled."""

    id: str
    ops_recorded: int = 0


class Lineage(_Model):
    """A program derived from another one.

    ``parameter_values`` are the numbers ``assign_parameters`` gave the
    parameters in ``parameter_order``, None for one it left free. The list
    itself is None when a value was not a number (another parameter, say).
    """

    child: str
    parent: str
    parent_version: int
    via: LineageVia
    at: SourceLoc | None = None
    other: str | None = None
    positional_binding: bool | None = None
    parameter_order: list[str] | None = None
    parameter_values: list[float | None] | None = None

    @property
    def same_gates(self) -> bool:
        """Whether the child is the parent's gates again: a copy, or bound to known numbers."""
        return self.via == "copy" or self.parameter_values is not None

    @property
    def bound(self) -> dict[str, float]:
        """The number each parameter this derivation bound was given."""
        pairs = zip(self.parameter_order or [], self.parameter_values or [])
        return {name: value for name, value in pairs if value is not None}


class Op(_Model):
    """One instruction appended to a program.

    ``call`` numbers the hook calls of a session: instructions added by one
    call (one ``append``, one ``measure([0, 1], [0, 1])``, one ``compose``)
    share it, so a loop line's iterations can be told apart.
    """

    program: str
    index: int
    name: str
    qubits: list[int]
    clbits: list[int]
    params: list[ParamValue] = Field(default_factory=list)
    at: SourceLoc | None = None
    callers: list[SourceLoc] = Field(default_factory=list)
    origin: OpOrigin = "append"
    call: int = 0


class Target(_Model):
    """The shape of a device or transpile target, for comparing two of them."""

    name: str | None = None
    num_qubits: int | None = None
    basis: list[str] = Field(default_factory=list)
    coupling: list[tuple[int, int]] | None = None


class Layout(_Model):
    """A transpiled circuit's layout, as virtual-to-physical index lists."""

    input_qubits: int
    initial: list[int]
    final: list[int] | None = None


class Pass(_Model):
    """One transpiler pass."""

    name: str
    duration: float
    depth: int | None = None
    size: int | None = None
    changed: bool = False
    props_added: list[str] = Field(default_factory=list)
    props_removed: list[str] = Field(default_factory=list)
    props_changed: list[str] = Field(default_factory=list)
    circuit_b64: str | None = None


class Transpile(_Model):
    """One pass-manager run over one circuit."""

    id: str
    input: str
    input_version: int
    output: str | None = None
    at: SourceLoc | None = None
    target: Target | None = None
    passes: list[Pass] = Field(default_factory=list)
    layout: Layout | None = None
    duration: float = 0.0
    batched: bool = False
    input_b64: str | None = None
    output_b64: str | None = None


class Backend(_Model):
    """What a circuit ran on.

    ``noise_gates`` holds the instructions a noise model passed to the run
    adds errors to, each with its qubit count (None when unknown); None
    when the run had no noise model.
    """

    name: str | None = None
    cls: str
    target: Target | None = None
    ideal: bool = False
    noisy: bool = False
    noise_gates: dict[str, int | None] | None = None


class ExecItem(_Model):
    """One circuit (or PUB) within an execution, and its result.

    ``version`` is the program's length when it was submitted, in the units
    of an op's ``index``. ``source_version`` is, for a transpiled circuit,
    the length of its source program at that moment. Compared with the
    transpile's ``input_version`` it shows gates added after transpiling.
    ``observables_layout_applied`` says whether every observable passed was
    produced by ``apply_layout``. ``positional_binding`` says whether a PUB's
    parameter values came as a plain sequence, which Qiskit binds in
    ``parameter_order``; None when it could not be told. An Estimator's
    ``evs`` are flat: ``observables_shape`` and ``bindings_shape``, broadcast
    together, say which observable and which parameter values each belongs
    to. ``precision`` is the standard error asked of it (0 for exact values).
    """

    program: str | None = None
    version: int | None = None
    source_version: int | None = None
    observables_layout_applied: bool | None = None
    circuit_b64: str | None = None
    shots: int | None = None
    parameter_values: list[list[float]] | None = None
    observables: list[dict[str, float]] | None = None
    counts: dict[str, int] | None = None
    counts_by_register: dict[str, dict[str, int]] | None = None
    evs: list[float] | None = None
    stds: list[float] | None = None
    positional_binding: bool | None = None
    parameter_order: list[str] | None = None
    observables_shape: list[int] | None = None
    bindings_shape: list[int] | None = None
    precision: float | None = None


class Execution(_Model):
    """One ``run`` call on a backend or primitive."""

    id: str
    kind: Literal["backend", "sampler", "estimator"]
    at: SourceLoc | None = None
    backend: Backend
    options: dict[str, float | int | str | bool | None] = Field(default_factory=dict)
    items: list[ExecItem] = Field(default_factory=list)
    duration: float | None = None
    success: bool | None = None
    error: str | None = None


class Read(_Model):
    """A counts key the user's code looked up.

    ``creg`` names the classical register a Sampler result's counts came
    from (``data.meas.get_counts()``), whose keys hold only that register.
    None means the key covers every register: Qiskit's ``Counts``, with a
    space between registers, or ``join_data()``, without.
    """

    execution: str
    item: int
    key: str
    at: SourceLoc
    creg: str | None = None


class StateRead(_Model):
    """A statevector the user's code read from a run's result (``get_statevector()``)."""

    execution: str
    item: int
    at: SourceLoc


class PauliNote(_Model):
    """A Pauli operator the user's code made whose phase may not be the one it meant.

    ``phase``: built from ``(z, x, phase)`` with a phase that is not an
    integer; ``given`` holds its first values and ``size`` how many it had.
    ``selection``: some of its qubits selected (``pauli[0:2]``) from a Pauli
    with a phase; ``source`` is that Pauli's label. ``label`` is the Pauli
    made, as the SDK prints it, phase first. Long labels are cut short.
    """

    kind: PauliNoteKind
    at: SourceLoc
    label: str
    source: str | None = None
    given: list[float] = Field(default_factory=list)
    size: int = 0


class ComparisonNote(_Model):
    """A ``==`` in the user's code that found two equivalent quantum objects different.

    ``global_phase``: they are equal up to a global phase, ``phase``
    radians. ``terms``: they are the same operator with terms in another
    order or not simplified.
    """

    kind: ComparedKind
    at: SourceLoc
    reason: ComparisonReason
    phase: float | None = None


class RenameNote(_Model):
    """A standard gate the user's code renamed after building it (``gate.name = ...``)."""

    at: SourceLoc
    standard: str
    name: str


class OperatorBinding(_Model):
    """Values the user's code gave an operator's parameters as a list.

    ``order`` is the order the SDK paired the values with the parameters in.
    ``fixed_order`` is false when the SDK keeps those parameters in an
    unordered set, so the pairing changes from run to run.
    """

    at: SourceLoc
    order: list[str]
    fixed_order: bool


class MarginalNote(_Model):
    """A ``marginal_counts`` call in the user's code and the bit order it asked for.

    ``same_either_way`` is true when the counts read the same in the order
    asked for and in the one returned.
    """

    at: SourceLoc
    indices: list[int]
    same_either_way: bool = False


class ExportChange(_Model):
    """A gate a file format does not store as it is: what it was, and what was written."""

    gate: str
    given: str
    written: str


class ExportNote(_Model):
    """A circuit the user's code wrote as QPY or OpenQASM 3, and the gates that changed."""

    at: SourceLoc
    format: ExportFormat
    changes: list[ExportChange] = Field(default_factory=list)


class Use(_Model):
    """A circuit the user's code handed on, other than to run or transpile it.

    ``Statevector(qc)``, ``Operator(qc)``, ``qc.to_gate()`` and the like:
    the circuit is used, so S1 does not report it as never used. ``via``
    names what the user called (``Statevector``).
    """

    program: str
    version: int
    via: str
    at: SourceLoc | None = None


class Assertion(_Model):
    """An expectation recorded by an ``assert_*`` call.

    ``upto_op`` is how many instructions the circuit held when the assertion
    ran, and ``circuit_b64`` the circuit itself at that moment, so the
    analyzer evaluates exactly what the assertion saw. ``expected`` holds
    amplitudes as ``[re, im]`` pairs (``state``) or probabilities
    (``distribution``); for ``equivalent`` the reference circuit is in
    ``reference_b64``.
    """

    id: str
    program: str
    upto_op: int
    kind: AssertionKind
    expected: dict[str, list[float]] | dict[str, float] | None = None
    atol: float = 1e-6
    label: str | None = None
    at: SourceLoc | None = None
    circuit_b64: str | None = None
    reference_b64: str | None = None


class ComparedWith(_Model):
    """The circuit a finding compares its own with, for a side-by-side view.

    E2's is the matched circuit in the baseline run (``run`` is that run
    file's path); P5's is the circuit as built, in this run (``run`` is
    None). ``length`` and ``own_length`` are how many instructions of each
    were compared (a circuit can grow after it ran), and ``op`` is the
    instruction on the other side matching the finding's own ``op_start``.
    """

    label: str
    program: str
    run: str | None = None
    length: int
    own_length: int | None = None
    op: int | None = None


class FindingTarget(_Model):
    """The part of the circuit a finding is about."""

    program: str
    op_start: int | None = None
    op_end: int | None = None
    stage: Stage = "built"
    compared_with: ComparedWith | None = None


class Finding(_Model):
    """A check's report of something that looks wrong."""

    id: str
    rule: str
    severity: Severity
    group: Group
    title: str = ""
    message: str
    evidence: dict[str, float | int | str | bool | None | list[str]] = Field(default_factory=dict)
    at: SourceLoc | None = None
    related: list[SourceLoc] = Field(default_factory=list)
    target: FindingTarget | None = None
    next_step: str = ""


class IgnoreComment(_Model):
    """A ``# qisdebug: ignore`` comment: the statement's lines it covers and the checks it silences.

    An empty ``rules`` silences every check on those lines.
    """

    file: str
    first: int
    last: int
    rules: list[str] = Field(default_factory=list)


class HookError(_Model):
    """An exception a hook caught instead of letting it reach user code."""

    hook: str
    message: str


class Coverage(_Model):
    """What was and wasn't recorded or checked, so gaps are never silent."""

    hooks: dict[str, bool] = Field(default_factory=dict)
    missing_targets: list[str] = Field(default_factory=list)
    hook_errors: list[HookError] = Field(default_factory=list)
    op_count_match: dict[str, bool] = Field(default_factory=dict)
    checks: dict[str, str] = Field(default_factory=dict)
    examined: dict[str, list[SourceLoc]] = Field(default_factory=dict)


class Run(_Model):
    """Everything one session recorded, plus its analysis once done.

    ``ignores`` are the ``# qisdebug: ignore`` comments in the recorded
    files; ``ignored`` holds the findings they silenced, apart from
    ``findings`` so no count or exit code includes them.
    """

    schema_version: int = Field(default=SCHEMA_VERSION, alias="schema")
    manifest: Manifest
    programs: list[Program] = Field(default_factory=list)
    lineage: list[Lineage] = Field(default_factory=list)
    ops: list[Op] = Field(default_factory=list)
    transpiles: list[Transpile] = Field(default_factory=list)
    executions: list[Execution] = Field(default_factory=list)
    reads: list[Read] = Field(default_factory=list)
    state_reads: list[StateRead] = Field(default_factory=list)
    uses: list[Use] = Field(default_factory=list)
    paulis: list[PauliNote] = Field(default_factory=list)
    comparisons: list[ComparisonNote] = Field(default_factory=list)
    renames: list[RenameNote] = Field(default_factory=list)
    operator_bindings: list[OperatorBinding] = Field(default_factory=list)
    marginals: list[MarginalNote] = Field(default_factory=list)
    exports: list[ExportNote] = Field(default_factory=list)
    assertions: list[Assertion] = Field(default_factory=list)
    ignores: list[IgnoreComment] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    ignored: list[Finding] = Field(default_factory=list)
    coverage: Coverage = Field(default_factory=Coverage)

    model_config = ConfigDict(extra="forbid", populate_by_name=True)
