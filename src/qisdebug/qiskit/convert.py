"""Turning Qiskit objects into the run model's plain data.

Every function here is defensive: Qiskit internals move between releases, so
a value that can't be extracted becomes ``None`` or an empty list rather than
an exception reaching the user's program. The hooks record such gaps in the
run's coverage.
"""

from __future__ import annotations

import base64
import io
from collections.abc import Iterable, Mapping
from typing import Any

from ..core.model import Layout, ParamValue, Register, Target

ID_ATTRIBUTE = "_qisdebug_id"
MAX_PARAM_TEXT = 60
# QPY does not store that a StatePreparation is inverted, and loads it back as
# the forward one, silently (Qiskit #17000).
INVERSE_PREPARATION = "state_preparation_dg"


def program_id_of(circuit: Any) -> str | None:
    """Return the program id qisdebug attached to ``circuit``, if any."""
    value = getattr(circuit, ID_ATTRIBUTE, None)
    return value if isinstance(value, str) else None


def tag(circuit: Any, program_id: str) -> None:
    """Attach ``program_id`` to ``circuit``; silently skip objects that refuse attributes."""
    try:
        setattr(circuit, ID_ATTRIBUTE, program_id)
    except (AttributeError, TypeError):
        pass


def registers(circuit: Any) -> tuple[list[Register], list[Register]]:
    """Return the quantum and classical registers of ``circuit`` with flat bit indices."""
    return _registers(circuit, "qregs"), _registers(circuit, "cregs")


def _registers(circuit: Any, attribute: str) -> list[Register]:
    """Return ``circuit``'s registers under ``attribute``, each marked if it holds ancillas.

    The ancilla mark is taken here, from the live circuit, because QPY before
    Qiskit 2.6 loads an ``AncillaRegister`` back as a plain ``QuantumRegister``.
    """
    from qiskit.circuit import AncillaRegister

    found: list[Register] = []
    for register in getattr(circuit, attribute, []) or []:
        bits = bit_indices(circuit, list(register))
        found.append(
            Register(
                name=str(getattr(register, "name", "")),
                bits=list(bits),
                ancilla=isinstance(register, AncillaRegister),
            )
        )
    return found


def bit_indices(circuit: Any, bits: Iterable[Any]) -> tuple[int, ...]:
    """Map bit objects to their flat indices in ``circuit``; unknown bits become -1."""
    indices = []
    for bit in bits:
        try:
            indices.append(int(circuit.find_bit(bit).index))
        except (AttributeError, KeyError, TypeError, ValueError):
            indices.append(-1)
    return tuple(indices)


def param_values(operation: Any) -> tuple[ParamValue, ...]:
    """Return an operation's parameters as floats, or short text for symbols and blocks."""
    values: list[ParamValue] = []
    for param in getattr(operation, "params", ()) or ():
        try:
            values.append(float(param))
        except (TypeError, ValueError):
            values.append(_param_text(param))
    return tuple(values)


def _param_text(param: Any) -> str:
    counter = getattr(param, "count_ops", None)
    if callable(counter):
        try:
            raw: Any = counter()
            counts: dict[str, int] = {str(k): int(v) for k, v in dict(raw).items()}
            return (
                "[" + ",".join(f"{name}*{n}" if n > 1 else name for name, n in counts.items()) + "]"
            )
        except (AttributeError, TypeError, ValueError):
            pass
    text = " ".join(str(param).split())
    return text if len(text) <= MAX_PARAM_TEXT else text[: MAX_PARAM_TEXT - 3] + "..."


def instruction_parts(
    circuit: Any, instruction: Any
) -> tuple[str, tuple[int, ...], tuple[int, ...], tuple[ParamValue, ...]] | None:
    """Return ``(name, qubits, clbits, params)`` for one circuit instruction."""
    operation = getattr(instruction, "operation", None)
    if operation is None:
        return None
    return (
        str(getattr(operation, "name", type(operation).__name__)),
        bit_indices(circuit, instruction.qubits),
        bit_indices(circuit, instruction.clbits),
        param_values(operation),
    )


def qpy_b64(circuit: Any) -> str | None:
    """Serialize ``circuit`` with QPY and return it base64-encoded, or None on failure.

    A gate QPY would load back as a different one is stored by its definition.
    """
    try:
        from qiskit import qpy

        buffer = io.BytesIO()
        qpy.dump(_storable(circuit), buffer)
        return base64.b64encode(buffer.getvalue()).decode("ascii")
    except Exception:  # QPY rejects some exotic objects; the run then lacks that circuit's bytes
        return None


def own_definition(operation: Any) -> Any | None:
    """Return the circuit defining a gate the user made from a circuit, or None for any other."""
    from qiskit.circuit import Gate, Instruction

    if type(operation) not in (Gate, Instruction):
        return None
    return operation.definition


