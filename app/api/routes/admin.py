"""The staff's endpoints: see escalated cases, answer or close them.

Every request needs the header `X-Admin-Key`. Without ADMIN_API_KEY in the
settings, `create_app` leaves these endpoints out.
"""

import hmac
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from app.schemas.admin import Case, CaseDetails, Done, StaffReply
from app.services.escalations import Escalations

logger = logging.getLogger(__name__)

_key_header = APIKeyHeader(name="X-Admin-Key", auto_error=False)

_PROBLEMS = {
    "not_found": (404, "There is no such case."),
    "not_open": (409, "This case is already being answered or is resolved."),
    "channel_off": (503, "The user's channel is switched off. The case stays open."),
    "refused": (502, "The reply was not delivered. The case is open again."),
    "unknown": (504, "It is unknown whether the reply arrived. The case stays 'sending'."),
}


def require_admin(request: Request, key: Annotated[str | None, Security(_key_header)]) -> None:
    expected = request.app.state.settings.admin_api_key.get_secret_value()
    # Takes equally long wherever the first wrong character is.
    if not hmac.compare_digest((key or "").encode(), expected.encode()):
        logger.warning("admin_key_refused")
        raise HTTPException(401, "Wrong or missing X-Admin-Key", {"WWW-Authenticate": "APIKey"})


def get_escalations(request: Request) -> Escalations:
    if request.app.state.escalations is None:
        raise HTTPException(503, "No database or no channel is configured")
    return request.app.state.escalations


router = APIRouter(
    prefix="/admin/escalations", tags=["admin"], dependencies=[Depends(require_admin)]
)
Service = Annotated[Escalations, Depends(get_escalations)]


@router.get("")
async def list_cases(escalations: Service, resolved: bool = False) -> list[Case]:
    """Unfinished cases, oldest first. With `resolved=true`: the latest resolved ones."""
    return await escalations.list(resolved=resolved)


@router.get("/{case_id}")
async def read_case(case_id: int, escalations: Service) -> CaseDetails:
    """One case with the user's recent messages."""
    case = await escalations.get(case_id)
    if case is None:
        raise HTTPException(*_PROBLEMS["not_found"])
    return case


@router.post("/{case_id}/reply")
async def reply_to_case(case_id: int, body: StaffReply, escalations: Service) -> Done:
    """Send this text to the user's chat and resolve the case."""
    return _done(await escalations.reply(case_id, body.text))


@router.post("/{case_id}/close")
async def close_case(case_id: int, escalations: Service) -> Done:
    """Resolve the case without sending anything."""
    return _done(await escalations.close(case_id))


def _done(outcome: str) -> Done:
    if outcome in _PROBLEMS:
        raise HTTPException(*_PROBLEMS[outcome])
    return Done(status=outcome)
