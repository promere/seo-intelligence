from contextlib import asynccontextmanager
import time
import os
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.v1.health import router as health_router
from app.api.v1.router import api_v1_router
from app.core.config import settings
from app.core.database import async_engine
from app.core.logging import logger, setup_logging
from app.core.security import SecurityMiddleware
from app.integrations.base import IntegrationError


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    setup_logging()
    logger.info("Starting Promere SEO Intelligence application", env=settings.environment)
    yield
    # Shutdown
    logger.info("Shutting down Promere SEO Intelligence application")
    await async_engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Promere SEO Intelligence API",
        description="Local SEO intelligence for Search Console, site audits and optimization.",
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    # 1. CORS
    app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins,
                       allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'],
                       allow_headers=['Content-Type', 'X-Requested-With'])

    # 2. Cross-origin state mutation protection (Origin check + X-Requested-With)
    app.add_middleware(SecurityMiddleware)

    if os.environ.get("SEO_DEMO")=="1":
        @app.middleware("http")
        async def demo_external_actions(request, call_next):
            path=request.url.path
            blocked=("/gsc/" in path or path.endswith("/audit/runs") or "/indexing/queue" in path
                     or "/sitemaps/refresh" in path or "/notifications/delivery" in path
                     or "/operations/" in path or path.endswith(("/indexing/automatic", "/sitemaps/schedule")))
            if blocked and request.method in {"POST","PUT","PATCH","DELETE"}:
                return JSONResponse({"detail":"External and system operations are disabled in the synthetic demo."},status_code=409)
            return await call_next(request)

    # 3. Request timing & structured logging middleware
    @app.middleware("http")
    async def add_process_time_and_log(request: Request, call_next):
        start_time = time.perf_counter()
        response = await call_next(request)
        process_time = time.perf_counter() - start_time
        response.headers["X-Process-Time"] = f"{process_time:.4f}s"
        return response

    # 4. Exception handlers
    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": jsonable_encoder(exc.errors(), exclude={"ctx"})},
        )

    @app.exception_handler(IntegrationError)
    async def integration_exception_handler(request: Request, exc: IntegrationError):
        logger.error("External integration error", error=str(exc))
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"detail": f"Integration error: {exc}"},
        )

    @app.exception_handler(Exception)
    async def general_exception_handler(request: Request, exc: Exception):
        logger.error("Unhandled server exception", exc_info=True)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "An internal server error occurred."},
        )

    # 5. Health checks at root level
    app.include_router(health_router)

    # 6. API v1 routes
    app.include_router(api_v1_router, prefix=settings.api_v1_prefix)

    return app


app = create_app()
