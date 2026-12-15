"""Monthly Poe point cap, checked before a live run.

The Usage API is ``GET https://api.poe.com/usage/points_history`` with
``Authorization: Bearer <POE_API_KEY>``. Each row has ``cost_points`` and
``creation_time`` in unix microseconds. Rows are newest first. History covers
about 30 days, which is enough for the current calendar month.

The next call's points are not known before it runs, so the cap is the points
already spent this UTC month. A run starts only when that sum is below
``POE_MONTHLY_POINT_LIMIT``. A missing key, a missing limit, or a failed
request stops the run. The fake provider never calls this module.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import httpx

USAGE_URL = "https://api.poe.com/usage/points_history"


class PoeCapError(RuntimeError):
    """The Poe run must not start."""


def enforce_monthly_point_cap(
    *,
    now: datetime | None = None,
    transport: httpx.BaseTransport | None = None,
    file_limit: int | None = None,
) -> int:
    """Return points already spent this month, or raise ``PoeCapError``."""

    key = os.getenv("POE_API_KEY", "").strip()
    if not key:
        raise PoeCapError("POE_API_KEY is not set. The Poe run was not started.")
    raw_limit = os.getenv("POE_MONTHLY_POINT_LIMIT", "").strip()
    if raw_limit:
        try:
            limit = int(raw_limit)
        except ValueError as exc:
            raise PoeCapError("POE_MONTHLY_POINT_LIMIT must be a whole number of points.") from exc
    elif file_limit is not None:
        limit = file_limit
    else:
        raise PoeCapError(
            "Set POE_MONTHLY_POINT_LIMIT to a whole number of Poe points. The run was not started."
        )
    if limit < 0:
        raise PoeCapError("POE_MONTHLY_POINT_LIMIT must be zero or greater.")
    moment = now or datetime.now(UTC)
    used = points_spent_this_month(key, now=moment, transport=transport)
    if used >= limit:
        raise PoeCapError(
            f"Poe points used this month: {used}. Monthly limit: {limit}. The run was not started."
        )
    return used


def points_spent_this_month(
    api_key: str,
    *,
    now: datetime,
    transport: httpx.BaseTransport | None = None,
) -> int:
    """Sum ``cost_points`` for the UTC month that contains ``now``."""

    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    month_start = datetime(now.year, now.month, 1, tzinfo=UTC)
    start_us = int(month_start.timestamp() * 1_000_000)
    total = 0
    cursor: str | None = None
    with httpx.Client(transport=transport, timeout=30.0) as client:
        while True:
            params: dict[str, str | int] = {"limit": 100}
            if cursor is not None:
                params["starting_after"] = cursor
            response = client.get(
                USAGE_URL,
                params=params,
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if response.status_code == 401:
                raise PoeCapError(
                    "Poe rejected POE_API_KEY while checking the monthly point cap. "
                    "The run was not started."
                )
            if response.status_code != 200:
                raise PoeCapError(
                    f"Poe usage history returned HTTP {response.status_code}. "
                    "The run was not started."
                )
            payload = response.json()
            if not isinstance(payload, dict):
                raise PoeCapError("Poe usage history was not an object. The run was not started.")
            rows = payload.get("data") or []
            if not isinstance(rows, list):
                raise PoeCapError("Poe usage history was not a list. The run was not started.")
            older_than_month = False
            for row in rows:
                if not isinstance(row, Mapping):
                    raise PoeCapError("A Poe usage row was not an object. The run was not started.")
                created = _microseconds(row.get("creation_time"))
                if created < start_us:
                    older_than_month = True
                    continue
                total += _points(row.get("cost_points"))
            if older_than_month or not payload.get("has_more") or not rows:
                break
            last = rows[-1]
            if not isinstance(last, Mapping) or not last.get("query_id"):
                raise PoeCapError("Poe usage history had no query_id. The run was not started.")
            cursor = str(last["query_id"])
    return total


def _microseconds(value: Any) -> int:
    """Accept the documented microseconds, or seconds if the value is small."""

    try:
        raw = int(value)
    except (TypeError, ValueError) as exc:
        raise PoeCapError(
            "Poe usage history had no creation_time. The run was not started."
        ) from exc
    if raw < 10**12:
        return raw * 1_000_000
    return raw


def _points(value: Any) -> int:
    try:
        points = int(value)
    except (TypeError, ValueError) as exc:
        raise PoeCapError("Poe usage history had no cost_points. The run was not started.") from exc
    if points < 0:
        raise PoeCapError("Poe usage history reported a negative cost_points.")
    return points
