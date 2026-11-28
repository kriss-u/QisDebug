"""Teleportation on a noisy simulated device: what qisdebug cannot check, it says.

Needs qiskit-aer (``pip install "qisdebug[aer]"``). Run with::

    qisdebug run examples/teleport_noisy_hardware.py

The circuit is assembled from two subcircuits with ``compose`` and uses
mid-circuit measurement with classically conditioned corrections, and it
runs on a noisy backend. qisdebug does not guess what a noisy run should
have produced: the verdict ends with ``skipped  A1  noisy or non-ideal
backend``, so "no problems" is never read as "checked and correct".
"""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.fake_provider import GenericBackendV2


def payload_state(theta: float = 0.9, phi: float = 1.3) -> QuantumCircuit:
    """Return a one-qubit circuit preparing the state to teleport."""
    qc = QuantumCircuit(1, name="payload")
    qc.ry(theta, 0)
    qc.rz(phi, 0)
    return qc


def epr_pair() -> QuantumCircuit:
    """Return a Bell pair shared by sender and receiver."""
    qc = QuantumCircuit(2, name="epr_pair")
    qc.h(0)
    qc.cx(0, 1)
    return qc


def teleportation(payload: QuantumCircuit, epr: QuantumCircuit) -> QuantumCircuit:
    """Return the full protocol: qubit 0 carries the payload, qubits 1 and 2 the pair."""
    qc = QuantumCircuit(3, 3, name="teleport")
    qc.compose(payload, qubits=[0], inplace=True)
    qc.compose(epr, qubits=[1, 2], inplace=True)
    qc.cx(0, 1)
    qc.h(0)
    qc.measure(0, 0)
    qc.measure(1, 1)
    with qc.if_test((qc.clbits[1], 1)):
        qc.x(2)
    with qc.if_test((qc.clbits[0], 1)):
        qc.z(2)
    qc.measure(2, 2)
    return qc


backend = GenericBackendV2(num_qubits=5, seed=11, noise_info=True, control_flow=True)
circuit = teleportation(payload_state(), epr_pair())
compiled = transpile(circuit, backend, optimization_level=1, seed_transpiler=11)
counts = backend.run(compiled, shots=2000, seed_simulator=11).result().get_counts()
receiver_one = sum(n for key, n in counts.items() if key[0] == "1") / 2000
print(f"P(receiver reads 1) = {receiver_one:.3f}")
