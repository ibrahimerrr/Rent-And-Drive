from typing import Optional
import jwt
from jwt import PyJWKClient
from fastapi import Depends, HTTPException, Header, status

from .config import Settings, get_settings
from .models import UserContext

_jwks_clients: dict[str, PyJWKClient] = {}


def _get_jwks_client(tenant_id: str) -> PyJWKClient:
    jwks_url = f"https://login.microsoftonline.com/{tenant_id}/discovery/v2.0/keys"
    if jwks_url not in _jwks_clients:
        _jwks_clients[jwks_url] = PyJWKClient(jwks_url)
    return _jwks_clients[jwks_url]


def validate_entra_token(token: str, settings: Settings) -> UserContext:
    """Validate a Microsoft Entra ID JWT (ID token or Access token) using OIDC JWKS."""
    if not settings.entra_client_id or not settings.entra_tenant_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Entra ID is not configured on the backend.",
        )

    try:
        jwks_client = _get_jwks_client(settings.entra_tenant_id)
        signing_key = jwks_client.get_signing_key_from_jwt(token)

        allowed_audiences = [
            settings.entra_client_id,
            f"api://{settings.entra_client_id}",
        ]

        # Decode and validate signature, expiration, and audience
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=allowed_audiences,
            options={"verify_iss": False},  # Verified below to support single & multi-tenant v2 tokens
        )

        issuer = claims.get("iss", "")
        if settings.entra_tenant_id not in ("common", "organizations", "consumers"):
            valid_issuers = {
                f"https://login.microsoftonline.com/{settings.entra_tenant_id}/v2.0",
                f"https://sts.windows.net/{settings.entra_tenant_id}/",
            }
            if issuer not in valid_issuers:
                raise jwt.InvalidIssuerError(f"Unexpected issuer: {issuer}")
        elif not (
            issuer.startswith("https://login.microsoftonline.com/")
            or issuer.startswith("https://sts.windows.net/")
        ):
            raise jwt.InvalidIssuerError(f"Unexpected issuer: {issuer}")

        user_id = claims.get("oid") or claims.get("sub")
        if not user_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token missing user identifier.")

        name = claims.get("name") or claims.get("preferred_username") or "Entra User"
        email = claims.get("preferred_username") or claims.get("email") or claims.get("upn") or "unknown@entra.local"

        return UserContext(user_id=user_id, name=name, email=email, auth_mode="entra_id")

    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid Microsoft Entra ID token: {exc}"
        ) from exc


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    x_demo_user: Optional[str] = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> UserContext:
    """Authenticate request via Microsoft Entra ID Bearer JWT (or local demo user in local dev only)."""
    if authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        if token == "local-demo-token" and settings.app_env == "local" and settings.allow_local_demo_auth:
            email = x_demo_user or "student@drivebook.local"
            return UserContext(
                user_id=f"local-{email}",
                name=email.split("@")[0].replace(".", " ").title(),
                email=email,
                auth_mode="local_demo",
            )
        return validate_entra_token(token, settings)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing Authorization Bearer token. Please sign in with Microsoft Entra ID.",
    )
