"""FastAPI application factory, lifespan and middleware."""

from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.config import get_settings
from app.core.errors import AppError
from app.db.session import get_session_factory, init_db
from app.logging_config import configure_logging, logger, new_request_id, request_id_ctx
from app.services.jobs.runner import job_runner
from app.services.sessions import manager

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Cache-Control": "no-store",
}


class RequestContextMiddleware:
    """Pure ASGI middleware: request ids, timing, body-size guard and security headers."""

    def __init__(self, app, *, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):  # noqa: ANN001
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        request_id = request.headers.get("x-request-id") or new_request_id()
        token = request_id_ctx.set(request_id)

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                too_large = int(content_length) > self.max_body_bytes
            except ValueError:
                too_large = True
            if too_large:
                response = JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "payload_too_large",
                            "message": "Request body is too large.",
                        }
                    },
                    headers={"X-Request-ID": request_id, **_SECURITY_HEADERS},
                )
                await response(scope, receive, send)
                request_id_ctx.reset(token)
                return

        started = time.perf_counter()
        status_code = 500

        async def send_wrapper(message):  # noqa: ANN001
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = MutableHeaders(scope=message)
                headers.append("X-Request-ID", request_id)
                for name, value in _SECURITY_HEADERS.items():
                    headers.setdefault(name, value)
                if request.url.scheme == "https":
                    headers.setdefault(
                        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                    )
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = int((time.perf_counter() - started) * 1000)
            logger.info(
                "%s %s -> %s in %sms",
                request.method,
                request.url.path,
                status_code,
                duration_ms,
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": status_code,
                    "duration_ms": duration_ms,
                },
            )
            request_id_ctx.reset(token)


def _error_response(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content={"error": {"code": code, "message": message}}
    )


def _run_cleanup() -> dict[str, int]:
    factory = get_session_factory()
    db = factory()
    try:
        return manager.purge_expired_sessions(db)
    finally:
        db.close()


def _startup_maintenance() -> dict[str, int]:
    """Restart cleanup / orphan scan. Runs off the event loop, after startup yields."""
    settings = get_settings()
    db = get_session_factory()()
    try:
        if settings.cleanup_on_startup:
            cleaned = manager.cleanup_all(db, reason="backend_restart")
            if cleaned:
                logger.info("startup cleanup invalidated %s session(s)", cleaned)
            return {"invalidated": cleaned}
        orphans = manager.scan_orphans(db)
        if orphans:
            logger.info("startup orphan scan removed %s workspace(s)", orphans)
        return {"orphans": orphans}
    finally:
        db.close()


def _shutdown_cleanup() -> int:
    db = get_session_factory()()
    try:
        cleaned = manager.cleanup_all(db, reason="backend_shutdown")
        if cleaned:
            logger.info("shutdown cleanup invalidated %s session(s)", cleaned)
        return cleaned
    finally:
        db.close()


async def _run_startup_maintenance() -> None:
    """Never let a slow or unavailable database keep the HTTP server from binding."""
    try:
        await asyncio.to_thread(_startup_maintenance)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("startup maintenance failed")


