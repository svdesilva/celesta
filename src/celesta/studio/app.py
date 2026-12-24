"""FastAPI application factory for celesta Studio."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from celesta import __version__
from celesta.studio.store import StudioStore

__all__ = ["create_app"]

_HERE = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=str(_HERE / "templates"))

#: Top navigation: (key, path, label). A page marks itself current with ``active=key``.
NAV: list[tuple[str, str, str]] = [
    ("home", "/", "Home"),
]


def get_store(request: Request) -> StudioStore:
    """Return the store for the session behind ``request``."""
    store: StudioStore = request.app.state.store
    return store


def render(request: Request, template: str, **context: Any) -> HTMLResponse:
    """Render a Studio page with the shared layout context."""
    context.setdefault("active", "")
    return TEMPLATES.TemplateResponse(
        request,
        template,
        {"version": __version__, "nav": NAV, "store": get_store(request), **context},
    )


def create_app(store: StudioStore | None = None) -> FastAPI:
    """Build the Studio app.

    Args:
        store: State to serve; a fresh, empty ``StudioStore`` by default. Pass one to
            preload data, or to inspect what the app recorded in tests.
    """
    app = FastAPI(title="celesta Studio", version=__version__, docs_url=None, redoc_url=None)
    app.state.store = store if store is not None else StudioStore()
    app.mount("/static", StaticFiles(directory=str(_HERE / "static")), name="static")

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        return render(request, "index.html", active="home")

    @app.post("/reset")
    def reset(request: Request) -> RedirectResponse:
        get_store(request).clear()
        return RedirectResponse("/", status_code=303)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
