"""The coding-agent skill shipped with qisdebug: where it is, and installing it for an agent.

The wheel carries the repository's ``skills/qisdebug`` folder as
``qisdebug/skill``. A source checkout (an editable install) has no such
folder inside the package, so the repository's own copy is used instead.

``install`` copies (or links) that folder to where an agent looks for
skills, in the current project or in the user's home folder. It replaces an
existing folder only when asked to and only when that folder is a qisdebug
skill, so it never deletes something else that happens to have the name.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..core.errors import QisDebugError

SKILL_NAME = "qisdebug"
ENTRY = "SKILL.md"

Agent = Literal["claude", "codex", "antigravity"]


class SkillFolders(BaseModel):
    """Where one agent looks for skills: relative to the project, and to the home folder."""

    model_config = ConfigDict(frozen=True)

    project: str
    home: str


AGENTS: dict[Agent, SkillFolders] = {
    "claude": SkillFolders(project=".claude/skills", home=".claude/skills"),
    "codex": SkillFolders(project=".agents/skills", home=".agents/skills"),
    "antigravity": SkillFolders(project=".agents/skills", home=".gemini/config/skills"),
}


class InstallRequest(BaseModel):
    """Which agent to install the skill for, and how."""

    model_config = ConfigDict(frozen=True)

    agent: Agent
    everywhere: bool = False
    link: bool = False
    force: bool = False


class Installed(BaseModel):
    """What ``install`` did."""

    agent: str
    path: str
    source: str
    linked: bool
    replaced: bool


def source() -> Path:
    """Return the folder holding the skill shipped with this install."""
    here = Path(__file__).resolve()
    for candidate in (here.parents[1] / "skill", here.parents[3] / "skills" / SKILL_NAME):
        if (candidate / ENTRY).is_file():
            return candidate
    raise QisDebugError("this install of qisdebug has no skill folder; reinstall qisdebug")


def destination(agent: Agent, everywhere: bool, project: Path, home: Path) -> Path:
    """Return where ``agent`` looks for the skill: in ``project``, or for all projects."""
    folders = AGENTS[agent]
    base = home / folders.home if everywhere else project / folders.project
    return base / SKILL_NAME


def is_qisdebug_skill(path: Path) -> bool:
    """Return whether ``path`` is a link, or a folder whose ``SKILL.md`` is the qisdebug skill."""
    if path.is_symlink():
        return True
    entry = path / ENTRY
    if not entry.is_file():
        return False
    lines = entry.read_text(encoding="utf-8", errors="replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return False
    for line in lines[1:]:
        if line.strip() == "---":
            return False
        if line.strip() == f"name: {SKILL_NAME}":
            return True
    return False


def _remove(path: Path) -> None:
    """Remove the earlier install at ``path``: unlink a link, delete a copied folder."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    else:
        shutil.rmtree(path)


def install(
    request: InstallRequest, project: Path | None = None, home: Path | None = None
) -> Installed:
    """Copy (or symlink) the skill to where ``request.agent`` looks for skills.

    The project is the current directory unless given. An existing install
    is replaced only with ``request.force``, and only if it is a qisdebug skill.
    """
    origin = source()
    target = destination(
        request.agent,
        request.everywhere,
        (project or Path.cwd()).resolve(),
        (home or Path.home()).resolve(),
    )
    existed = target.exists() or target.is_symlink()
    if existed:
        if not request.force:
            raise QisDebugError(f"{target} already exists; --force replaces it")
        if not is_qisdebug_skill(target):
            raise QisDebugError(f"{target} is not a qisdebug skill; not replacing it")
        _remove(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    if request.link:
        target.symlink_to(origin, target_is_directory=True)
    else:
        shutil.copytree(origin, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return Installed(
        agent=request.agent,
        path=str(target),
        source=str(origin),
        linked=request.link,
        replaced=existed,
    )
