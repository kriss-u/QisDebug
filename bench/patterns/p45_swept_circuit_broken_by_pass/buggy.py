"""Transpile with a hand-written optimisation pass added to Qiskit's preset pipeline."""

from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.circuit.library import CXGate
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.transpiler import TransformationPass
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager


class CancelCXPairs(TransformationPass):
    """Remove pairs of CX gates on the same control and target: CX twice is the identity."""

    def run(self, dag):
        """Drop each second CX on a (control, target) pair, together with the first."""
        waiting = {}
        for node in list(dag.topological_op_nodes()):
            if not isinstance(node.op, CXGate):
                continue
            pair = tuple(dag.find_bit(q).index for q in node.qargs)
            if pair in waiting:
                dag.remove_op_node(waiting.pop(pair))
                dag.remove_op_node(node)
            else:
                waiting[pair] = node
        return dag


theta = Parameter("theta")
qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.ry(theta, 1)
qc.cx(0, 1)
qc.h(0)
qc.measure([0, 1], [0, 1])
pm = generate_preset_pass_manager(optimization_level=1, basis_gates=["cx", "rz", "sx", "x", "ry", "h"])
pm.init.append(CancelCXPairs())
isa = pm.run(qc)
counts = BasicSimulator().run(isa.assign_parameters({theta: 0.8}), shots=1000, seed_simulator=1234).result().get_counts()
print(f"counts={dict(sorted(counts.items()))}")