async def _cleanup_loop(interval: int) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            counts = await asyncio.to_thread(_run_cleanup)
            if any(counts.values()):
                logger.info("periodic cleanup: %s", counts)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("periodic cleanup failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # Schema creation is essential when explicitly enabled, so it stays in the startup path.
    # Render uses Alembic (AUTO_CREATE_TABLES=false), so this is normally skipped.
    if settings.auto_create_tables:
        await asyncio.to_thread(init_db)

    # Restart cleanup touches the database and temporary filesystem. It is maintenance, not a
    # prerequisite for accepting requests, so it must never delay socket binding.
    maintenance_task = asyncio.create_task(
        _run_startup_maintenance(), name="gitinsight-startup-maintenance"
    )
    cleanup_task = asyncio.create_task(
        _cleanup_loop(settings.cleanup_interval_seconds), name="gitinsight-cleanup"
    )
    try:
        yield
    finally:
        cleanup_task.cancel()
        if maintenance_task.done():
            try:
                maintenance_task.result()
            except Exception:  # already logged by _run_startup_maintenance
                pass
        else:
            maintenance_task.cancel()
        try:
            await cleanup_task
        except asyncio.CancelledError:
            pass

        try:
            if settings.cleanup_on_shutdown:
                await asyncio.to_thread(_shutdown_cleanup)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("shutdown cleanup failed")
        finally:
            job_runner.shutdown(wait=False)
        logger.info("GitInsight backend stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    docs_url = "/docs" if settings.docs_enabled else None
    app = FastAPI(
        title=settings.app_name,
        version="2.0.0",
        description=(
            "AI codebase intelligence API. Analyze public GitHub repositories in temporary, "
            "isolated sessions. Repository code is never persisted."
        ),
        lifespan=lifespan,
        docs_url=docs_url,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return _error_response(exc.status_code, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Never echo rejected input (it can contain passwords).
        details = [
            {
                "field": ".".join(str(part) for part in error.get("loc", [])[1:]),
                "message": str(error.get("msg", "Invalid value")),
            }
            for error in exc.errors()[:20]
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "The request was invalid.",
                    "details": details,
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        code_map = {401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed"}
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return _error_response(
            exc.status_code, code_map.get(exc.status_code, "http_error"), message
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error: %s", type(exc).__name__)
        return _error_response(
            500, "internal_error", "An unexpected server error occurred."
        )

    app.add_middleware(
        RequestContextMiddleware, max_body_bytes=settings.max_request_bytes
    )
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    allowed_hosts = [host for host in settings.allowed_host_list if host != "*"]
    if allowed_hosts:
        # Render's internal health checks arrive at the container hostname:port and can use a
        # Host header that does not match the public onrender.com domain. Exempt only the
        # low-risk liveness/readiness paths to avoid false 400s while keeping host validation
        # for the rest of the application.
        health_exempt = {"/health", "/health/", "/api/v1/system/health", "/api/v1/system/health/"}

        from starlette.datastructures import Headers
        from starlette.middleware.trustedhost import TrustedHostMiddleware
        from starlette.responses import PlainTextResponse

        class TrustedHostMiddlewareWithExemptions(TrustedHostMiddleware):
            def __init__(self, app, *, exempt_paths: set[str], **kwargs):  # noqa: ANN001
                super().__init__(app, **kwargs)
                self.exempt_paths = exempt_paths

            async def __call__(self, scope, receive, send):  # noqa: ANN001
                if scope["type"] in {"http", "websocket"}:
                    path = scope.get("path", "")
                    if path in self.exempt_paths:
                        await self.app(scope, receive, send)
                        return
                # Replicate TrustedHostMiddleware behavior, but without www redirect surprises.
                if self.allow_any or scope["type"] not in {"http", "websocket"}:
                    await self.app(scope, receive, send)
                    return
                headers = Headers(scope=scope)
                host = headers.get("host", "").split(":")[0]
                for pattern in self.allowed_hosts:
                    if host == pattern or (
                        pattern.startswith("*") and host.endswith(pattern[1:])
                    ):
                        await self.app(scope, receive, send)
                        return
                await PlainTextResponse("Invalid host header", status_code=400)(
                    scope, receive, send
                )

        app.add_middleware(
            TrustedHostMiddlewareWithExemptions,
            allowed_hosts=allowed_hosts,
            exempt_paths=health_exempt,
            www_redirect=False,
        )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )

    app.include_router(api_router)

    @app.get("/", tags=["system"])
    def root() -> dict:
        return {
            "name": settings.app_name,
            "version": "2.0.0",
            "docs": docs_url,
            "health": "/health",
            "api": "/api/v1",
        }

    @app.get("/health", tags=["system"])
    def health() -> dict:
        from sqlalchemy import text

        from app.db.session import get_session_factory

        factory = get_session_factory()
        database = factory()
        try:
            database.execute(text("SELECT 1"))
            status = "ok"
        except Exception:  # noqa: BLE001
            status = "degraded"
        finally:
            database.close()
        return {
            "status": status,
            "service": settings.app_name,
            "version": "2.0.0",
            "environment": settings.environment,
        }

    return app


app = create_app()
