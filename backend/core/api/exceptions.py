"""Uniform error format (RFC 9457 inspired).

{"type": "urn:problem:<code>", "code": "<code>", "detail": "...",
 "fields": {"email": ["..."]}, "request_id": "..."}
"""

from __future__ import annotations

from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler

from core.middleware.request_id import get_request_id
from core.tenant_context import TenantContextError


class ApiError(exceptions.APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "The request could not be processed."
    default_code = "bad_request"

    def __init__(
        self, detail: str | None = None, code: str | None = None, status_code: int | None = None
    ) -> None:
        super().__init__(detail, code)
        if status_code is not None:
            self.status_code = status_code


def _first_code(detail: Any, fallback: str) -> str:
    if isinstance(detail, exceptions.ErrorDetail):
        return str(detail.code or fallback)
    if isinstance(detail, list) and detail:
        return _first_code(detail[0], fallback)
    if isinstance(detail, dict) and detail:
        return _first_code(next(iter(detail.values())), fallback)
    return fallback


def _flatten(detail: Any) -> list[str]:
    if isinstance(detail, list):
        return [str(d) for d in detail]
    return [str(detail)]


def api_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, PermissionDenied):
        exc = exceptions.PermissionDenied()
    elif isinstance(exc, TenantContextError):
        # A programming error, but never leak details or other tenants' data.
        exc = exceptions.NotFound()

    response = exception_handler(exc, context)
    if response is None:
        return None

    # Roll back any partial writes of the failed request.
    if transaction.get_connection().in_atomic_block:
        transaction.set_rollback(True)

    detail = getattr(exc, "detail", None)
    fields: dict[str, list[str]] = {}
    if isinstance(exc, exceptions.ValidationError):
        code = "validation_error"
        message = "One or more fields are invalid."
        if isinstance(detail, dict):
            for key, value in detail.items():
                if key == "non_field_errors":
                    message = _flatten(value)[0]
                else:
                    fields[key] = _flatten(value)
        elif isinstance(detail, list) and detail:
            message = str(detail[0])
    else:
        code = _first_code(detail, getattr(exc, "default_code", "error"))
        message = str(detail) if not isinstance(detail, dict | list) else "Request failed."

    response.data = {
        "type": f"urn:problem:{code}",
        "code": code,
        "detail": message,
        "fields": fields,
        "request_id": get_request_id(),
    }
    return response
