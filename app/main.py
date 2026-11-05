import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from app.api.v1.router import router as v1_router
from app.core.exceptions import (
    BranchNotFoundError,
    ChangeRadarException,
    CloneError,
    InvalidRepositoryURLError,
    RemoteRepositoryNotFoundError,
    RepositoryNotFoundError,
)
from app.database import init_db

logger = logging.getLogger(__name__)

TEMPLATE_PATH = Path(__file__).parent / "templates" / "dashboard.html"


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("ChangeRadar API starting up")
    init_db()
    logger.info("Database tables initialised")
    yield
    logger.info("ChangeRadar API shutting down")


app = FastAPI(
    title="ChangeRadar API",
    version="0.1.0",
    description="AI-Powered Code Change Impact Analysis",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", response_class=HTMLResponse)
def get_dashboard():
    """Serve the ChangeRadar interactive web dashboard."""
    if TEMPLATE_PATH.exists():
        return HTMLResponse(content=TEMPLATE_PATH.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>ChangeRadar API</h1><p>Visit <a href='/docs'>/docs</a> for Swagger documentation.</p>")


app.include_router(v1_router, prefix="/api/v1")


@app.exception_handler(InvalidRepositoryURLError)
async def invalid_repo_url_handler(request: Request, exc: InvalidRepositoryURLError):
    logger.warning("Invalid repository URL: %s", exc.message)
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": exc.message, "error_type": "InvalidRepositoryURL"},
    )


@app.exception_handler(RemoteRepositoryNotFoundError)
async def remote_repo_not_found_handler(request: Request, exc: RemoteRepositoryNotFoundError):
    logger.warning("Remote repository not found: %s", exc.message)
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": exc.message, "error_type": "RemoteRepositoryNotFound"},
    )


@app.exception_handler(BranchNotFoundError)
async def branch_not_found_handler(request: Request, exc: BranchNotFoundError):
    logger.warning("Branch not found: %s", exc.message)
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": exc.message, "error_type": "BranchNotFound"},
    )


@app.exception_handler(CloneError)
async def clone_error_handler(request: Request, exc: CloneError):
    logger.error("Clone error: %s", exc.message)
    return JSONResponse(
        status_code=status.HTTP_502_BAD_GATEWAY,
        content={"detail": exc.message, "error_type": "CloneError"},
    )


@app.exception_handler(RepositoryNotFoundError)
async def repo_not_found_handler(request: Request, exc: RepositoryNotFoundError):
    logger.warning("Repository not found: %s", exc.message)
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": exc.message, "error_type": "RepositoryNotFound"},
    )


@app.exception_handler(ChangeRadarException)
async def generic_changeradar_handler(request: Request, exc: ChangeRadarException):
    logger.error("ChangeRadar application error: %s", exc.message)
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": exc.message, "error_type": "ApplicationError"},
    )


@app.exception_handler(Exception)
def global_exception_handler(request: Request, exc: Exception):
    logger.exception("Unhandled server exception processing %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": f"Internal Server Error: {str(exc)}",
            "error_type": type(exc).__name__,
            "path": request.url.path,
        },
    )
