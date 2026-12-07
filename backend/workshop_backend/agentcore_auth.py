"""Verify Cognito access tokens against one configured pool and app client."""

from __future__ import annotations

import re
from functools import lru_cache

import jwt

ISSUER = re.compile(r"https://cognito-idp\.([a-z0-9-]+)\.amazonaws\.com/([a-z0-9-]+_[A-Za-z0-9]+)")


@lru_cache(maxsize=8)
def key_set(issuer: str) -> jwt.PyJWKClient:
    if not ISSUER.fullmatch(issuer):
        raise ValueError("A Cognito user-pool issuer is required")
    return jwt.PyJWKClient(
        f"{issuer}/.well-known/jwks.json", cache_jwk_set=True, lifespan=300, timeout=10
    )


def access_subject(token: str, issuer: str, client_id: str) -> str:
    if not token or len(token) > 16000:
        raise ValueError("Missing or oversized access token")
    key = key_set(issuer).get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        issuer=issuer,
        options={"verify_aud": False, "require": ["sub", "exp", "iat", "token_use", "client_id"]},
    )
    if claims["token_use"] != "access" or claims["client_id"] != client_id:  # noqa: S105 - Cognito claim, not a credential
        raise ValueError("Access token belongs to another client or token use")
    subject = claims["sub"]
    if not isinstance(subject, str) or not re.fullmatch(r"[a-fA-F0-9-]{36}", subject):
        raise ValueError("Invalid Cognito subject")
    return subject
