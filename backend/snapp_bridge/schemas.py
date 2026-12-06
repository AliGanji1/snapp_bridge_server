import re
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    HttpUrl,
    SecretStr,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)

from snapp_bridge.config import ADMIN_PASSWORD_MAX_LENGTH, ADMIN_PASSWORD_MIN_LENGTH
from snapp_bridge.models import SessionStatus

DIGIT_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
ACCESS_CODE_PATTERN = re.compile(r"[0-9]{10}")
AccessReference = Annotated[str, StringConstraints(min_length=1, max_length=2048)]
_SUPPORT_URL_MAX_LENGTH = 2048
_SUPPORT_URL = TypeAdapter(HttpUrl)
_TELEGRAM_HANDLE = re.compile(r"@([A-Za-z][A-Za-z0-9_]{3,31})")


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AdminLogin(RequestModel):
    password: SecretStr = Field(min_length=1, max_length=ADMIN_PASSWORD_MAX_LENGTH)


class AdminPasswordChange(RequestModel):
    current_password: SecretStr = Field(min_length=1, max_length=ADMIN_PASSWORD_MAX_LENGTH)
    new_password: SecretStr = Field(
        min_length=ADMIN_PASSWORD_MIN_LENGTH, max_length=ADMIN_PASSWORD_MAX_LENGTH
    )


class SupportSettings(BaseModel):
    support_url: str | None


class UpdateSupportSettings(RequestModel):
    support_url: str | None = Field(max_length=_SUPPORT_URL_MAX_LENGTH)

    @field_validator("support_url")
    @classmethod
    def normalize_support_url(cls, value: str | None) -> str | None:
        if value is None or not (value := value.strip()):
            return None
        if handle := _TELEGRAM_HANDLE.fullmatch(value):
            value = f"https://t.me/{handle[1]}"
        url = _SUPPORT_URL.validate_python(value)
        if url.username is not None or url.password is not None:
            raise ValueError("The support URL must not contain credentials")
        canonical = str(url)
        if len(canonical) > _SUPPORT_URL_MAX_LENGTH:
            raise ValueError("The support URL is too long")
        return canonical


class AdminToken(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class StartOtp(RequestModel):
    phone_number: str = Field(min_length=1, max_length=40)

    @field_validator("phone_number")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        phone = re.sub(r"[\s()-]", "", value.translate(DIGIT_TRANSLATION))
        if phone.startswith("+98"):
            phone = "0" + phone[3:]
        elif phone.startswith("0098"):
            phone = "0" + phone[4:]
        if not re.fullmatch(r"09[0-9]{9}", phone):
            raise ValueError("Enter a valid Iranian mobile number")
        return phone


class OtpChallenge(BaseModel):
    login_id: UUID
    recipient: str
    expires_in: int
    poll_interval: int


class SessionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    phone_number: str
    code: str
    status: SessionStatus
    failed_attempt_count: int
    created_at: AwareDatetime
    updated_at: AwareDatetime
    last_validated_at: AwareDatetime | None


class VoucherCategory(BaseModel):
    id: int
    title: str
    selected_icon: str | None = None


class Voucher(BaseModel):
    title: str
    badges: list[str] = Field(default_factory=list)
    categories: list[int] = Field(default_factory=list)
    promotion_code: str | None = None
    venture_icon: str | None = None
    venture_title: str | None = None
    remain_use_times: int | None = None
    discount_price: int | FiniteFloat | None = None

    @field_validator("badges", mode="before")
    @classmethod
    def badge_text(cls, value: object) -> object:
        if isinstance(value, list):
            return [badge.get("text") if isinstance(badge, dict) else badge for badge in value]
        return value


class SessionVouchers(BaseModel):
    categories: list[VoucherCategory]
    vouchers: list[Voucher]


class OtpPoll(BaseModel):
    status: Literal["pending", "completed"]
    session: SessionView | None = None


class SessionPage(BaseModel):
    items: list[SessionView]
    total: int
    limit: int
    offset: int


class ValidateCode(RequestModel):
    code: str | None = Field(default=None, min_length=1, max_length=10)
    access_reference: AccessReference | None = None

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str | None) -> str | None:
        if value is None:
            return value
        code = value.translate(DIGIT_TRANSLATION)
        if not ACCESS_CODE_PATTERN.fullmatch(code):
            raise ValueError("Enter a ten-digit access code")
        return code

    @model_validator(mode="after")
    def require_one_credential(self) -> Self:
        if (self.code is None) == (self.access_reference is None):
            raise ValueError("Provide exactly one access credential")
        return self


class CheckAccess(RequestModel):
    access_reference: AccessReference


class AccessStatus(BaseModel):
    status: Literal["active"] = "active"


class GrantedAccess(AccessStatus):
    access_reference: str
    access_token: str
    refresh_token: str


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
