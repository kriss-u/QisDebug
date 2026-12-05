"""The terminal's recorded runs and their keyboard actions."""

from __future__ import annotations

from typing import ClassVar

from textual.binding import Binding, BindingType
from textual.message import Message
from textual.widgets import OptionList


class RunsList(OptionList):
    """The runs in the run's directory; Enter opens one, ``c`` compares it with the open run."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("c", "compare", "Compare"),
        Binding("b", "baseline", "Use as baseline"),
    ]

    class Compare(Message):
        """Compare the open run with the highlighted one."""

        def __init__(self, run_id: str) -> None:
            super().__init__()
            self.run_id = run_id

    class Baseline(Message):
        """Analyse the open run again with the highlighted one as its baseline."""

        def __init__(self, run_id: str) -> None:
            super().__init__()
            self.run_id = run_id

    def _highlighted_id(self) -> str | None:
        """Return the id of the highlighted run, if any."""
        if self.highlighted is None:
            return None
        return self.get_option_at_index(self.highlighted).id

    def action_compare(self) -> None:
        """Post a request to compare the highlighted run with the open one."""
        run_id = self._highlighted_id()
        if run_id is not None:
            self.post_message(self.Compare(run_id))

    def action_baseline(self) -> None:
        """Post a request to use the highlighted run as the open run's baseline."""
        run_id = self._highlighted_id()
        if run_id is not None:
            self.post_message(self.Baseline(run_id))
