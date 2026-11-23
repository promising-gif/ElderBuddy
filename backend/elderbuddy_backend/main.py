import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import db
from .config import DB_PATH, DEMO_USER_ID
from .errors import (
    AppError,
    app_error_handler,
    http_error_handler,
    ok_response,
    unhandled_error_handler,
    validation_error_handler,
)
from .logging_conf import logger, request_id_var, setup_logging
from .routers import chat, memories, readonly, reminders

setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    logger.info("数据库已初始化: %s", DB_PATH)
    yield


app = FastAPI(
    title="ElderBuddy Backend",
    version="0.1.0",
    description="组员2：后端 + 数据库。统一响应、事务写库、request_id 日志。",
    lifespan=lifespan,
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    request.state.request_id = request_id
    request.state.user_id = request.headers.get("X-User-ID", DEMO_USER_ID)
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    response = None
    try:
        response = await call_next(request)
    finally:
        elapsed_ms = (time.perf_counter() - started) * 1000
        status = response.status_code if response is not None else 500
        logger.info(
            "%s %s -> %s (%.1f ms)",
            request.method,
            request.url.path,
            status,
            elapsed_ms,
        )
        request_id_var.reset(token)

    response.headers["X-Request-ID"] = request_id
    return response


app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(StarletteHTTPException, http_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)
app.add_exception_handler(Exception, unhandled_error_handler)

app.include_router(chat.router)
app.include_router(reminders.router)
app.include_router(readonly.router)
app.include_router(memories.router)


@app.get("/health")
def health(request: Request) -> dict:
    conn = db.connect()
    try:
        version = conn.execute("SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    return ok_response(
        request,
        {
            "status": "healthy",
            "db": str(DB_PATH),
            "schema_version": version[0] if version else 0,
        },
    )
