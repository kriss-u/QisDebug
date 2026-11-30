"""Source attribution: what counts as user code, display paths, and include/exclude globs."""

from __future__ import annotations

import json
import site
from pathlib import Path

import numpy as np
import pytest

from qisdebug.core.config import Config
from qisdebug.core.source import SourceLocator


def _code_from(filename: str):  # noqa: ANN202  # a code object; its type is CodeType
    return compile("pass", filename, "exec")


def test_library_and_stdlib_code_is_not_user_code(tmp_path: Path) -> None:
    """site-packages, the stdlib and qisdebug itself are library; a project file is user code."""
    locator = SourceLocator(Config(), tmp_path)
    assert not locator.is_user_code(_code_from(np.__file__))
    assert not locator.is_user_code(_code_from(json.__file__ or ""))
    assert not locator.is_user_code(
        _code_from(str(Path(__file__).parent.parent / "src" / "qisdebug" / "core" / "session.py"))
    )
    assert locator.is_user_code(_code_from(str(tmp_path / "script.py")))
    assert locator.is_user_code(_code_from("<stdin>"))
    assert not locator.is_user_code(_code_from("<frozen runpy>"))


def test_include_and_exclude_override_the_default(tmp_path: Path) -> None:
    """include makes a library path user code; exclude does the opposite."""
    library_file = np.__file__
    user_file = str(tmp_path / "vendored" / "helper.py")
    locator = SourceLocator(
        Config(include=(library_file,), exclude=(str(tmp_path / "vendored" / "*"),)), tmp_path
    )
    assert locator.is_user_code(_code_from(library_file))
    assert not locator.is_user_code(_code_from(user_file))


def test_paths_inside_the_working_directory_are_relative(tmp_path: Path) -> None:
    """A file under the working directory is shown relative to it; others stay absolute."""
    locator = SourceLocator(Config(), tmp_path)
    assert locator.display_path(str(tmp_path / "pkg" / "mod.py")) == str(Path("pkg") / "mod.py")
    elsewhere = Path(tmp_path.anchor) / "elsewhere" / "mod.py"
    assert locator.display_path(str(elsewhere)) == str(elsewhere)
    assert locator.display_path("<stdin>") == "<stdin>"


def test_location_hashes_the_file_once(tmp_path: Path) -> None:
    """A SourceLoc carries the file's sha256, computed from its bytes."""
    script = tmp_path / "script.py"
    script.write_text("x = 1\n", encoding="utf-8")
    namespace: dict[str, object] = {}
    # Builds a real frame for a file we control.
    exec(compile("import sys\nframe = sys._getframe()\n", str(script), "exec"), namespace)  # pylint: disable=exec-used
    # The exec'd code stored a frame there.
    location = SourceLocator(Config(), tmp_path).location(namespace["frame"])  # type: ignore[arg-type]
    assert location.file == "script.py" and location.line == 2
    assert location.sha256 is not None and len(location.sha256) == 64



def test_a_python_without_user_site_packages_still_locates_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Python built without user site-packages (as in Pyodide) gives None; that is skipped."""
    monkeypatch.setattr(site, "getusersitepackages", lambda: None)
    locator = SourceLocator(Config(), tmp_path)
    assert locator.is_user_code(compile("x = 1", str(tmp_path / "script.py"), "exec"))
    assert not locator.is_user_code(compile("x = 1", json.__file__, "exec"))
