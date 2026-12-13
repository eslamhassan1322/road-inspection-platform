"""The REST API package.

``api.main:create_app`` builds the application. Everything the API does is a call
into ``app/`` - the same inference, severity, storage and report code the
Streamlit pages use - so there is no second implementation to keep in step.
"""

from __future__ import annotations

__all__ = ["create_app", "load_settings"]


def __getattr__(name: str):
    # Imported lazily so `import api` does not pull in FastAPI for callers that
    # only want the settings parser.
    if name == "create_app":
        from api.main import create_app

        return create_app
    if name == "load_settings":
        from api.settings import load_settings

        return load_settings
    raise AttributeError(name)
