
from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
EXPECTED_DATABASE_NAME = "macroops_backend"


class Settings(BaseSettings):
    DATABASE_URL: str = Field(repr=False)
    GEMINI_API_KEY: str
    WRITE_API_TOKEN: SecretStr | None = Field(default=None, repr=False)

    model_config = SettingsConfigDict(
        env_file=BACKEND_ENV_FILE,
        extra="ignore",
    )

    @field_validator("WRITE_API_TOKEN")
    @classmethod
    def validate_write_api_token(
        cls,
        value: SecretStr | None,
    ) -> SecretStr | None:
        if value is None or not value.get_secret_value():
            return None

        token = value.get_secret_value()
        if len(token) < 32 or token.strip() != token:
            raise ValueError(
                "WRITE_API_TOKEN must contain at least 32 characters "
                "without surrounding whitespace."
            )
        return value

    def __init__(self, **values: Any) -> None:
        try:
            super().__init__(**values)
        except ValidationError as error:
            fields = sorted(
                {
                    ".".join(str(part) for part in detail["loc"])
                    for detail in error.errors(include_input=False)
                }
            )
            if fields:
                message = (
                    "Invalid application configuration for setting(s): "
                    f"{', '.join(fields)}."
                )
            else:
                message = "Invalid application configuration."
            raise RuntimeError(message) from None

        self._validate_database_url()

    def _validate_database_url(self) -> None:
        try:
            database_url = make_url(self.DATABASE_URL)
        except (ArgumentError, TypeError):
            raise RuntimeError(
                "DATABASE_URL must be a valid PostgreSQL URL targeting "
                f"'{EXPECTED_DATABASE_NAME}'."
            ) from None

        if (
            database_url.get_backend_name() != "postgresql"
            or database_url.database != EXPECTED_DATABASE_NAME
        ):
            raise RuntimeError(
                "DATABASE_URL must target PostgreSQL database "
                f"'{EXPECTED_DATABASE_NAME}'."
            )


settings = Settings()
