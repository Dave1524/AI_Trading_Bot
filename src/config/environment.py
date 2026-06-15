"""Application environment resolution (development vs production).

The deployment environment is selected by the ``APP_ENV`` env var. Local dev
machines default to ``development``; the production VPS sets
``APP_ENV=production`` in its systemd units. Unknown values fail safe to
``development`` so a typo never silently enables production behavior.

See ADR-006 and Docs/DOC-011-Environments.md for the dev/prod model.
"""

import os

_DEVELOPMENT = "development"
_PRODUCTION = "production"
_ALIASES = {
    "dev": _DEVELOPMENT,
    "development": _DEVELOPMENT,
    "prod": _PRODUCTION,
    "production": _PRODUCTION,
}


def app_env() -> str:
    """Resolved environment — ``'production'`` or ``'development'`` (default)."""
    raw = os.environ.get("APP_ENV", _DEVELOPMENT).strip().lower()
    return _ALIASES.get(raw, _DEVELOPMENT)


def is_production() -> bool:
    return app_env() == _PRODUCTION


def is_development() -> bool:
    return app_env() == _DEVELOPMENT
