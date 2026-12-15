"""Synchronizer token for local form posts.

The cookie is HttpOnly and SameSite=Lax. The form must send the same value.
A cross-site page cannot read the token from this origin.
"""

import secrets
from typing import Any

from starlette.requests import Request

COOKIE = "is_csrf"


def issue_token(request: Request) -> tuple[str, bool]:
    """Return the token and whether the response must set the cookie."""

    current = request.cookies.get(COOKIE, "")
    if len(current) >= 32:
        return current, False
    return secrets.token_urlsafe(32), True


def matches(request: Request, form: Any) -> bool:
    cookie = request.cookies.get(COOKIE, "")
    sent = str(form.get("csrf", ""))
    if len(cookie) < 32 or len(sent) < 32:
        return False
    return secrets.compare_digest(cookie, sent)
