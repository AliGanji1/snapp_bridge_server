import logging
from collections.abc import AsyncIterator
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from snapp_bridge.auth import invalid_admin_token
from snapp_bridge.models import Admin, SessionStatus
from snapp_bridge.resources import Resources
from snapp_bridge.schemas import (
    AccessStatus,
    AdminLogin,
    AdminPasswordChange,
    AdminToken,
    CheckAccess,
    ErrorResponse,
    GrantedAccess,
    OtpChallenge,
    OtpPoll,
    SessionPage,
    SessionView,
    SessionVouchers,
    StartOtp,
    SupportSettings,
    UpdateSupportSettings,
    ValidateCode,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")
admin = APIRouter(prefix="/admin", tags=["Admin"])
app = APIRouter(prefix="/app", tags=["App"])
bearer = HTTPBearer(auto_error=False)


def resources(request: Request) -> Resources:
    return cast(Resources, request.app.state.resources)


CurrentResources = Annotated[Resources, Depends(resources)]


async def get_db(current: CurrentResources) -> AsyncIterator[AsyncSession]:
    async with current.database() as db:
        yield db


Database = Annotated[AsyncSession, Depends(get_db)]


async def get_admin(
    db: Database,
    current: CurrentResources,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> UUID:
    if credentials is None or len(credentials.credentials) > 2048:
        raise invalid_admin_token()
    return await current.auth.authenticate(db, credentials.credentials)


AdminIdentity = Annotated[UUID, Depends(get_admin)]


def client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


@admin.post("/login")
async def login(
    request: Request, body: AdminLogin, db: Database, current: CurrentResources
) -> AdminToken:
    return await current.auth.login(db, body, client_ip(request))


@admin.patch(
    "/password",
    status_code=204,
    response_class=Response,
    responses={403: {"model": ErrorResponse, "description": "Current password is invalid"}},
)
async def change_password(
    body: AdminPasswordChange, admin_id: AdminIdentity, db: Database, current: CurrentResources
) -> Response:
    await current.auth.change_password(db, admin_id, body)
    logger.info("admin_password_changed", extra={"admin_id": str(admin_id)})
    return Response(status_code=204)


@admin.get("/settings", dependencies=[Depends(get_admin)])
@app.get("/settings")
async def get_support_settings(db: Database) -> SupportSettings:
    async with db.begin():
        support_url = await db.scalar(select(Admin.support_url))
    return SupportSettings(support_url=support_url)


@admin.patch("/settings")
async def update_support_settings(
    body: UpdateSupportSettings, admin_id: AdminIdentity, db: Database
) -> SupportSettings:
    async with db.begin():
        row = await db.get(Admin, admin_id)
        if row is None:
            raise invalid_admin_token()
        row.support_url = body.support_url
    logger.info("support_settings_updated", extra={"admin_id": str(admin_id)})
    return SupportSettings(support_url=body.support_url)


@admin.get("/sessions")
async def list_sessions(
    _: AdminIdentity,
    db: Database,
    current: CurrentResources,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=10_000_000)] = 0,
) -> SessionPage:
    async with db.begin():
        return await current.sessions.list(db, limit, offset)


@admin.post(
    "/sessions/otp/start",
    status_code=201,
    responses={502: {"model": ErrorResponse, "description": "Upstream sign-in error"}},
)
async def start_otp(
    body: StartOtp, admin_id: AdminIdentity, current: CurrentResources
) -> OtpChallenge:
    result = await current.otp.start(admin_id, body.phone_number)
    logger.info("otp_started", extra={"admin_id": str(admin_id), "login_id": str(result.login_id)})
    return result


@admin.post(
    "/sessions/otp/{login_id}/poll",
    responses={
        410: {"model": ErrorResponse, "description": "OTP request expired"},
        502: {"model": ErrorResponse, "description": "Upstream sign-in error"},
    },
)
async def poll_otp(
    login_id: UUID, admin_id: AdminIdentity, db: Database, current: CurrentResources
) -> OtpPoll:
    return await current.otp.poll(db, admin_id, login_id)


@admin.get("/sessions/{session_id}")
async def get_session(
    session_id: UUID, _: AdminIdentity, db: Database, current: CurrentResources
) -> SessionView:
    async with db.begin():
        return current.sessions.view(await current.sessions.get(db, session_id))


@admin.get(
    "/sessions/{session_id}/vouchers",
    responses={
        409: {"model": ErrorResponse, "description": "Snapp session credentials are invalid"},
        502: {"model": ErrorResponse, "description": "Upstream voucher or refresh error"},
    },
)
async def list_vouchers(
    session_id: UUID,
    _: AdminIdentity,
    db: Database,
    current: CurrentResources,
    refresh: bool = False,
) -> SessionVouchers:
    return await current.vouchers.list(db, session_id, bypass_cache=refresh)


@admin.post("/sessions/{session_id}/regenerate-code")
async def regenerate_code(
    session_id: UUID, admin_id: AdminIdentity, db: Database, current: CurrentResources
) -> SessionView:
    async with db.begin():
        result = current.sessions.view(await current.sessions.regenerate(db, session_id))
    logger.info(
        "session_code_regenerated", extra={"admin_id": str(admin_id), "session_id": str(session_id)}
    )
    return result


@admin.post("/sessions/{session_id}/activate")
async def activate(
    session_id: UUID, admin_id: AdminIdentity, db: Database, current: CurrentResources
) -> SessionView:
    return await set_status(session_id, admin_id, db, current, SessionStatus.ACTIVE)


@admin.post("/sessions/{session_id}/deactivate")
async def deactivate(
    session_id: UUID, admin_id: AdminIdentity, db: Database, current: CurrentResources
) -> SessionView:
    return await set_status(session_id, admin_id, db, current, SessionStatus.INACTIVE)


async def set_status(
    session_id: UUID, admin_id: UUID, db: AsyncSession, current: Resources, status: SessionStatus
) -> SessionView:
    async with db.begin():
        result = current.sessions.view(await current.sessions.set_status(db, session_id, status))
    logger.info(
        "session_status_set",
        extra={"admin_id": str(admin_id), "session_id": str(session_id), "status": status.value},
    )
    return result


@admin.delete("/sessions/{session_id}", status_code=204, response_class=Response)
async def delete_session(
    session_id: UUID, admin_id: AdminIdentity, db: Database, current: CurrentResources
) -> Response:
    async with db.begin():
        await current.sessions.delete(db, session_id)
    logger.info("session_deleted", extra={"admin_id": str(admin_id), "session_id": str(session_id)})
    return Response(status_code=204)


@app.post("/validate-code")
async def validate_code(
    request: Request, body: ValidateCode, db: Database, current: CurrentResources
) -> GrantedAccess:
    return await current.access.validate(db, body, client_ip(request))


@app.post("/check-access")
async def check_access(
    request: Request, body: CheckAccess, db: Database, current: CurrentResources
) -> AccessStatus:
    return await current.access.check(db, body.access_reference, client_ip(request))


router.include_router(admin)
router.include_router(app)
