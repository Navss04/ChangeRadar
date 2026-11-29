from fastapi import APIRouter

from app.api.v1.endpoints.analysis import router as analysis_router
from app.api.v1.endpoints.health import router as health_router
from app.api.v1.endpoints.repositories import router as repositories_router
from app.api.v1.endpoints.risk_policies import router as risk_policies_router
from app.api.v1.endpoints.pull_requests import router as pull_requests_router
from app.api.v1.endpoints.github import router as github_router

router = APIRouter()

router.include_router(health_router, tags=["health"])
router.include_router(repositories_router, prefix="/repositories", tags=["repositories"])
router.include_router(analysis_router, prefix="/analysis", tags=["analysis"])
router.include_router(risk_policies_router, prefix="/risk-policies", tags=["risk-policies"])
router.include_router(pull_requests_router, tags=["pull-requests"])
router.include_router(github_router, prefix="/github", tags=["github"])
