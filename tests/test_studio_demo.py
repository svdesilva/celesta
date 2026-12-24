"""celesta Studio public-demo mode and its deploy config."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from celesta import cli
from celesta.studio import StudioStore, create_app
from celesta.studio.demo import (
    SESSION_COOKIE,
    UPLOAD_ROUTES,
    SessionStores,
    new_session_id,
    valid_session_id,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app() -> Any:
    return create_app(demo=True, max_sessions=3)


def test_visitors_get_their_own_preloaded_session(app: Any) -> None:
    alice, bob = TestClient(app), TestClient(app)
    page = alice.get("/").text
    assert "Public demo" in page and "3 trace(s) loaded" in page and "0 of 30 labeled" in page
    assert valid_session_id(alice.cookies.get(SESSION_COOKIE))
    alice.post("/label/s001", data={"verdict": "pass"})
    assert "1 of 30 labeled" in alice.get("/label").text
    assert "0 of 30 labeled" in bob.get("/label").text
    assert alice.cookies.get(SESSION_COOKIE) != bob.cookies.get(SESSION_COOKIE)


def test_cookie_is_reused_and_hardened(app: Any) -> None:
    client = TestClient(app)
    first = client.get("/")
    header = first.headers["set-cookie"]
    assert "HttpOnly" in header and "samesite=lax" in header.lower() and "Max-Age=86400" in header
    assert "Secure" not in header
    assert "set-cookie" not in client.get("/traces").headers
    secure = TestClient(app).get("/", headers={"x-forwarded-proto": "https"})
    assert "Secure" in secure.headers["set-cookie"]


def test_forged_cookie_gets_a_fresh_session(app: Any) -> None:
    client = TestClient(app)
    client.cookies.set(SESSION_COOKIE, "../../etc/passwd")
    response = client.get("/")
    assert valid_session_id(response.cookies.get(SESSION_COOKIE))


@pytest.mark.parametrize("path", sorted(UPLOAD_ROUTES))
def test_uploads_are_refused(app: Any, path: str) -> None:
    response = TestClient(app).post(path, files={"file": ("x.jsonl", b"{}")})
    assert response.status_code == 403 and "synthetic sample data only" in response.text


def test_upload_forms_are_hidden_and_samples_still_work(app: Any) -> None:
    client = TestClient(app)
    for path in ("/traces", "/label", "/calibration", "/memo"):
        assert 'enctype="multipart/form-data"' not in client.get(path).text, path
    for sid in ("s001", "s002", "s003"):
        client.post(f"/label/{sid}", data={"verdict": "fail"})
    page = client.post("/memo/sample", data={"use_calibration": "true"}).text
    assert "judge_calibration" in page


def test_start_over_restores_the_samples(app: Any) -> None:
    client = TestClient(app)
    client.post("/label/s001", data={"verdict": "pass"})
    page = client.post("/reset").text
    assert "0 of 30 labeled" in page and "3 trace(s) loaded" in page and "Start over" in page


def test_local_mode_has_no_cookie_or_banner() -> None:
    response = TestClient(create_app()).get("/")
    assert "set-cookie" not in response.headers and "Public demo" not in response.text


def test_session_registry_evicts_least_recently_used() -> None:
    made: list[StudioStore] = []

    def factory() -> StudioStore:
        made.append(StudioStore())
        return made[-1]

    sessions = SessionStores(factory, max_sessions=2)
    a = sessions.get("a")
    sessions.get("b")
    assert sessions.get("a") is a  # touching "a" makes "b" the oldest
    sessions.get("c")
    assert "b" not in sessions and "a" in sessions and len(sessions) == 2
    with pytest.raises(ValueError):
        SessionStores(max_sessions=0)


def test_app_caps_sessions(app: Any) -> None:
    for _ in range(5):
        TestClient(app).get("/")
    assert len(app.state.sessions) == 3


def test_session_ids() -> None:
    assert valid_session_id(new_session_id())
    assert not valid_session_id(None) and not valid_session_id("short")


def test_cli_demo_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    seen: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(app=app, **kw))
    assert cli.main(["studio", "--demo", "--no-browser", "--host", "0.0.0.0"]) == 0
    assert seen["app"].state.demo is True and seen["host"] == "0.0.0.0"


def test_dockerfile_runs_the_demo() -> None:
    dockerfile = (ROOT / "deploy" / "studio-demo" / "Dockerfile").read_text()
    assert re.search(r'pip install "\.\[studio\]"', dockerfile)
    cmd = next(line for line in dockerfile.splitlines() if line.startswith("CMD"))
    assert "celesta studio --demo --no-browser --host 0.0.0.0" in cmd and "$PORT" in cmd
    assert "USER studio" in dockerfile and "/healthz" in dockerfile


def test_render_blueprint_points_at_the_dockerfile() -> None:
    blueprint = yaml.safe_load((ROOT / "render.yaml").read_text())
    (service,) = blueprint["services"]
    assert service["runtime"] == "docker" and service["healthCheckPath"] == "/healthz"
    assert (ROOT / service["dockerfilePath"]).is_file()


def test_docker_context_keeps_what_the_image_copies() -> None:
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    ignored = {line.strip() for line in lines if line.strip() and not line.startswith("#")}
    for needed in ("src", "pyproject.toml", "README.md", "LICENSE"):
        assert needed not in ignored
