"""The clipboard helper and the text a copied finding carries."""

from __future__ import annotations

import subprocess

import pytest

from qisdebug.core import clipboard, query
from qisdebug.core.model import Finding, SourceLoc


def test_finding_text_names_the_line_the_message_and_the_evidence() -> None:
    """Empty evidence is left out; lists and floats read as they do elsewhere."""
    finding = Finding(
        id="S4-1",
        rule="S4",
        severity="warning",
        group="structure",
        title="Classical bit overwritten",
        message="classical bit 0 is overwritten",
        next_step="Measure into a different classical bit.",
        evidence={
            "clbit": 0,
            "ratio": 0.123456789,
            "qubits": ["q0", "q1"],
            "none": None,
            "empty": [],
        },
        at=SourceLoc(file="half_adder.py", line=21, function="<module>"),
        related=[SourceLoc(file="half_adder.py", line=19, function="<module>")],
    )
    assert query.finding_text(finding).splitlines() == [
        "WARNING S4 half_adder.py:21  Classical bit overwritten",
        "classical bit 0 is overwritten",
        "Next step: Measure into a different classical bit.",
        "Evidence: clbit=0, ratio=0.123457, qubits=[q0, q1]",
        "Related: half_adder.py:19",
    ]


def test_copy_uses_the_first_tool_that_takes_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing or failing tool is passed over; with none left, copy says it did not copy."""
    tools = [(["missing-tool"], "utf-8"), (["fails"], "utf-8"), (["works"], "utf-16")]
    monkeypatch.setattr(clipboard, "_commands", lambda: tools)
    monkeypatch.setattr(
        clipboard.shutil, "which", lambda name: None if name == "missing-tool" else name
    )
    sent: list[tuple[str, bytes]] = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        data = kwargs["input"]
        assert isinstance(data, bytes)
        sent.append((command[0], data))
        return subprocess.CompletedProcess(command, 1 if command[0] == "fails" else 0)

    monkeypatch.setattr(clipboard.subprocess, "run", run)
    assert clipboard.copy("|01⟩")
    assert sent == [("fails", "|01⟩".encode()), ("works", "|01⟩".encode("utf-16"))]
    monkeypatch.setattr(clipboard, "_commands", lambda: [])
    assert not clipboard.copy("text")


def test_an_ssh_session_is_remote(monkeypatch: pytest.MonkeyPatch) -> None:
    """Over SSH the local tools would fill the remote machine's clipboard, so they are not used."""
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.delenv("SSH_TTY", raising=False)
    assert not clipboard.remote()
    monkeypatch.setenv("SSH_TTY", "/dev/pts/0")
    assert clipboard.remote()


def test_copy_image_hands_the_png_to_the_platform_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    """The picture is written to a file the tool reads; with no tool, copy_image says so."""
    read: list[bytes] = []
    monkeypatch.setattr(clipboard, "_image_commands", lambda path: [["reader", path]])
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: name)

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
        with open(command[1], "rb") as file:
            read.append(file.read())
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(clipboard.subprocess, "run", run)
    assert clipboard.copy_image(b"\x89PNG picture")
    assert read == [b"\x89PNG picture"]
    monkeypatch.setattr(clipboard, "_image_commands", lambda path: [])
    assert not clipboard.copy_image(b"\x89PNG picture")
