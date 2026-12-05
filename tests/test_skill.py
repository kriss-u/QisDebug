"""``qisdebug skill``: finding the shipped skill and installing it where each agent looks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qisdebug.cli import main as cli
from qisdebug.cli import skill
from qisdebug.core.errors import QisDebugError

REPOSITORY_SKILL = Path(__file__).resolve().parents[1] / "skills" / "qisdebug"


@pytest.fixture(name="places")
def _places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Return a project folder (the current directory) and a home folder, both empty."""
    project = tmp_path / "project"
    home = tmp_path / "home"
    project.mkdir()
    home.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    return project, home


def _main(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str, str]:
    code = cli.main(list(arguments))
    out, err = capsys.readouterr()
    return code, out, err


def test_source_is_the_repository_skill_in_a_checkout() -> None:
    """A source checkout has no packaged copy, so the repository's folder is used."""
    assert skill.source() == REPOSITORY_SKILL
    assert skill.is_qisdebug_skill(skill.source())


def test_path_prints_the_folder(capsys: pytest.CaptureFixture[str]) -> None:
    """`skill path` prints the folder alone, or as JSON."""
    assert _main(capsys, "skill", "path")[:2] == (0, f"{REPOSITORY_SKILL}\n")
    code, out, _ = _main(capsys, "skill", "path", "--json")
    assert code == 0 and json.loads(out) == {"path": str(REPOSITORY_SKILL)}


@pytest.mark.parametrize(
    ("agent", "project_folder", "home_folder"),
    [
        ("claude", ".claude/skills", ".claude/skills"),
        ("codex", ".agents/skills", ".agents/skills"),
        ("antigravity", ".agents/skills", ".gemini/config/skills"),
    ],
)
def test_install_puts_the_skill_where_each_agent_looks(
    places: tuple[Path, Path], agent: skill.Agent, project_folder: str, home_folder: str
) -> None:
    """Each agent gets a full copy in the project, or under home with --global."""
    project, home = places
    for everywhere, base in ((False, project / project_folder), (True, home / home_folder)):
        done = skill.install(skill.InstallRequest(agent=agent, everywhere=everywhere))
        target = base / "qisdebug"
        assert done.path == str(target) and not done.replaced
        assert (target / "SKILL.md").read_bytes() == (REPOSITORY_SKILL / "SKILL.md").read_bytes()
        assert (target / "references" / "mcp.md").is_file()


def test_install_cli_text_and_json(
    places: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The command reports where it installed; --json gives the same as data."""
    project, _ = places
    code, out, _ = _main(capsys, "skill", "install", "--agent", "claude")
    target = project / ".claude" / "skills" / "qisdebug"
    assert code == 0 and out == f"qisdebug: installed the skill for claude in {target}\n"
    code, out, _ = _main(capsys, "skill", "install", "--agent", "claude", "--force", "--json")
    reply = json.loads(out)
    assert code == 0 and reply["path"] == str(target) and reply["replaced"] is True


def test_existing_install_needs_force(
    places: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A second install fails with exit 2 and leaves the first in place."""
    _main(capsys, "skill", "install", "--agent", "codex")
    code, _, err = _main(capsys, "skill", "install", "--agent", "codex")
    assert code == 2 and "--force replaces it" in err
    assert (places[0] / ".agents" / "skills" / "qisdebug" / "SKILL.md").is_file()


def test_force_never_replaces_a_folder_that_is_not_the_skill(places: tuple[Path, Path]) -> None:
    """--force refuses a folder of the same name that holds something else."""
    other = places[0] / ".claude" / "skills" / "qisdebug"
    other.mkdir(parents=True)
    (other / "notes.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(QisDebugError, match="not a qisdebug skill"):
        skill.install(skill.InstallRequest(agent="claude", force=True))
    assert (other / "notes.txt").read_text(encoding="utf-8") == "mine"


def test_link_points_at_the_shipped_folder(places: tuple[Path, Path]) -> None:
    """--link makes a symlink, and --force replaces it with a copy without touching the source."""
    target = places[0] / ".claude" / "skills" / "qisdebug"
    done = skill.install(skill.InstallRequest(agent="claude", link=True))
    assert done.linked and target.is_symlink() and target.resolve() == REPOSITORY_SKILL
    skill.install(skill.InstallRequest(agent="claude", force=True))
    assert not target.is_symlink() and (target / "SKILL.md").is_file()
    assert (REPOSITORY_SKILL / "SKILL.md").is_file()


def test_unknown_agent_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    """argparse refuses an agent it does not know, before anything is written."""
    with pytest.raises(SystemExit) as raised:
        cli.main(["skill", "install", "--agent", "vim"])
    assert raised.value.code == 2
    assert "invalid choice" in capsys.readouterr().err
