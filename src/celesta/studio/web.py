"""Shared page helpers for Studio routes: templates, navigation and the session store."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from celesta import __version__
from celesta.studio.store import StudioStore

__all__ = ["NAV", "STATIC_DIR", "TEMPLATES", "get_store", "render"]

_HERE = Path(__file__).resolve().parent
STATIC_DIR = _HERE / "static"
TEMPLATES = Jinja2Templates(directory=str(_HERE / "templates"))

#: Top navigation: (key, path, label). A page marks itself current with ``active=key``.
NAV: list[tuple[str, str, str]] = [
    ("home", "/", "Home"),
    ("traces", "/traces", "Traces"),
    ("label", "/label", "Label"),
    ("calibration", "/calibration", "Calibration"),
    ("memo", "/memo", "Memo"),
]


def get_store(request: Request) -> StudioStore:
    """Return the store for the session behind ``request``.

    In demo mode a middleware puts the visitor's own store on ``request.state``; otherwise
    the app serves one store.
    """
    session_store: StudioStore | None = getattr(request.state, "store", None)
    if session_store is not None:
        return session_store
    store: StudioStore = request.app.state.store
    return store


def render(request: Request, template: str, **context: Any) -> HTMLResponse:
    """Render a Studio page with the shared layout context."""
    context.setdefault("active", "")
    return TEMPLATES.TemplateResponse(
        request,
        template,
        {
            "version": __version__,
            "nav": NAV,
            "store": get_store(request),
            "demo": request.app.state.demo,
            **context,
        },
    )
