"""Liveness and readiness checks.

`/health` asks "is the process able to answer?" and touches nothing else.
`/ready` asks "can it do its work?", which currently means: reach the database.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.database.engine import check_database
from app.schemas.health import HealthResponse, ReadinessResponse

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

READINESS_TIMEOUT_SECONDS = 2.0

DatabaseProbe = Callable[[], Awaitable[None]]


def database_probe(request: Request) -> DatabaseProbe | None:
    """The dependency that tests replace to simulate the database."""
    engine = request.app.state.engine
    return None if engine is None else partial(check_database, engine)


@router.get("/health")
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/ready", responses={503: {"model": ReadinessResponse}})
async def ready(
    response: Response,
    probe: Annotated[DatabaseProbe | None, Depends(database_probe)],
) -> ReadinessResponse:
    database = "ok"
    if probe is None:
        database = "not_configured"
    else:
        try:
            async with asyncio.timeout(READINESS_TIMEOUT_SECONDS):
                await probe()
        except Exception as error:  # Any failure means "not ready".
            # The type only: driver messages can name users and hosts.
            logger.warning("database_unreachable", extra={"error_type": type(error).__name__})
            database = "unreachable"

    if database != "ok":
        response.status_code = 503
        return ReadinessResponse(status="unavailable", database=database)
    return ReadinessResponse(status="ready", database=database)
