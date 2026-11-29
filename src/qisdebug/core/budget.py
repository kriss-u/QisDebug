"""Limits for one analysis: how much memory exact simulation may use, and for how long.

The memory cap is a quarter of the machine's available memory unless
``Config.max_sim_memory`` sets it. On platforms that don't report available
memory (macOS), a quarter of total physical memory is used instead. A check
that does not fit is skipped with the size it would have needed, never
passed.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time

from .config import Config

BYTES_PER_AMPLITUDE = 16
FALLBACK_MEMORY = 4 * 1024**3


def available_memory() -> int:
    """Return the bytes of memory available to this process, as well as the OS reports it."""
    if sys.platform == "win32":
        return _windows_available()
    names = os.sysconf_names
    for pages in ("SC_AVPHYS_PAGES", "SC_PHYS_PAGES"):
        if pages in names and "SC_PAGE_SIZE" in names:
            try:
                return int(os.sysconf(pages)) * int(os.sysconf("SC_PAGE_SIZE"))
            except (OSError, ValueError):
                continue
    return FALLBACK_MEMORY


def _windows_available() -> int:
    class _Status(ctypes.Structure):  # pylint: disable=too-few-public-methods
        # The layout of Win32 MEMORYSTATUSEX; ctypes structures have no methods.
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            ("total_physical", ctypes.c_ulonglong),
            ("available_physical", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong),
            ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong),
            ("available_virtual", ctypes.c_ulonglong),
            ("available_extended", ctypes.c_ulonglong),
        ]

    status = _Status(length=ctypes.sizeof(_Status))
    windll = getattr(ctypes, "windll", None)
    if windll is None or not windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return FALLBACK_MEMORY
    return int(status.available_physical)


class Budget:
    """The memory cap and deadline every check in one analysis shares."""

    def __init__(self, config: Config, memory: int | None = None) -> None:
        self.max_bytes = config.max_sim_memory or (memory or available_memory()) // 4
        # perf_counter, not monotonic: on Windows monotonic moves in ~16 ms
        # ticks, so a short timeout could look unexpired after it passed.
        self.deadline = (
            None
            if config.analysis_timeout is None
            else time.perf_counter() + config.analysis_timeout
        )

    def expired(self) -> bool:
        """Return whether the analysis has run past its timeout."""
        return self.deadline is not None and time.perf_counter() > self.deadline

    def statevector_bytes(self, num_qubits: int) -> int:
        """Return the bytes an ``num_qubits``-qubit statevector needs."""
        return BYTES_PER_AMPLITUDE * 2**num_qubits

    def operator_bytes(self, num_qubits: int) -> int:
        """Return the bytes a full ``num_qubits``-qubit operator needs."""
        return BYTES_PER_AMPLITUDE * 4**num_qubits

    def too_large(self, needed: int) -> str | None:
        """Return a skip reason if ``needed`` bytes exceed the cap, else None."""
        if needed <= self.max_bytes:
            return None
        return f"too large (needs {needed / 1024**3:.1f} GB, cap {self.max_bytes / 1024**3:.1f} GB)"
