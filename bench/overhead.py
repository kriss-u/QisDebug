"""Measure QisDebug's recording overhead per appended instruction.

Builds a 10,000-gate circuit in a loop several times, first with recording
off, then with recording on, and prints the median time per appended
instruction for each and the difference. The docs publish this number for
each release; no release waits on a target value.

Until the 1.0 recorder exists (``qisdebug.start`` is missing), only the
baseline is measured.

Run with ``python bench/overhead.py [--gates N] [--repeats R]``.
"""

from __future__ import annotations

import argparse
import statistics
import time
from collections.abc import Callable

from qiskit import QuantumCircuit

import qisdebug


def build(num_gates: int) -> QuantumCircuit:
    """Append ``num_gates`` gates to a 5-qubit circuit and return it."""
    qc = QuantumCircuit(5)
    for i in range(num_gates):
        if i % 3 == 0:
            qc.h(i % 5)
        elif i % 3 == 1:
            qc.cx(i % 5, (i + 1) % 5)
        else:
            qc.rz(0.1 * i, i % 5)
    return qc


def time_per_gate(num_gates: int, repeats: int, setup: Callable[[], None], teardown: Callable[[], None]) -> float:
    """Return the median seconds per appended gate over ``repeats`` builds."""
    samples = []
    for _ in range(repeats):
        setup()
        start = time.perf_counter()
        build(num_gates)
        samples.append((time.perf_counter() - start) / num_gates)
        teardown()
    return statistics.median(samples)


def main() -> None:
    """Parse arguments, run the measurements and print the results."""
    parser = argparse.ArgumentParser(description="Measure QisDebug recording overhead per appended instruction.")
    parser.add_argument("--gates", type=int, default=10_000)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()

    build(1_000)
    baseline = time_per_gate(args.gates, args.repeats, lambda: None, lambda: None)
    print(f"qisdebug {qisdebug.__version__}, {args.gates} gates, median of {args.repeats}")
    print(f"recording off: {baseline * 1e6:.2f} us/gate")

    start = getattr(qisdebug, "start", None)
    end = getattr(qisdebug, "end", None)
    if start is None or end is None:
        print("recording on:  not available (qisdebug.start is not implemented yet)")
        return
    recorded = time_per_gate(args.gates, args.repeats, start, end)
    print(f"recording on:  {recorded * 1e6:.2f} us/gate")
    print(f"overhead:      {(recorded - baseline) * 1e6:.2f} us/gate")


if __name__ == "__main__":
    main()
