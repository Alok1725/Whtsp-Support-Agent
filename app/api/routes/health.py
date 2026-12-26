"""Liveness check: is the process up and able to answer HTTP?

It deliberately touches no database or external API. A readiness check for the
database is added with the database (Milestone 1.2).
"""

from fastapi import APIRouter

from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> HealthResponse:
    return HealthResponse(status="ok")
