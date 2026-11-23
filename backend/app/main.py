"""IMC 原型后端入口。`uv run uvicorn app.main:create_app --factory --reload --port 8010`"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api.routes import router
from .db import DEFAULT_URL, init_world, make_engine, make_sessions
from .services.access import ApiError


def create_app(database_url: str = DEFAULT_URL) -> FastAPI:
    app = FastAPI(title="IMC 原型")
    app.state.engine = make_engine(database_url)
    app.state.sessions = make_sessions(app.state.engine)
    init_world(app.state.engine, app.state.sessions)

    @app.exception_handler(ApiError)
    def api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"detail": exc.detail})

    app.include_router(router)
    return app

