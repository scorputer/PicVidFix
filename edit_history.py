"""Undo/redo history for the PicVidFix desktop app.

The Python twin of ``web/history.js``. The editor records a SNAPSHOT (a
complete copy of every setting) each time an edit finishes, for example
when a slider is released. Undo steps back through the snapshots; redo
steps forward again. Making a new edit after undoing discards the redo
steps, like in any editor.

Snapshots can be any value that supports ``==`` (the desktop app uses
dictionaries). Identical consecutive snapshots are stored only once, so it
is safe to "commit" often.
"""

from __future__ import annotations

from typing import Any


class History:
    """A bounded list of snapshots with a cursor pointing at the current one."""

    def __init__(self, initial: Any, limit: int = 100) -> None:
        if limit < 2:
            raise ValueError("History needs room for at least two snapshots.")
        self._limit = limit
        self._snapshots = [initial]
        self._index = 0

    @property
    def current(self) -> Any:
        """The snapshot the editor is showing now."""
        return self._snapshots[self._index]

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return self._index < len(self._snapshots) - 1

    def commit(self, snapshot: Any) -> bool:
        """Record a finished edit. Returns False if nothing changed."""
        if snapshot == self.current:
            return False
        # Anything after the cursor was undone; a new edit replaces it.
        del self._snapshots[self._index + 1:]
        self._snapshots.append(snapshot)
        if len(self._snapshots) > self._limit:
            del self._snapshots[0]  # forget the oldest step
        self._index = len(self._snapshots) - 1
        return True

    def undo(self) -> Any | None:
        """Step back; returns the snapshot to restore, or None at the start."""
        if not self.can_undo:
            return None
        self._index -= 1
        return self.current

    def redo(self) -> Any | None:
        """Step forward; returns the snapshot to restore, or None at the end."""
        if not self.can_redo:
            return None
        self._index += 1
        return self.current

    def reset(self, snapshot: Any) -> None:
        """Start over (for example after opening a different file)."""
        self._snapshots = [snapshot]
        self._index = 0
