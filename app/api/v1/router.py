from fastapi import APIRouter

from app.api.v1.endpoints.analysis import router as analysis_router
from app.api.v1.endpoints.health import router as health_router
from app.api.v1.endpoints.repositories import router as repositories_router

router = APIRouter()

router.include_router(health_router, tags=["health"])
router.include_router(repositories_router, prefix="/repositories", tags=["repositories"])
router.include_router(analysis_router, prefix="/analysis", tags=["analysis"])
