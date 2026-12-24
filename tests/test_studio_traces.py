"""celesta Studio trace viewer."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from celesta.studio import StudioStore, create_app
from celesta.studio.traces_view import SAMPLE_TRACES, load_traces, waterfall_rows
from celesta.traces import TraceGraph


@pytest.fixture
def store() -> StudioStore:
    return StudioStore()


@pytest.fixture
def client(store: StudioStore) -> TestClient:
    return TestClient(create_app(store))


def _jsonl(rows: list[dict[str, object]]) -> bytes:
    return "\n".join(json.dumps(r) for r in rows).encode()


SPANS = [
    {
        "trace_id": "t1",
        "span_id": "root",
        "name": "agent",
        "kind": "agent",
        "start_ms": 0,
        "end_ms": 100,
    },
    {
        "trace_id": "t1",
        "span_id": "a",
        "parent_id": "root",
        "name": "search",
        "kind": "tool",
        "start_ms": 0,
        "end_ms": 30,
    },
    {
        "trace_id": "t1",
        "span_id": "b",
        "parent_id": "root",
        "name": "answer",
        "kind": "llm",
        "start_ms": 30,
        "end_ms": 100,
        "cost_usd": 0.002,
    },
    {
        "trace_id": "t2",
        "span_id": "x",
        "name": "agent",
        "start_ms": 0,
        "end_ms": 10,
        "status": "error",
        "error": "boom",
    },
]


def test_upload_lists_each_trace(client: TestClient, store: StudioStore) -> None:
    response = client.post(
        "/traces", files={"file": ("spans.jsonl", _jsonl(SPANS))}, data={"fmt": "celesta"}
    )
    assert response.status_code == 200  # followed the 303 back to the list
    assert [g.trace_id for g in store.traces] == ["t1", "t2"]
    assert store.trace_source == "spans.jsonl"
    assert 'href="/traces/t1"' in response.text and 'href="/traces/t2"' in response.text


def test_bad_upload_shows_an_error_and_keeps_state(client: TestClient, store: StudioStore) -> None:
    client.post("/traces/sample")
    response = client.post("/traces", files={"file": ("bad.jsonl", b"not json\n")})
    assert response.status_code == 400
    assert "Could not read bad.jsonl" in response.text
    assert len(store.traces) == 3


def test_unknown_format_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/traces", files={"file": ("s.jsonl", _jsonl(SPANS))}, data={"fmt": "csv"}
    )
    assert response.status_code == 400
    assert "Unknown trace format" in response.text


def test_sample_traces_load(client: TestClient, store: StudioStore) -> None:
    client.post("/traces/sample")
    assert {g.trace_id for g in store.traces} == {"ticket-1042", "ticket-1043", "ticket-1044"}
    assert "synthetic" in (store.trace_source or "")


def test_detail_shows_critical_path_loops_and_cost(client: TestClient) -> None:
    client.post("/traces/sample")
    page = client.get("/traces/ticket-1043").text
    assert "tool:fetch_ticket → llm:plan_retry</code> repeated 3\u00d7" in page
    assert page.count('class="critical"') == 2  # the agent span and draft_summary
    assert "$0.0106" in page
    assert "upstream timeout" in page


def test_unknown_trace_is_404(client: TestClient) -> None:
    assert client.get("/traces/nope").status_code == 404


def test_waterfall_rows_follow_the_tree_with_geometry() -> None:
    graph = TraceGraph.from_dicts("t1", SPANS[:3])
    rows = waterfall_rows(graph)
    assert [(r["span"].span_id, r["depth"]) for r in rows] == [("root", 0), ("a", 1), ("b", 1)]
    assert rows[0]["left"] == 0.0 and rows[0]["width"] == 100.0
    assert rows[2]["left"] == pytest.approx(30.0) and rows[2]["width"] == pytest.approx(70.0)
    assert [r["critical"] for r in rows] == [True, False, True]


def test_waterfall_includes_orphans() -> None:
    graph = TraceGraph.from_dicts(
        "t", [{"span_id": "o", "parent_id": "missing", "name": "lost", "end_ms": 5}]
    )
    assert [r["span"].span_id for r in waterfall_rows(graph)] == ["o"]


def test_load_traces_reads_otel_exports() -> None:
    otel = {
        "resourceSpans": [
            {
                "scopeSpans": [
                    {
                        "spans": [
                            {
                                "traceId": "abc",
                                "spanId": "s1",
                                "name": "chat model",
                                "startTimeUnixNano": "1000000000",
                                "endTimeUnixNano": "1500000000",
                                "attributes": [
                                    {
                                        "key": "gen_ai.operation.name",
                                        "value": {"stringValue": "chat"},
                                    }
                                ],
                            }
                        ]
                    }
                ]
            }
        ]
    }
    graphs = load_traces(json.dumps(otel).encode(), "otel")
    assert len(graphs) == 1 and graphs[0].spans[0].kind == "llm"


def test_empty_file_is_an_error() -> None:
    with pytest.raises(ValueError, match="no spans"):
        load_traces(b"", "celesta")


def test_reset_forgets_traces(client: TestClient, store: StudioStore) -> None:
    client.post("/traces/sample")
    client.post("/reset")
    assert store.traces == [] and store.trace_source is None


def test_home_links_to_traces(client: TestClient) -> None:
    client.post("/traces/sample")
    assert "3 trace(s) loaded" in client.get("/").text


def test_sample_file_is_packaged() -> None:
    assert SAMPLE_TRACES.is_file()
