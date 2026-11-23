from typing import Any, Optional

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .logging_conf import logger


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def request_id_of(request: Request) -> str:
    return getattr(request.state, "request_id", "-")


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Optional[dict[str, Any]] = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "ok": False,
            "error": {
                "code": code,
                "message": message,
                "request_id": request_id_of(request),
                "details": details or {},
            },
        },
    )


def ok_response(
    request: Request, data: Any, extra: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": True,
        "data": data,
        "request_id": request_id_of(request),
    }
    if extra:
        result.update(extra)
    return result


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    logger.warning(
        "业务错误 code=%s status=%s message=%s details=%s",
        exc.code,
        exc.status_code,
        exc.message,
        exc.details,
    )
    return error_response(
        request, exc.status_code, exc.code, exc.message, exc.details
    )


async def http_error_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
    return error_response(request, exc.status_code, code, str(exc.detail))


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    return error_response(
        request,
        422,
        "BAD_REQUEST",
        "请求参数不符合契约",
        {"errors": exc.errors()},
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("未处理异常", exc_info=exc)
    return error_response(
        request,
        500,
        "INTERNAL",
        "服务内部错误，请稍后重试",
    )
