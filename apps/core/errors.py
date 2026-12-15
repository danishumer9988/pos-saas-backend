from __future__ import annotations

from typing import Any

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class ApiError(Exception):
    """Domain error with a status, message and optional field errors."""

    def __init__(self, status: int, detail: str, field_errors: dict | None = None):
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.field_errors = field_errors or {}


def exception_handler(exc: Exception, context: Any) -> Response | None:
    if isinstance(exc, ApiError):
        return Response(
            {"detail": exc.detail, "field_errors": exc.field_errors},
            status=exc.status,
        )

    response = drf_exception_handler(exc, context)
    if response is None:
        return None

    data = response.data

    if isinstance(data, dict) and "detail" in data:
        detail = data["detail"]
        if isinstance(detail, list):
            detail = str(detail[0]) if detail else "Request failed."
        else:
            detail = str(detail)
        return Response(
            {"detail": detail, "field_errors": {}},
            status=response.status_code,
        )

    if isinstance(data, dict):
        return Response(
            {
                "detail": "Please correct the highlighted fields.",
                "field_errors": {k: v for k, v in data.items() if k != "detail"},
            },
            status=response.status_code,
        )

    if isinstance(data, list):
        message = data[0] if data else "Request failed."
        return Response(
            {"detail": str(message), "field_errors": {}},
            status=response.status_code,
        )

    return response