"""celesta Studio: a small local web app for traces, labels, calibration and memos.

Install the optional extra and start it with the CLI::

    pip install "celesta[studio]"
    celesta studio

Everything Studio shows is computed by the library itself (``TraceGraph``,
``JudgeCalibrator``, ``PromotionGate``); the app only reads files you upload and renders
the results. State lives in memory for as long as the process runs.
"""

from __future__ import annotations

from celesta.studio.app import create_app
from celesta.studio.store import StudioStore

__all__ = ["StudioStore", "create_app"]
