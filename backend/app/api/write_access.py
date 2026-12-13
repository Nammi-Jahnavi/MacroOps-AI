from secrets import compare_digest

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings


_bearer_scheme = HTTPBearer(auto_error=False)


def require_write_access(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> None:
    configured_token = settings.WRITE_API_TOKEN
    if configured_token is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Write operations are disabled until WRITE_API_TOKEN is configured.",
        )

    if (
        credentials is None
        or credentials.scheme.casefold() != "bearer"
        or not compare_digest(
            credentials.credentials,
            configured_token.get_secret_value(),
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A valid write access token is required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
