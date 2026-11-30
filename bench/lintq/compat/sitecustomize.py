"""Old Qiskit names, mapped onto Qiskit 2, so the LintQ programs can run unchanged.

The LintQ programs were written for Qiskit 0.x. The runner puts this
directory on ``PYTHONPATH`` for each program, so Python imports it at start
up, after QisDebug's startup hook. It adds back the removed names the
programs use most as thin calls into Qiskit 2 and Qiskit Aer, and never
changes a circuit:

* ``execute(circuits, backend, ...)`` transpiles for the backend and runs,
  with a fixed seed, passing on a noise model if there is one.
* ``Aer`` and ``BasicAer`` are Aer's provider, whose ``qasm_simulator``,
  ``statevector_simulator`` and ``unitary_simulator`` still exist;
  ``qiskit.providers.aer`` is ``qiskit_aer``.
* ``assemble`` hands the circuits on unchanged, for ``backend.run``.
* The old gate methods (``cnot``, ``toffoli``, ``u1``, ``u3``, ``cu1``, ...)
  call their Qiskit 2 names.
* ``qiskit.tools.visualization`` is ``qiskit.visualization``, and
  ``job_monitor`` does nothing.

The runner sets ``QISDEBUG_EXCLUDE`` to this directory, so a gate added
through an old method name is attributed to the program's own line.
"""

from __future__ import annotations

import math
import sys
import types
from typing import Any

import qiskit
import qiskit.visualization
import qiskit_aer
import qiskit_aer.noise
from qiskit import QuantumCircuit, transpile

SEED = 1234
TRANSPILE_OPTIONS = ("basis_gates", "coupling_map", "initial_layout", "optimization_level")
RUN_OPTIONS = ("noise_model", "memory")


def execute(experiments: Any, backend: Any, shots: int = 1024, **options: Any) -> Any:
    """Qiskit 0.x ``execute``: transpile for ``backend`` and run with a fixed seed."""
    compile_options = {k: options[k] for k in TRANSPILE_OPTIONS if options.get(k) is not None}
    run_options = {k: options[k] for k in RUN_OPTIONS if options.get(k) is not None}
    compiled = transpile(experiments, backend, **compile_options)
    return backend.run(compiled, shots=shots, seed_simulator=SEED, **run_options)


def assemble(experiments: Any, *_: Any, **__: Any) -> Any:
    """Qiskit 0.x ``assemble``: hand the circuits on unchanged, for ``backend.run``."""
    return experiments


def _u2(self: QuantumCircuit, phi: float, lam: float, qubit: Any) -> Any:
    """``u2(phi, lam)`` is ``u(pi/2, phi, lam)``."""
    return self.u(math.pi / 2, phi, lam, qubit)


def _cu3(self: QuantumCircuit, *args: Any, **kwargs: Any) -> Any:
    """``cu3(theta, phi, lam, control, target)`` is ``cu`` with no global phase."""
    theta, phi, lam, *qubits = args
    return self.cu(theta, phi, lam, 0, *qubits, **kwargs)


ALIASES = {
    "cnot": QuantumCircuit.cx,
    "toffoli": QuantumCircuit.ccx,
    "fredkin": QuantumCircuit.cswap,
    "iden": QuantumCircuit.id,
    "u1": QuantumCircuit.p,
    "u3": QuantumCircuit.u,
    "cu1": QuantumCircuit.cp,
    "mct": QuantumCircuit.mcx,
    "u2": _u2,
    "cu3": _cu3,
}

for _old, _new in ALIASES.items():
    if not hasattr(QuantumCircuit, _old):
        setattr(QuantumCircuit, _old, _new)

setattr(qiskit, "execute", execute)
setattr(qiskit, "assemble", assemble)
setattr(qiskit, "Aer", qiskit_aer.Aer)
setattr(qiskit, "BasicAer", qiskit_aer.Aer)
VERSIONS = {"qiskit": qiskit.__version__, "qiskit-terra": qiskit.__version__}
ADDED = ["execute", "assemble", "Aer", "BasicAer"]
setattr(qiskit, "__qiskit_version__", VERSIONS)
setattr(qiskit, "__all__", [*getattr(qiskit, "__all__", []), *ADDED])
sys.modules["qiskit.providers.aer"] = qiskit_aer
sys.modules["qiskit.providers.aer.noise"] = qiskit_aer.noise

_monitor = types.ModuleType("qiskit.tools.monitor")
setattr(_monitor, "job_monitor", lambda *_, **__: None)
_tools = types.ModuleType("qiskit.tools")
setattr(_tools, "__path__", [])
setattr(_tools, "monitor", _monitor)
setattr(_tools, "visualization", qiskit.visualization)
sys.modules["qiskit.tools"] = _tools
sys.modules["qiskit.tools.monitor"] = _monitor
sys.modules["qiskit.tools.visualization"] = qiskit.visualization
