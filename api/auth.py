"""Who is calling the API, and what they are allowed to do.

There are no user accounts and no roles in this project yet, and this module
does not pretend there are. What exists is a set of API keys, each with a label
and two possible scopes:

* ``read`` - list records, read one, download a report or an image;
* ``write`` - run the model on an uploaded image and store the result.

The label is not decoration: it is written into ``created_by`` on every record
the key creates, so a record written over HTTP can be traced to a client. That is
the smallest honest answer to "who wrote this", and it is deliberately smaller
than the five-role model in the specification, which needs a real user store.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from api.settings import READ, WRITE


@dataclass(frozen=True)
class Identity:
    """The caller, as far as this API knows them."""

    label: str
    scopes: frozenset[str]
    authenticated: bool = True

    def can(self, scope: str) -> bool:
        return scope in self.scopes


# auto_error=False so a missing header reaches our own handler and gets a 401
# with a readable message instead of FastAPI's terse 403.
bearer_scheme = HTTPBearer(
    auto_error=False,
    scheme_name="ApiKey",
    description="The key from RIP_API_KEYS, sent as 'Authorization: Bearer <key>'.",
)


def _unauthorised(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def identify(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> Identity:
    """Resolve the caller, or raise 401. Never reveals which part was wrong."""
    settings = request.app.state.settings
    if settings.allow_anonymous:
        # Explicit, documented, and only sensible on localhost. /health says so.
        return Identity(label="anonymous", scopes=frozenset({READ, WRITE}), authenticated=False)

    if credentials is None or not (credentials.credentials or "").strip():
        raise _unauthorised("Send an API key: 'Authorization: Bearer <key>'. See docs/API.md.")

    presented = credentials.credentials.strip()
    match = None
    for key in settings.keys:
        # compare_digest on every key, so the time taken does not depend on how
        # much of the key was right.
        if hmac.compare_digest(key.secret, presented):
            match = key
    if match is None:
        raise _unauthorised("That API key is not valid.")
    return Identity(label=match.label, scopes=match.scopes)


def require_scope(scope: str):
    """Dependency factory: a valid key that also holds ``scope``."""

    def dependency(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    ) -> Identity:
        identity = identify(request, credentials)
        if not identity.can(scope):
            raise HTTPException(
                status_code=403,
                detail=f"The key {identity.label!r} may not {scope}; it holds {sorted(identity.scopes)}.",
            )
        return identity

    return dependency
