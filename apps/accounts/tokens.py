from __future__ import annotations

from django.conf import settings
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from .models import User
from .serializers import UserPublicSerializer


def _set_refresh_cookie(response: Response, refresh_token: str, max_age: int | None) -> None:
    response.set_cookie(
        settings.REFRESH_COOKIE_NAME,
        refresh_token,
        max_age=max_age,
        httponly=True,
        secure=settings.REFRESH_COOKIE_SECURE,
        samesite=settings.REFRESH_COOKIE_SAMESITE,
        path=settings.REFRESH_COOKIE_PATH,
    )


def issue_tokens(user: User, remember: bool) -> Response:
    access = AccessToken.for_user(user)
    refresh = RefreshToken.for_user(user)

    # Persist the "remember me" choice inside the token so RefreshView can
    # re-issue the cookie with the same lifetime instead of always guessing.
    refresh["remember"] = bool(remember)

    response = Response(
        {
            "access_token": str(access),
            "user": UserPublicSerializer(user).data,
        }
    )

    max_age = None
    if remember:
        max_age = int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds())
    _set_refresh_cookie(response, str(refresh), max_age)
    return response


def clear_refresh_cookie(response: Response) -> Response:
    response.delete_cookie(
        settings.REFRESH_COOKIE_NAME,
        path=settings.REFRESH_COOKIE_PATH,
    )
    return response


def blacklist_refresh(refresh) -> None:
    """Blacklist a refresh token if the optional token_blacklist app is installed.

    Safe no-op otherwise — a logout must never 500 just because the optional
    revocation app is absent.
    """
    method = getattr(refresh, "blacklist", None)
    if method is None:
        return
    try:
        method()
    except TokenError:
        pass


def is_refresh_blacklisted(refresh) -> bool:
    """Return True if the token has already been revoked.

    Safe no-op (returns False) when the optional token_blacklist app is absent.
    """
    check = getattr(refresh, "check_blacklist", None)
    if check is None:
        return False
    try:
        check()
        return False
    except TokenError:
        return True