import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from app.api.v1.router import router as v1_router

logger = logging.getLogger(__name__)

TEMPLATE_PATH = Path(__file__).parent / "templates" / "dashboard.html"


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("ChangeRadar API starting up")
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
