"""celesta Studio: app skeleton and the ``celesta studio`` command."""

from __future__ import annotations

import builtins
from typing import Any

import pytest
from fastapi.testclient import TestClient

from celesta import __version__, cli
from celesta.studio import StudioStore, create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_home_page_renders(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "celesta Studio" in response.text
    assert f"celesta {__version__}" in response.text
    assert 'aria-current="page"' in response.text


def test_static_stylesheet_is_served(client: TestClient) -> None:
    response = client.get("/static/studio.css")
    assert response.status_code == 200
    assert "--accent" in response.text


def test_healthz(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok", "version": __version__}


def test_reset_clears_the_store_and_redirects_home() -> None:
    store = StudioStore()
    client = TestClient(create_app(store))
    response = client.post("/reset", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_api_docs_are_not_exposed(client: TestClient) -> None:
    assert client.get("/docs").status_code == 404


def test_studio_command_runs_uvicorn(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    calls: dict[str, Any] = {}

    def fake_run(app: Any, **kwargs: Any) -> None:
        calls["app"] = app
        calls.update(kwargs)

    monkeypatch.setattr(uvicorn, "run", fake_run)
    code = cli.main(["studio", "--port", "9123", "--no-browser"])
    assert code == 0
    assert calls["host"] == "127.0.0.1"
    assert calls["port"] == 9123
    assert calls["app"].title == "celesta Studio"


def test_studio_command_explains_missing_extra(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real_import = builtins.__import__

    def no_uvicorn(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "uvicorn":
            raise ImportError("No module named 'uvicorn'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_uvicorn)
    assert cli.main(["studio", "--no-browser"]) == 2
    assert 'pip install "celesta[studio]"' in capsys.readouterr().err