def _storable(circuit: Any) -> Any:
    """Return ``circuit``, or a copy whose inverted state preparations QPY stores correctly.

    They are looked for in the circuit, in the definitions of the user's own
    gates and in control-flow blocks.
    """
    from qiskit.circuit.library import get_standard_gate_name_mapping

    if not set(circuit.count_ops()) - set(get_standard_gate_name_mapping()):
        return circuit
    replacements = [_storable_operation(instruction.operation) for instruction in circuit.data]
    if all(new is old.operation for new, old in zip(replacements, circuit.data)):
        return circuit
    # Appended to an empty copy: assigning to ``data`` panics in Qiskit 2.6
    # when the instruction holds a control-flow block.
    stored = circuit.copy_empty_like()
    for replacement, instruction in zip(replacements, circuit.data):
        stored.append(instruction.replace(operation=replacement), copy=False)
    return stored


def _storable_operation(operation: Any) -> Any:
    """Return ``operation``, or one QPY stores correctly that does the same."""
    from qiskit.circuit import Gate

    if operation.name == INVERSE_PREPARATION:
        stored = Gate(INVERSE_PREPARATION, operation.num_qubits, [])
        stored.definition = operation.definition
        return stored
    blocks = getattr(operation, "blocks", None)
    if blocks:
        kept = [_storable(block) for block in blocks]
        same = all(new is old for new, old in zip(kept, blocks))
        return operation if same else operation.replace_blocks(kept)
    definition = own_definition(operation)
    if definition is None:
        return operation
    inner = _storable(definition)
    if inner is definition:
        return operation
    stored = operation.copy()
    stored.definition = inner
    return stored


def circuit_from_b64(data: str) -> Any:
    """Load the first circuit from base64 QPY bytes."""
    from qiskit import qpy

    return qpy.load(io.BytesIO(base64.b64decode(data)))[0]


def target_of(source: Any, name: str | None = None) -> Target | None:
    """Describe a Qiskit ``Target`` (or anything with a ``.target``) as plain data."""
    target = getattr(source, "target", None) if not _is_target(source) else source
    if target is None:
        return None
    try:
        coupling_map = target.build_coupling_map()
        coupling = (
            None
            if coupling_map is None
            else sorted((int(a), int(b)) for a, b in coupling_map.get_edges())
        )
        return Target(
            name=name,
            num_qubits=getattr(target, "num_qubits", None),
            basis=sorted(str(op) for op in target.operation_names),
            coupling=coupling,
        )
    except Exception:  # a partial or custom Target; describe only what is available
        return Target(name=name, num_qubits=getattr(target, "num_qubits", None))


def _is_target(value: Any) -> bool:
    return type(value).__name__ == "Target" and hasattr(value, "operation_names")


def target_from_arguments(basis_gates: Any, coupling_map: Any) -> Target | None:
    """Describe a transpile target given as ``basis_gates``/``coupling_map`` arguments."""
    if basis_gates is None and coupling_map is None:
        return None
    coupling = None
    if coupling_map is not None:
        edges = coupling_map.get_edges() if hasattr(coupling_map, "get_edges") else coupling_map
        coupling = sorted((int(a), int(b)) for a, b in edges)
    return Target(basis=sorted(str(g) for g in basis_gates or ()), coupling=coupling)


def layout_of(circuit: Any) -> Layout | None:
    """Return a transpiled circuit's layout as index lists, or None if it has none."""
    layout = getattr(circuit, "layout", None)
    if layout is None:
        return None
    try:
        initial = [int(i) for i in layout.initial_index_layout(filter_ancillas=True)]
        final = None
        try:
            final = [int(i) for i in layout.final_index_layout(filter_ancillas=True)]
        except (AttributeError, TypeError, ValueError):
            final = None
        return Layout(input_qubits=len(initial), initial=initial, final=final)
    except (AttributeError, TypeError, ValueError):
        return None


def backend_name(backend: Any) -> str | None:
    """Return a backend's name whether ``name`` is an attribute or a method."""
    name = getattr(backend, "name", None)
    if callable(name):
        try:
            name = name()
        except TypeError:
            return None
    return None if name is None else str(name)


def split_counts(
    counts: Mapping[str, int], cregs: list[Register]
) -> dict[str, dict[str, int]] | None:
    """Split Qiskit count keys into one histogram per classical register.

    Qiskit writes one space-separated group per register, last register
    first, so the groups are reversed to line up with ``cregs``.
    """
    if not cregs:
        return None
    result: dict[str, dict[str, int]] = {register.name: {} for register in cregs}
    for key, count in counts.items():
        groups = key.split(" ")[::-1]
        if len(groups) != len(cregs):
            return None
        for register, bits in zip(cregs, groups):
            result[register.name][bits] = result[register.name].get(bits, 0) + int(count)
    return result
