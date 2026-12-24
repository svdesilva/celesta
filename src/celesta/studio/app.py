"""FastAPI application factory for celesta Studio."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from celesta import __version__
from celesta.studio import calibration_view, labeling, memo_export, traces_view
from celesta.studio.demo import (
    SESSION_COOKIE,
    UPLOAD_ROUTES,
    SessionStores,
    load_sample_data,
    new_session_id,
    valid_session_id,
)
from celesta.studio.store import StudioStore
from celesta.studio.web import STATIC_DIR, get_store, render

__all__ = ["create_app"]


def create_app(
    store: StudioStore | None = None, *, demo: bool = False, max_sessions: int = 200
) -> FastAPI:
    """Build the Studio app.

    Args:
        store: State to serve; a fresh, empty ``StudioStore`` by default. Pass one to
            preload data, or to inspect what the app recorded in tests. Ignored in demo mode.
        demo: Public-demo mode: every visitor gets their own session (a cookie), preloaded
            with the bundled synthetic samples, and routes that read uploaded files are off.
        max_sessions: Demo sessions kept in memory; the least recently used go first.
    """
    app = FastAPI(title="celesta Studio", version=__version__, docs_url=None, redoc_url=None)
    app.state.store = store if store is not None else StudioStore()
    app.state.demo = demo
    if demo:
        sessions = SessionStores(max_sessions=max_sessions)
        app.state.sessions = sessions

        @app.middleware("http")
        async def demo_sessions(
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            if request.method == "POST" and request.url.path in UPLOAD_ROUTES:
                return HTMLResponse(
                    "<!doctype html><title>Uploads are off</title><p>This public demo uses "
                    'synthetic sample data only. <a href="/">Back to Studio</a></p>',
                    status_code=403,
                )
            session_id = request.cookies.get(SESSION_COOKIE)
            issued = not valid_session_id(session_id)
            if session_id is None or issued:
                session_id = new_session_id()
            request.state.store = sessions.get(session_id)
            response = await call_next(request)
            if issued:
                https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
                response.set_cookie(
                    SESSION_COOKIE,
                    session_id,
                    max_age=24 * 3600,
                    httponly=True,
                    samesite="lax",
                    secure=https,
                )
            return response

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
        store = get_store(request)
        store.clear()
        if request.app.state.demo:
            load_sample_data(store)
        return RedirectResponse("/", status_code=303)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app
