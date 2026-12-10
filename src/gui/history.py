"""Snapshot-based Undo/Redo history manager for receiver topology editing."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any, Optional

from src.engine.models import ReceiverTopology
from src.engine.serialization import topology_from_dict, topology_to_dict


@dataclass(frozen=True)
class HistoryEntry:
    """Single immutable topology snapshot in the Undo/Redo timeline."""

    snapshot: dict[str, Any]
    selected_id: Optional[str]
    label: str
    merge_key: Optional[str]
    timestamp: float


class TopologyHistory:
    """Bounded Undo/Redo stack with clean-state tracking and edit coalescing."""

    def __init__(self, max_depth: int = 100) -> None:
        self._max_depth = max(2, int(max_depth))
        self._entries: list[HistoryEntry] = []
        self._index: int = -1
        self._clean_index: int = -1

    @property
    def is_dirty(self) -> bool:
        """Return True if the current snapshot differs from the last clean checkpoint."""
        return self._index != self._clean_index

    @property
    def can_undo(self) -> bool:
        """Return True if at least one prior state exists."""
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        """Return True if at least one undone state can be reapplied."""
        return 0 <= self._index < len(self._entries) - 1

    @property
    def undo_label(self) -> Optional[str]:
        """Human-readable label of the edit that would be undone next."""
        if not self.can_undo:
            return None
        return self._entries[self._index].label

    @property
    def redo_label(self) -> Optional[str]:
        """Human-readable label of the edit that would be redone next."""
        if not self.can_redo:
            return None
        return self._entries[self._index + 1].label

    def reset(
        self,
        topology: ReceiverTopology,
        selected_id: Optional[str] = None,
        label: str = "Initial State",
    ) -> None:
        """Clear history and establish a clean baseline snapshot."""
        entry = HistoryEntry(
            snapshot=topology_to_dict(topology),
            selected_id=selected_id,
            label=label,
            merge_key=None,
            timestamp=time.monotonic(),
        )
        self._entries = [entry]
        self._index = 0
        self._clean_index = 0

    def mark_clean(self) -> None:
        """Mark the current snapshot index as saved/clean."""
        self._clean_index = self._index

    def record(
        self,
        topology: ReceiverTopology,
        selected_id: Optional[str] = None,
        label: str = "Edit",
        merge_key: Optional[str] = None,
        coalesce_window_s: float = 0.6,
    ) -> bool:
        """Push a new snapshot onto the stack, returning True if state actually changed."""
        snap = topology_to_dict(topology)
        now = time.monotonic()

        if not self._entries or self._index < 0:
            self._entries = [
                HistoryEntry(
                    snapshot=snap,
                    selected_id=selected_id,
                    label=label,
                    merge_key=merge_key,
                    timestamp=now,
                )
            ]
            self._index = 0
            return True

        # Ignore no-op updates that leave serialized topology identical
        if snap == self._entries[self._index].snapshot:
            return False

        # Coalesce rapid consecutive tweaks (e.g. spinbox stepping) unless at clean point
        if (
            merge_key is not None
            and self._index != self._clean_index
            and self._index == len(self._entries) - 1
        ):
            last = self._entries[self._index]
            if last.merge_key == merge_key and (now - last.timestamp) <= coalesce_window_s:
                self._entries[self._index] = HistoryEntry(
                    snapshot=snap,
                    selected_id=selected_id,
                    label=label,
                    merge_key=merge_key,
                    timestamp=now,
                )
                return True

        # Truncate redo tail after a new edit diverges from history
        if self._index < len(self._entries) - 1:
            self._entries = self._entries[: self._index + 1]
        if self._clean_index > self._index:
            self._clean_index = -1

        self._entries.append(
            HistoryEntry(
                snapshot=snap,
                selected_id=selected_id,
                label=label,
                merge_key=merge_key,
                timestamp=now,
            )
        )

        # Enforce bounded depth while keeping _clean_index accurate
        if len(self._entries) > self._max_depth:
            overflow = len(self._entries) - self._max_depth
            del self._entries[:overflow]
            if self._clean_index >= 0:
                self._clean_index = (
                    self._clean_index - overflow if self._clean_index >= overflow else -1
                )

        self._index = len(self._entries) - 1
        return True

    def undo(self) -> Optional[tuple[ReceiverTopology, Optional[str], str]]:
        """Step back one snapshot and return (topology, selected_id, undone_label)."""
        if not self.can_undo:
            return None
        undone_label = self._entries[self._index].label
        self._index -= 1
        target = self._entries[self._index]
        return (topology_from_dict(target.snapshot), target.selected_id, undone_label)

    def redo(self) -> Optional[tuple[ReceiverTopology, Optional[str], str]]:
        """Step forward one snapshot and return (topology, selected_id, redone_label)."""
        if not self.can_redo:
            return None
        self._index += 1
        target = self._entries[self._index]
        return (topology_from_dict(target.snapshot), target.selected_id, target.label)
