"""Build and run a circuit in a script that also holds IBM Quantum credentials."""

import argparse
import os

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator


def entangler(api_key: str) -> QuantumCircuit:
    """Return a Bell-pair subcircuit; ``api_key`` mimics a helper that also talks to a service."""
    sub = QuantumCircuit(2, name=f"entangler-{len(api_key)}")
    sub.h(0)
    sub.cx(0, 1)
    return sub


parser = argparse.ArgumentParser()
parser.add_argument("--token", required=True)
args = parser.parse_args()
env_token = os.environ.get("QISKIT_IBM_TOKEN", "")

try:
    from qiskit_ibm_runtime import QiskitRuntimeService
except ImportError:
    QiskitRuntimeService = None
if QiskitRuntimeService is not None:
    try:
        QiskitRuntimeService(channel="ibm_quantum_platform", token=args.token)
    except Exception as exc:
        print(f"service unavailable: {type(exc).__name__}")

qc = QuantumCircuit(2, 2)
qc.compose(entangler(api_key="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"))
qc.measure([0, 1], [0, 1])
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())), len(env_token))
