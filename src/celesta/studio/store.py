"""In-memory state for one Studio session."""

from __future__ import annotations

from dataclasses import MISSING, dataclass, field, fields

from celesta.traces import TraceGraph

__all__ = ["StudioStore"]


@dataclass
class StudioStore:
    """Everything one Studio session has loaded.

    Studio keeps nothing on disk: closing the process discards the store. Pages export
    what you build (labels, memos) as files you can keep.
    """

    traces: list[TraceGraph] = field(default_factory=list)
    trace_source: str | None = None

    def clear(self) -> None:
        """Forget everything loaded into this session."""
        for spec in fields(self):
            if spec.default_factory is not MISSING:
                setattr(self, spec.name, spec.default_factory())
            elif spec.default is not MISSING:
                setattr(self, spec.name, spec.default)
