"""Snapshot-based Undo/Redo history manager for receiver topology editing."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import time
from typing import Any, Optional

from src.engine.models import ReceiverTopology
from src.engine.serialization import topology_from_dict, topology_to_dict

# Sentinel gia na xexwrizoyme "den dothike file_path" (klhronomise to trexon)
# apo rhto `file_path=None` (px nea unsaved topologia h preset).
_UNSET: Any = object()


@dataclass(frozen=True)
class HistoryEntry:
    """Single immutable topology snapshot in the Undo/Redo timeline."""

    snapshot: dict[str, Any]
    selected_id: Optional[str]
    label: str
    merge_key: Optional[str]
    timestamp: float
    file_path: Optional[Path] = None


class TopologyHistory:
    """Bounded Undo/Redo stack with clean-state tracking and edit coalescing."""

    def __init__(self, max_depth: int = 100) -> None:
        # Elaxisto vathos 2 gia na xwraei panta to baseline kai toulaxiston mia allagh.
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

    @property
    def current_file_path(self) -> Optional[Path]:
        """Associated project file path for the active history entry, if any."""
        if 0 <= self._index < len(self._entries):
            return self._entries[self._index].file_path
        return None

    def reset(
        self,
        topology: ReceiverTopology,
        selected_id: Optional[str] = None,
        label: str = "Initial State",
        file_path: Optional[Path] = None,
    ) -> None:
        """Clear history and establish a clean baseline snapshot."""
        entry = HistoryEntry(
            snapshot=topology_to_dict(topology),
            selected_id=selected_id,
            label=label,
            merge_key=None,
            timestamp=time.monotonic(),
            file_path=file_path,
        )
        self._entries = [entry]
        self._index = 0
        self._clean_index = 0

    def mark_clean(self, file_path: Any = _UNSET) -> None:
        """Mark the current snapshot index as saved/clean."""
        self._clean_index = self._index
        if file_path is not _UNSET and 0 <= self._index < len(self._entries):
            self._entries[self._index] = replace(
                self._entries[self._index], file_path=file_path
            )

    def record(
        self,
        topology: ReceiverTopology,
        selected_id: Optional[str] = None,
        label: str = "Edit",
        merge_key: Optional[str] = None,
        coalesce_window_s: float = 0.6,
        file_path: Any = _UNSET,
    ) -> bool:
        """Push a new snapshot onto the stack, returning True if state actually changed."""
        # Apothikevoyme deep serialized dict (oxi live reference) gia na mhn alloiwnontai
        # ta palia Undo entries otan epeksergazomaste to energo ReceiverTopology.
        snap = topology_to_dict(topology)
        # Monotonic clock gia na mhn epireazetai to coalesce window apo allagh wra/NTP.
        now = time.monotonic()
        resolved_fp: Optional[Path] = (
            self.current_file_path if file_path is _UNSET else file_path
        )

        if not self._entries or self._index < 0:
            self._entries = [
                HistoryEntry(
                    snapshot=snap,
                    selected_id=selected_id,
                    label=label,
                    merge_key=merge_key,
                    timestamp=now,
                    file_path=resolved_fp,
                )
            ]
            self._index = 0
            return True

        # Ignore no-op updates that leave serialized topology and file_path identical
        cur = self._entries[self._index]
        if snap == cur.snapshot and resolved_fp == cur.file_path:
            return False

        # Coalesce rapid consecutive tweaks (e.g. spinbox stepping) unless at clean point
        # Otan to neo snapshot epanerxetai akrivws sto prev (px +1/-1 se spinbox),
        # kanoyme pop gia na epistrepsei swsta to stack kai to dirty flag.
        if (
            merge_key is not None
            and self._index != self._clean_index
            and self._index == len(self._entries) - 1
        ):
            last = self._entries[self._index]
            if last.merge_key == merge_key and (now - last.timestamp) <= coalesce_window_s:
                if self._index > 0:
                    prev = self._entries[self._index - 1]
                    if snap == prev.snapshot and resolved_fp == prev.file_path:
                        self._entries.pop()
                        self._index -= 1
                        return True
                self._entries[self._index] = HistoryEntry(
                    snapshot=snap,
                    selected_id=selected_id,
                    label=label,
                    merge_key=merge_key,
                    timestamp=now,
                    file_path=resolved_fp,
                )
                return True

        # Truncate redo tail after a new edit diverges from history
        # An to saved checkpoint vriskotan sto redo tail poy kovoyme, to markaroyme -1
        # wste to is_dirty na meinei True (den yparxei pia saved entry sto stack).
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
                file_path=resolved_fp,
            )
        )

        # Enforce bounded depth while keeping _clean_index accurate
        # Metatopizoyme to _clean_index kata overflow· an epese eksw apo to bound -> -1.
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
        # Neo deserialized object kathe fora gia na meinei immutable to stored snapshot.
        return (topology_from_dict(target.snapshot), target.selected_id, undone_label)

    def redo(self) -> Optional[tuple[ReceiverTopology, Optional[str], str]]:
        """Step forward one snapshot and return (topology, selected_id, redone_label)."""
        if not self.can_redo:
            return None
        self._index += 1
        target = self._entries[self._index]
        return (topology_from_dict(target.snapshot), target.selected_id, target.label)
