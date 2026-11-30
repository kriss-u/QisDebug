"""Transpile with a hand-written pass that cancels only CX pairs with nothing between them."""

from qiskit import QuantumCircuit
from qiskit.circuit.library import CXGate
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.transpiler import TransformationPass
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager


class CancelCXPairs(TransformationPass):
    """Remove two CX gates on the same control and target when no gate touches either between."""

    def run(self, dag):
        """Drop a CX together with the one before it on the same pair, if nothing came between."""
        waiting = {}
        for node in list(dag.topological_op_nodes()):
            qubits = {dag.find_bit(q).index for q in node.qargs}
            pair = tuple(dag.find_bit(q).index for q in node.qargs)
            if isinstance(node.op, CXGate) and pair in waiting:
                dag.remove_op_node(waiting.pop(pair))
                dag.remove_op_node(node)
                continue
            waiting = {p: n for p, n in waiting.items() if not qubits & set(p)}
            if isinstance(node.op, CXGate):
                waiting[pair] = node
        return dag


qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.ry(0.8, 1)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])
pm = generate_preset_pass_manager(optimization_level=1, basis_gates=["cx", "rz", "sx", "x", "ry", "h"])
pm.init.append(CancelCXPairs())
isa = pm.run(qc)
counts = BasicSimulator().run(isa, shots=1000, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
