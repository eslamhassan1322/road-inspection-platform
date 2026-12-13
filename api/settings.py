"""Configuration for the REST API, read from the environment.

Two rules shape this file:

1. **It fails closed.** With no key configured the API refuses to start, unless
   someone sets ``RIP_ALLOW_ANONYMOUS=1`` on purpose. An inspection API that is
   open because a variable was forgotten is worse than one that will not boot.
2. **A key is never printed.** ``ApiKey.__repr__`` shows the label and scopes and
   not the secret, so a traceback or a log line cannot leak it.

The format of ``RIP_API_KEYS`` is a comma-separated list of
``label:scopes:secret``. Scopes are ``read`` and ``write`` joined by ``+``:

    RIP_API_KEYS="inspector:read+write:PASTE-A-LONG-RANDOM-KEY,viewer:read:ANOTHER-KEY"

Generate a key with ``python -m api.mint_key --label inspector``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from app.config import DEFAULT_CONF, DEFAULT_IMGSZ, DEFAULT_IOU, MAX_IMAGE_MB

READ = "read"
WRITE = "write"
KNOWN_SCOPES = frozenset({READ, WRITE})


class ConfigurationError(RuntimeError):
    """Raised when the API cannot start safely with the current environment."""


@dataclass(frozen=True)
class ApiKey:
    """One client's credential: a label for attribution, and its scopes."""

    label: str
    secret: str = field(repr=False)
    scopes: frozenset[str] = frozenset({READ})

    def __repr__(self) -> str:  # pragma: no cover - trivial, but it matters
        return f"ApiKey(label={self.label!r}, scopes={sorted(self.scopes)})"

    def can(self, scope: str) -> bool:
        return scope in self.scopes


@dataclass(frozen=True)
class Settings:
    """Everything the application needs, resolved once at startup."""

    keys: tuple[ApiKey, ...] = ()
    allow_anonymous: bool = False
    db_path: Path | None = None
    weights_path: str | None = None
    max_upload_mb: int = MAX_IMAGE_MB
    conf: float = DEFAULT_CONF
    iou: float = DEFAULT_IOU
    imgsz: int = DEFAULT_IMGSZ

    @property
    def auth_mode(self) -> str:
        return "anonymous" if self.allow_anonymous else "api-keys"


def parse_keys(raw: str) -> tuple[ApiKey, ...]:
    """Turn ``RIP_API_KEYS`` into keys. Raises on anything malformed.

    A malformed entry is refused rather than skipped: silently dropping one key
    would leave a client that used to work with a confusing 401.
    """
    keys: list[ApiKey] = []
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(":")
        if len(parts) != 3:
            raise ConfigurationError(
                "Each entry in RIP_API_KEYS must be label:scopes:secret, "
                f"and this one has {len(parts)} part(s)."
            )
        label, scopes_raw, secret = (part.strip() for part in parts)
        if not label:
            raise ConfigurationError("Every key in RIP_API_KEYS needs a label; it is what the record will show.")
        if not secret:
            raise ConfigurationError(f"The key labelled {label!r} has an empty secret.")
        scopes = frozenset(part.strip().lower() for part in scopes_raw.split("+") if part.strip())
        if not scopes:
            raise ConfigurationError(f"The key labelled {label!r} has no scopes; use read, write, or read+write.")
        unknown = scopes - KNOWN_SCOPES
        if unknown:
            raise ConfigurationError(
                f"The key labelled {label!r} asks for unknown scope(s) {sorted(unknown)}; "
                f"the known ones are {sorted(KNOWN_SCOPES)}."
            )
        if any(existing.secret == secret for existing in keys):
            raise ConfigurationError("Two entries in RIP_API_KEYS share the same secret; they must be different.")
        keys.append(ApiKey(label=label, secret=secret, scopes=scopes))
    return tuple(keys)


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    """Read the environment into a ``Settings``. Raises when it is unsafe."""
    env = os.environ if environ is None else environ

    raw_keys = env.get("RIP_API_KEYS", "")
    keys = parse_keys(raw_keys) if raw_keys.strip() else ()
    allow_anonymous = env.get("RIP_ALLOW_ANONYMOUS", "").strip() == "1"

    if not keys and not allow_anonymous:
        raise ConfigurationError(
            "No API keys are configured, so the API will not start. Set RIP_API_KEYS "
            "(label:scopes:secret, see docs/API.md) and generate a key with "
            "python -m api.mint_key --label inspector. To run a local demo with no "
            "key at all, set RIP_ALLOW_ANONYMOUS=1 and keep the port on localhost."
        )

    def number(name: str, fallback: float) -> float:
        raw = env.get(name, "").strip()
        if not raw:
            return fallback
        try:
            return float(raw)
        except ValueError as error:
            raise ConfigurationError(f"{name} must be a number, not {raw!r}.") from error

    db_path = env.get("RIP_DB_PATH", "").strip()
    weights_path = env.get("RIP_WEIGHTS_PATH", "").strip()

    settings = Settings(
        keys=keys,
        allow_anonymous=allow_anonymous,
        db_path=Path(db_path) if db_path else None,
        weights_path=weights_path or None,
        max_upload_mb=int(number("RIP_MAX_UPLOAD_MB", MAX_IMAGE_MB)),
        conf=number("RIP_CONF", DEFAULT_CONF),
        iou=number("RIP_IOU", DEFAULT_IOU),
        imgsz=int(number("RIP_IMGSZ", DEFAULT_IMGSZ)),
    )
    if not 0.0 < settings.conf < 1.0:
        raise ConfigurationError("RIP_CONF must be between 0 and 1, exclusive.")
    if not 0.0 < settings.iou < 1.0:
        raise ConfigurationError("RIP_IOU must be between 0 and 1, exclusive.")
    if settings.max_upload_mb < 1:
        raise ConfigurationError("RIP_MAX_UPLOAD_MB must be at least 1.")
    return settings
