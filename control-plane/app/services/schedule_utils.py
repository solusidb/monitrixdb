from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from croniter import croniter


UTC = timezone.utc


class CronExpressionError(ValueError):
    """Raised when a cron expression cannot be parsed."""


def _ensure_utc(dt: Optional[datetime] = None) -> datetime:
    value = dt or datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def validate_cron_expression(expr: str) -> None:
    """Validate the cron expression and raise CronExpressionError if invalid."""
    try:
        croniter(expr, _ensure_utc())
    except Exception as exc:  # pragma: no cover - croniter raises many types
        raise CronExpressionError(str(exc)) from exc


def compute_next_run(expr: str, *, from_time: Optional[datetime] = None) -> datetime:
    """Return the next execution datetime for the cron expression."""
    base = _ensure_utc(from_time)
    try:
        iterator = croniter(expr, base)
        return iterator.get_next(datetime).astimezone(UTC)
    except Exception as exc:  # pragma: no cover
        raise CronExpressionError(str(exc)) from exc


def compute_previous_run(expr: str, *, from_time: Optional[datetime] = None) -> datetime:
    """Return the previous execution datetime for the cron expression."""
    base = _ensure_utc(from_time)
    try:
        iterator = croniter(expr, base)
        return iterator.get_prev(datetime).astimezone(UTC)
    except Exception as exc:  # pragma: no cover
        raise CronExpressionError(str(exc)) from exc


def compute_next_runs(
    expr: str,
    count: int,
    *,
    from_time: Optional[datetime] = None,
) -> List[datetime]:
    """Return the next N execution datetimes."""
    if count <= 0:
        return []

    base = _ensure_utc(from_time)
    try:
        iterator = croniter(expr, base)
        return [iterator.get_next(datetime).astimezone(UTC) for _ in range(count)]
    except Exception as exc:  # pragma: no cover
        raise CronExpressionError(str(exc)) from exc


def compute_initial_schedule(expr: str, *, starts_at: Optional[datetime] = None) -> datetime:
    """
    Determine the first run for a schedule. If starts_at provided and in the future,
    the run aligns with that boundary; otherwise compute from now.
    """
    if starts_at:
        start = _ensure_utc(starts_at)
        # Move slightly before the desired start so croniter returns that slot
        adjusted = start - timedelta(seconds=1)
        return compute_next_run(expr, from_time=adjusted)
    return compute_next_run(expr)
















