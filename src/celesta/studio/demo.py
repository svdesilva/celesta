"""Public-demo mode: per-visitor sessions, bundled sample data, no uploads."""

from __future__ import annotations

import re
import secrets
from collections import OrderedDict
from collections.abc import Callable

from celesta.studio.store import StudioStore

__all__ = [
    "SESSION_COOKIE",
    "UPLOAD_ROUTES",
    "SessionStores",
    "load_sample_data",
    "new_session_id",
    "valid_session_id",
]

SESSION_COOKIE = "celesta_session"

#: POST routes that read a visitor's own files; the demo refuses them.
UPLOAD_ROUTES = frozenset({"/traces", "/label/upload", "/calibration/upload", "/memo"})

_SESSION_ID = re.compile(r"^[A-Za-z0-9_-]{22,64}$")


def new_session_id() -> str:
    """A random, URL-safe session id."""
    return secrets.token_urlsafe(24)


def valid_session_id(value: str | None) -> bool:
    """Whether a cookie value looks like an id this module issued."""
    return value is not None and _SESSION_ID.fullmatch(value) is not None


def load_sample_data(store: StudioStore) -> StudioStore:
    """Fill ``store`` with the bundled synthetic traces and labeling set."""
    from celesta.studio.labeling import SAMPLE_LABELING, parse_samples
    from celesta.studio.traces_view import SAMPLE_TRACES
    from celesta.traces import TraceGraph

    store.traces = TraceGraph.from_jsonl(SAMPLE_TRACES)
    store.trace_source = "sample: support-ticket summarizer (synthetic)"
    store.samples = parse_samples(SAMPLE_LABELING.read_bytes())
    store.labels = {}
    store.samples_source = "sample: support-ticket summaries (synthetic)"
    return store


class SessionStores:
    """One ``StudioStore`` per visitor, least recently used evicted past ``max_sessions``."""

    def __init__(
        self,
        factory: Callable[[], StudioStore] = lambda: load_sample_data(StudioStore()),
        max_sessions: int = 200,
    ) -> None:
        if max_sessions < 1:
            raise ValueError("max_sessions must be at least 1.")
        self._factory = factory
        self.max_sessions = max_sessions
        self._stores: OrderedDict[str, StudioStore] = OrderedDict()

    def __len__(self) -> int:
        return len(self._stores)

    def __contains__(self, session_id: object) -> bool:
        return session_id in self._stores

    def get(self, session_id: str) -> StudioStore:
        """The visitor's store, created from the factory on first use."""
        store = self._stores.get(session_id)
        if store is None:
            store = self._factory()
            self._stores[session_id] = store
            while len(self._stores) > self.max_sessions:
                self._stores.popitem(last=False)
        else:
            self._stores.move_to_end(session_id)
        return store
