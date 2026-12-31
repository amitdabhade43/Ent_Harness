"""Credential resolution contracts for hosted model providers."""

import os
from typing import Protocol
from urllib.parse import urlsplit


class CredentialResolutionError(RuntimeError):
    """Raised when a credential reference cannot be resolved safely."""


class CredentialResolver(Protocol):
    async def resolve(self, credential_ref: str | None, *, tenant_id: str) -> str | None:
        """Resolve a credential reference without returning it to callers or logs."""


class EnvironmentCredentialResolver:
    """Development resolver for explicit env://NAME references only.

    Production secret://, vault:// and cloud secret-manager references require an
    injected implementation backed by the organization's approved secret manager.
    """

    async def resolve(self, credential_ref: str | None, *, tenant_id: str) -> str | None:
        del tenant_id
        if credential_ref is None:
            return None
        parsed = urlsplit(credential_ref)
        if parsed.scheme != "env" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
            raise CredentialResolutionError(
                "This deployment has no resolver for the configured credential reference."
            )
        if not parsed.netloc.replace("_", "").isalnum():
            raise CredentialResolutionError("Environment credential reference is invalid.")
        value = os.getenv(parsed.netloc)
        if not value:
            # pydantic-settings reads declared fields from .env but intentionally ignores
            # unknown credential names. Resolve env:// references from the development
            # .env file as well, without loading its values into application settings.
            try:
                from dotenv import dotenv_values

                value = dotenv_values(".env").get(parsed.netloc)
            except ImportError:
                value = None
        if not value:
            raise CredentialResolutionError("Referenced environment credential is not configured.")
        if any(character in value for character in "\r\n"):
            raise CredentialResolutionError("Resolved credential has an invalid format.")
        return value
