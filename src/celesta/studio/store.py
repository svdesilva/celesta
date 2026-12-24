"""In-memory state for one Studio session."""

from __future__ import annotations

from dataclasses import MISSING, dataclass, fields

__all__ = ["StudioStore"]


@dataclass
class StudioStore:
    """Everything one Studio session has loaded.

    Studio keeps nothing on disk: closing the process discards the store. Pages export
    what you build (labels, memos) as files you can keep.
    """

    def clear(self) -> None:
        """Forget everything loaded into this session."""
        for field in fields(self):
            if field.default_factory is not MISSING:
                setattr(self, field.name, field.default_factory())
            elif field.default is not MISSING:
                setattr(self, field.name, field.default)
