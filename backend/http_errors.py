"""HTTP error translation for Mission Control service errors.

Each service error already carries ``status_code`` and ``detail`` (see
ManualJobImportError, ImportedRoleVerificationError, ApplicationAutofillError).
FastAPI exception handlers below map them to identical
HTTP responses, so routes stay thin and behaviour is unchanged.

ConfigurationError is a plain ValueError with no HTTP contract: GET routes map
it to 500 (saved data unreadable) while PUT maps it to 400 (client payload
invalid). Those route-level handlers stay in place intentionally.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from backend.repositories.job_repository import RepositoryStateError
from backend.services.application_autofill import ApplicationAutofillError
from backend.services.imported_role_verification import ImportedRoleVerificationError
from backend.services.manual_job_import import ManualJobImportError

logger = logging.getLogger(__name__)


def service_error_response(exc: Any) -> JSONResponse:
    """Build the HTTP response for a service error, preserving its contract."""
    status_code = int(getattr(exc, "status_code", 500) or 500)
    detail: Any = getattr(exc, "detail", None)
    if detail is None:
        message = getattr(exc, "message", None) or str(exc)
        code = getattr(exc, "code", None)
        detail = {"code": code or "error", "message": message}
        if getattr(exc, "apply_url", None):
            detail["apply_url"] = exc.apply_url
        if getattr(exc, "diagnostic_id", None):
            detail["diagnostic_id"] = exc.diagnostic_id
        if getattr(exc, "diagnostics", None):
            detail["diagnostics"] = exc.diagnostics
    return JSONResponse(status_code=status_code, content={"detail": detail})


async def service_error_handler(request: Request, exc: Exception) -> JSONResponse:
    return service_error_response(exc)


async def repository_state_error_handler(request: Request, exc: RepositoryStateError) -> JSONResponse:
    logging.error("Refusing operation because local %s state is invalid or unreadable", exc.label)
    return JSONResponse(
        status_code=503,
        content={
            "detail": (
                f"The local {exc.label} file is invalid or unreadable. No replacement was written. "
                "Restore a known-good backup or repair the file, then retry."
            )
        },
    )


SERVICE_ERROR_TYPES = (
    ManualJobImportError,
    ImportedRoleVerificationError,
    ApplicationAutofillError,
)


def register_service_error_handlers(app: Any) -> None:
    """Register one handler per service error type (FastAPI needs exact types)."""
    for error_type in SERVICE_ERROR_TYPES:
        app.exception_handler(error_type)(service_error_handler)
    app.exception_handler(RepositoryStateError)(repository_state_error_handler)


# ---------------------------------------------------------------------------
# Route-level error translation for plain domain errors.
#
# Services raise ValueError (bad input -> 400), KeyError (missing -> 404), and
# OSError (unreadable state -> 503). These helpers map them to the SAME
# HTTPException the routes raised inline, so routes collapse to one-liners.
# ---------------------------------------------------------------------------

def _as_http(status_code: int, exc: BaseException) -> HTTPException:
    return HTTPException(status_code=status_code, detail=str(exc))


def map_value_key_errors(fn):  # type: ignore[no-untyped-def]
    """Map ValueError -> 400 and KeyError -> 404, preserving str(exc) detail."""
    import functools

    @functools.wraps(fn)
    def wrapped(*args, **kwargs):  # type: ignore[no-untyped-def]
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            raise _as_http(400, exc) from exc
        except KeyError as exc:
            raise _as_http(404, exc) from exc

    return wrapped


def map_state_errors(fn):  # type: ignore[no-untyped-def]
    """Map ValueError -> 400 and OSError -> 503, preserving str(exc) detail."""
    import functools

    @functools.wraps(fn)
    def wrapped(*args, **kwargs):  # type: ignore[no-untyped-def]
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            raise _as_http(400, exc) from exc
        except OSError as exc:
            raise _as_http(503, exc) from exc

    return wrapped
