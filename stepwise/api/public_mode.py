"""Read-only public mode: the only routes the API serves when PUBLIC_DEMO is on.

A public demo is reachable by anyone, so it must not let a visitor change data,
spend money on Claude beyond the rate-limited query, or read what other
visitors asked. Every other route answers 403. The list is an allowlist, so a
route added later stays closed until someone adds it here on purpose.
"""

from fastapi import HTTPException, Request

from stepwise.config import settings

PUBLIC_ROUTES = frozenset({
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/libraries"),
    ("GET", "/tutorials"),
    ("GET", "/tutorials/{tutorial_id}"),
    ("GET", "/jobs"),
    ("GET", "/jobs/{job_id}"),
    ("GET", "/watchers"),
    ("GET", "/watchers/scheduler"),
    ("GET", "/admin/stats"),          # counts only
    ("GET", "/eval/runs"),
    ("GET", "/eval/runs/{run_id}"),
    ("POST", "/query"),               # the one route that calls Claude
    ("POST", "/feedback"),
    ("GET", "/demo/status"),
})


def public_mode_guard(request: Request) -> None:
    """FastAPI dependency on every route: 403 for routes outside the allowlist."""
    if not settings.public_demo:
        return
    if (request.method, request.scope["route"].path) not in PUBLIC_ROUTES:
        raise HTTPException(status_code=403, detail="Not available in the public demo")
