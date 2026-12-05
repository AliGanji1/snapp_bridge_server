from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ADMIN_PASSWORD_MIN_LENGTH = 12
ADMIN_PASSWORD_MAX_LENGTH = 1024

SNAPP_OAUTH_BASE_URL = "https://oauth-passenger.snapp.site"
_SNAPP_LOCALE = "fa-IR"
_SNAPP_APP_NAME = "passenger-pwa"
_SNAPP_OAUTH_HEADERS = {
    "content-type": "application/json",
    "app-version": "pwa",
    "x-app-name": _SNAPP_APP_NAME,
    "x-app-version": "v18.50.1",
}
SNAPP_OTP_HEADERS = {
    **_SNAPP_OAUTH_HEADERS,
    "accept": "*/*",
    "locale": _SNAPP_LOCALE,
    "referer": "https://app.snapp.taxi/",
}
SNAPP_REFRESH_HEADERS = {**_SNAPP_OAUTH_HEADERS, "accept": "application/json"}

SNAPP_VOUCHER_URL = "https://app.snapp.taxi/api/v1/promotion-center/list"
SNAPP_VOUCHER_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
    "locale": _SNAPP_LOCALE,
    "x-app-name": _SNAPP_APP_NAME,
    "x-app-version": "5.8.1",
    "referer": "https://voucher-center.snapp.ir/",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), extra="ignore", hide_input_in_errors=True
    )

    database_url: str = Field(repr=False)
    redis_url: str = Field(repr=False)
    jwt_secret: SecretStr
    token_encryption_key: SecretStr
    access_code_hmac_key: SecretStr

    bootstrap_admin_password: SecretStr | None = None

    cors_allowed_origins: list[str] = Field(default_factory=list)
    enable_api_docs: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    admin_token_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    admin_login_failure_limit: int = Field(default=8, ge=1, le=100)
    access_reference_ttl_seconds: int = Field(default=900, ge=60, le=86400)
    access_failure_limit: int = Field(default=10, ge=1, le=100)
    access_lockout_seconds: int = Field(default=300, ge=1, le=3600)
    access_requests_per_minute: int = Field(default=120, ge=1, le=10000)

    otp_starts_per_minute: int = Field(default=8, ge=1, le=100)
    otp_max_ttl_seconds: int = Field(default=600, ge=15, le=3600)

    snapp_client_id: str = "ios_sadjfhasd9871231hfso234"
    snapp_client_secret: SecretStr = SecretStr("23497shjlf982734-=1031nln")
    snapp_raw_fingerprint: SecretStr | None = None
    snapp_timeout_seconds: float = Field(default=8, gt=0, le=30)
    snapp_retry_count: int = Field(default=2, ge=0, le=3)
    snapp_voucher_cache_ttl_seconds: int = Field(default=90, ge=1, le=300)

    @field_validator("jwt_secret", "access_code_hmac_key")
    @classmethod
    def validate_secret_length(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode()) < 32:
            raise ValueError("Must contain at least 32 bytes")
        return value

    @field_validator("token_encryption_key")
    @classmethod
    def validate_encryption_key(cls, value: SecretStr) -> SecretStr:
        Fernet(value.get_secret_value().encode())
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
