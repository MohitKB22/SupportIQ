"""One error shape for the whole API: {"error": {"code", "message", "fields"?}}."""
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException

log = logging.getLogger("supportiq")


class AppError(Exception):
    status, code = 400, "bad_request"

    def __init__(self, message: str, code: str | None = None, headers: dict | None = None):
        super().__init__(message)
        self.message, self.code, self.headers = message, code or self.code, headers


class Unauthorized(AppError):
    status, code = 401, "not_signed_in"


class Forbidden(AppError):
    status, code = 403, "not_allowed"


class NotFound(AppError):
    status, code = 404, "not_found"


class Conflict(AppError):
    status, code = 409, "conflict"


class Invalid(AppError):
    status, code = 422, "invalid"


class TooMany(AppError):
    status, code = 429, "too_many_requests"


def body(code: str, message: str, fields: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, **({"fields": fields} if fields else {})}}


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app(_: Request, e: AppError):
        return JSONResponse(body(e.code, e.message), e.status, e.headers)

    @app.exception_handler(HTTPException)
    async def _http(_: Request, e: HTTPException):
        return JSONResponse(body("http_error", str(e.detail)), e.status_code, e.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        fields = {}
        for err in e.errors():
            name = ".".join(str(p) for p in err["loc"] if p not in ("body", "query", "path")) or "request"
            fields.setdefault(name, err["msg"].removeprefix("Value error, "))
        return JSONResponse(body("invalid", "Check the highlighted fields.", fields), 422)

    @app.exception_handler(IntegrityError)
    async def _integrity(_: Request, e: IntegrityError):
        state = getattr(e.orig, "sqlstate", "")
        if state == "23505":
            return JSONResponse(body("conflict", "Something with these details already exists."), 409)
        if state == "23503":
            return JSONResponse(body("invalid", "A linked record does not exist in this organization."), 422)
        log.warning("integrity error", extra={"sqlstate": state})
        return JSONResponse(body("invalid", "These values are not allowed together."), 422)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, e: Exception):
        log.exception("unhandled error", extra={"path": request.url.path})
        return JSONResponse(body("server_error", "Something went wrong on our side. Try again."), 500)
