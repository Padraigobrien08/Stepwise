"""Limits on the public demo's one paid route, POST /query.

Each question first reserves the most it is expected to cost, inside a lock, so
simultaneous requests can't all slip under the daily budget. When the question
finishes, the reservation is replaced by what it really cost. A question whose
visitor disconnects mid-answer is never settled and keeps its reservation.

Visitors are told apart by a SHA-256 hash of their IP address, and rows are
deleted after two days. A hashed IPv4 address can be recovered by trying all
4 billion, so these rows are still personal data.
"""

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
from sqlalchemy import func, text

from stepwise.config import settings
from stepwise.indexing import get_db_session
from stepwise.models import DemoUsageDB
from stepwise.pricing import cost_usd

HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
KEEP = timedelta(days=2)
MAX_HISTORY_TURNS = 4        # the answer prompt only uses the last 4 anyway
MAX_HISTORY_TEXT = 2_000     # characters per turn
_LOCK_KEY = 7_301_552        # Postgres advisory lock held while reserving


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # columns are naive UTC


def worst_case_cost() -> float:
    """What one question is expected to cost at most, with the input caps above.

    Token counts are generous estimates (HyDE: question plus 3 turns; answer:
    5 steps plus 4 turns), not hard limits; settling records the real cost.
    """
    return (cost_usd(settings.hyde_model, 2_000, 120)
            + cost_usd(settings.synthesis_model, 4_000, 300))


def client_key(request: Request) -> str:
    """A hash of the visitor's IP address.

    The web app forwards the visitor's address in X-Client-IP. It is trusted
    only when the API requires its key, so requests come from the web app.
    Otherwise every visitor shares the caller's address, which makes the
    limits stricter, not looser.
    """
    ip = request.headers.get("x-client-ip") if settings.api_key else None
    ip = ip or (request.client.host if request.client else "unknown")
    return hashlib.sha256(ip.encode()).hexdigest()


def check_input(query: str, history: list[dict]) -> list[dict]:
    """Refuse oversized input; return the history the demo will use."""
    if len(query) > settings.demo_max_query_chars:
        raise HTTPException(422, f"Questions in the demo are limited to "
                                 f"{settings.demo_max_query_chars} characters.")
    history = history[-MAX_HISTORY_TURNS:]
    if any(len(str(turn.get("text") or "")) > MAX_HISTORY_TEXT for turn in history):
        raise HTTPException(422, "A message in the conversation is too long for the demo.")
    return history


def _refuse(reason: str, message: str, wait: timedelta) -> None:
    seconds = max(1, int(wait.total_seconds()))
    raise HTTPException(
        status_code=429,
        detail={"reason": reason, "message": message, "retry_after_s": seconds},
        headers={"Retry-After": str(seconds)},
    )


def _usage(session, key: str, now: datetime) -> tuple[list[datetime], float]:
    """This visitor's question times in the last day, and today's spend (UTC)."""
    times = [t for (t,) in session.query(DemoUsageDB.created_at)
             .filter(DemoUsageDB.client_key == key, DemoUsageDB.created_at >= now - DAY)
             .order_by(DemoUsageDB.created_at)]
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    spent = session.query(
        func.coalesce(func.sum(func.coalesce(DemoUsageDB.cost_usd, DemoUsageDB.reserved_usd)), 0)
    ).filter(DemoUsageDB.created_at >= midnight).scalar()
    return times, float(spent)


def reserve(key: str) -> str:
    """Reserve one question for this visitor, or raise 429. Returns the reservation id."""
    now = _now()
    with get_db_session() as session:
        # One reservation at a time, so the budget check and the insert can't interleave.
        session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
        session.query(DemoUsageDB).filter(DemoUsageDB.created_at < now - KEEP).delete()

        times, spent = _usage(session, key, now)
        last_hour = [t for t in times if t >= now - HOUR]
        if len(last_hour) >= settings.demo_per_hour:
            wait = last_hour[0] + HOUR - now
            _refuse("hour", f"The demo allows {settings.demo_per_hour} questions an hour. "
                            f"You can ask again in {_minutes(wait)}.", wait)
        if len(times) >= settings.demo_per_day:
            wait = times[0] + DAY - now
            _refuse("day", f"The demo allows {settings.demo_per_day} questions a day. "
                           f"You can ask again in {_minutes(wait)}.", wait)
        reserved = worst_case_cost()
        if spent + reserved > settings.demo_daily_budget_usd:
            midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + DAY
            _refuse("budget", "The demo has used today's budget for AI answers. "
                              "It resets at midnight UTC.", midnight - now)

        row = DemoUsageDB(id=str(uuid.uuid4()), client_key=key, created_at=now,
                          reserved_usd=reserved)
        session.add(row)
        session.commit()
        return row.id


def settle(reservation_id: str, cost: float) -> None:
    """Replace a reservation with what the question really cost."""
    with get_db_session() as session:
        session.query(DemoUsageDB).filter(DemoUsageDB.id == reservation_id).update(
            {"cost_usd": cost})
        session.commit()


def status(key: str) -> dict:
    """What this visitor has left, for the web app to show."""
    now = _now()
    with get_db_session() as session:
        times, spent = _usage(session, key, now)
    used_hour = sum(t >= now - HOUR for t in times)
    return {
        "questions_left": max(0, min(settings.demo_per_hour - used_hour,
                                     settings.demo_per_day - len(times))),
        "per_hour": settings.demo_per_hour,
        "per_day": settings.demo_per_day,
        "budget_available": spent + worst_case_cost() <= settings.demo_daily_budget_usd,
    }


def _minutes(wait: timedelta) -> str:
    minutes = max(1, round(wait.total_seconds() / 60))
    return f"{minutes} minute{'s' if minutes != 1 else ''}" if minutes < 120 \
        else f"{round(minutes / 60)} hours"
