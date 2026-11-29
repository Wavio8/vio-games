from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import EmailStr, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "production"] = "development"
    public_origin: str = ""
    render_external_url: str = ""
    database_url: SecretStr
    app_secret: SecretStr = Field(min_length=32)

    otp_ttl_seconds: int = Field(default=300, ge=30, le=900)
    otp_attempts: int = Field(default=5, ge=1, le=10)
    otp_cooldown_seconds: int = Field(default=60, ge=10, le=600)
    mail_per_email_hour: int = Field(default=5, ge=1)
    mail_per_ip_hour: int = Field(default=20, ge=1)
    mail_per_day: int = Field(default=250, ge=1)
    access_ttl_seconds: int = Field(default=900, ge=60, le=3600)
    refresh_ttl_days: int = Field(default=14, ge=1, le=90)

    mail_backend: Literal["smtp", "relay"] = "smtp"
    mail_from: EmailStr = "login@arcade.example.com"
    mail_timeout_seconds: int = Field(default=8, ge=2, le=30)
    smtp_host: str = "mailpit"
    smtp_port: int = Field(default=1025, ge=1, le=65535)
    smtp_tls: Literal["none", "starttls", "ssl"] = "none"
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    mail_relay_url: str = ""
    mail_relay_secret: SecretStr = SecretStr("")

    @property
    def production(self) -> bool:
        return self.app_env == "production"

    @model_validator(mode="after")
    def validate_deployment(self):
        self.public_origin = (
            self.public_origin or self.render_external_url
            or ("" if self.production else "http://localhost:8000")
        ).rstrip("/")
        origin = urlsplit(self.public_origin)
        if (
            origin.scheme not in ({"https"} if self.production else {"http", "https"})
            or not origin.hostname or origin.username is not None
            or origin.path or origin.query or origin.fragment
        ):
            raise ValueError("PUBLIC_ORIGIN must be a single browser origin")
        if self.mail_backend == "relay":
            relay = urlsplit(self.mail_relay_url)
            if (
                relay.scheme != "https" or not relay.hostname
                or relay.username is not None or relay.query or relay.fragment
                or len(self.mail_relay_secret.get_secret_value()) < 32
            ):
                raise ValueError("The relay needs an HTTPS URL and a 32+ character secret")
        if self.production:
            domain = self.mail_from.rsplit("@", 1)[1]
            if domain == "example.com" or domain.endswith(".example.com"):
                raise ValueError("Configure a verified MAIL_FROM for production")
            if self.app_secret.get_secret_value().startswith("local-example-"):
                raise ValueError("Generate a unique APP_SECRET for production")
            if self.mail_backend == "smtp" and self.smtp_tls == "none":
                raise ValueError("Production SMTP requires TLS")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
