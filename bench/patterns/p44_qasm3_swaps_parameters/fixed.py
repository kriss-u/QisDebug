"""Run a circuit with a two-parameter gate of its own, then export it to OpenQASM 3."""

from qiskit import QuantumCircuit, qasm3
from qiskit.circuit import Gate, Parameter
from qiskit.primitives import StatevectorEstimator
from qiskit.quantum_info import SparsePauliOp


class Tilt(Gate):
    """RX by the first parameter, then RZ by the second."""

    def __init__(self, first, second):
        super().__init__("tilt", 1, [first, second])

    def _define(self):
        self.definition = QuantumCircuit(1)
        self.definition.rx(self.params[0], 0)
        self.definition.rz(self.params[1], 0)


beta, alpha = Parameter("beta"), Parameter("alpha")
qc = QuantumCircuit(1)
qc.append(Tilt(beta, alpha), [0])

angles = {beta: 0.4, alpha: 1.1}
value = StatevectorEstimator().run([(qc, SparsePauliOp("Y"), angles)]).result()[0].data.evs
print("<Y> =", round(float(value), 3))

program = qasm3.dumps(qc.decompose("tilt"))
print("\n".join(line for line in program.splitlines() if line.startswith("r")))
