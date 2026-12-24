"""In-memory state for one Studio session."""

from __future__ import annotations

from dataclasses import MISSING, dataclass, field, fields

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from celesta.calibration import CalibrationPair
from celesta.gates import GateDecision
from celesta.traces import TraceGraph

__all__ = ["LabelSample", "StudioStore"]


class LabelSample(BaseModel):
    """One judged sample to label. Only ``sample_id`` and the judge's score are required."""

    model_config = ConfigDict(extra="ignore")

    sample_id: str = Field(min_length=1)
    judge_score: float = Field(
        ge=0.0, le=1.0, validation_alias=AliasChoices("judge_score", "score", "overall_score")
    )
    judge_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    input: str | None = None
    output: str | None = None
    slice_name: str = Field(
        default="all", min_length=1, validation_alias=AliasChoices("slice_name", "slice", "segment")
    )


@dataclass
class StudioStore:
    """Everything one Studio session has loaded.

    Studio keeps nothing on disk: closing the process discards the store. Pages export
    what you build (labels, memos) as files you can keep.
    """

    traces: list[TraceGraph] = field(default_factory=list)
    trace_source: str | None = None
    samples: list[LabelSample] = field(default_factory=list)
    labels: dict[str, bool] = field(default_factory=dict)
    samples_source: str | None = None
    uploaded_pairs: list[CalibrationPair] | None = None
    uploaded_pairs_source: str | None = None
    decision: GateDecision | None = None

    def clear(self) -> None:
        """Forget everything loaded into this session."""
        for spec in fields(self):
            if spec.default_factory is not MISSING:
                setattr(self, spec.name, spec.default_factory())
            elif spec.default is not MISSING:
                setattr(self, spec.name, spec.default)
