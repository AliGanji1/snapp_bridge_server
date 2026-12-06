from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Enum, ForeignKey, String, Text, UniqueConstraint, Uuid, true
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from snapp_bridge.database import UTCDateTime, utc_now


class Base(DeclarativeBase):
    pass


class SessionStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class Admin(Base):
    __tablename__ = "admins"
    __table_args__ = (
        CheckConstraint("singleton = 1", name="ck_admins_singleton"),
        UniqueConstraint("singleton", name="uq_admins_singleton"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    singleton: Mapped[bool] = mapped_column(server_default=true())
    hashed_password: Mapped[str] = mapped_column(Text)
    support_url: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class AccountSession(Base):
    __tablename__ = "account_sessions"
    __table_args__ = (
        UniqueConstraint("code_hash", name="uq_account_sessions_code_hash"),
        UniqueConstraint("source_login_id", name="uq_account_sessions_source_login_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    created_by_admin_id: Mapped[UUID] = mapped_column(ForeignKey("admins.id"), index=True)
    source_login_id: Mapped[UUID] = mapped_column(Uuid)
    phone_number: Mapped[str] = mapped_column(String(11))
    status: Mapped[SessionStatus] = mapped_column(
        Enum(
            SessionStatus,
            name="session_status",
            values_callable=lambda statuses: [status.value for status in statuses],
            create_constraint=True,
            native_enum=False,
        ),
        default=SessionStatus.ACTIVE,
    )
    encrypted_access_token: Mapped[str] = mapped_column(Text)
    encrypted_refresh_token: Mapped[str] = mapped_column(Text)
    code_hash: Mapped[str] = mapped_column(String(64))
    encrypted_code: Mapped[str] = mapped_column(Text)
    access_version: Mapped[UUID] = mapped_column(Uuid, default=uuid4)
    failed_attempt_count: Mapped[int] = mapped_column(default=0)
    failed_attempt_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)
    last_validated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
