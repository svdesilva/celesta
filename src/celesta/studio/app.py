"""FastAPI application factory for celesta Studio."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from celesta import __version__
from celesta.studio import calibration_view, labeling, memo_export, traces_view
from celesta.studio.store import StudioStore
from celesta.studio.web import STATIC_DIR, get_store, render

__all__ = ["create_app"]


def create_app(store: StudioStore | None = None) -> FastAPI:
    """Build the Studio app.

    Args:
        store: State to serve; a fresh, empty ``StudioStore`` by default. Pass one to
            preload data, or to inspect what the app recorded in tests.
    """
    app = FastAPI(title="celesta Studio", version=__version__, docs_url=None, redoc_url=None)
    app.state.store = store if store is not None else StudioStore()
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(traces_view.router)
    app.include_router(labeling.router)
    app.include_router(calibration_view.router)
    app.include_router(memo_export.router)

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
