"""Public demo mode: only the allowlisted routes answer."""

import re
from unittest.mock import patch

import pytest
from fastapi.routing import APIRoute

from stepwise.api.app import app
from stepwise.api.public_mode import PUBLIC_ROUTES

ROUTES = sorted(
    (method, route.path)
    for route in app.routes if isinstance(route, APIRoute)
    for method in route.methods
)
BLOCKED = [r for r in ROUTES if r not in PUBLIC_ROUTES]


@pytest.fixture
def public():
    # The guard's own settings object: test_config reloads stepwise.config.
    with patch("stepwise.api.public_mode.settings.public_demo", True):
        yield


def test_every_allowlisted_route_exists():
    assert PUBLIC_ROUTES <= set(ROUTES)


def test_everything_that_writes_or_shows_visitor_questions_is_blocked():
    for route in [("POST", "/ingest"), ("DELETE", "/tutorials/{tutorial_id}"),
                  ("POST", "/admin/reindex"), ("GET", "/admin/query-logs"),
                  ("GET", "/gaps"), ("POST", "/query/sync")]:
        assert route in BLOCKED


@pytest.mark.parametrize("method,path", BLOCKED)
def test_blocked_routes_answer_403_before_doing_anything(app_client, public, method, path):
    # Path parameters get dummy values and bodies are omitted: the guard must
    # answer before the route validates its input or touches anything.
    url = re.sub(r"\{[^}]+\}", "x", path)
    resp = app_client.request(method, url)
    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"] == "Not available in the public demo"


def test_allowlisted_routes_still_answer(app_client, public):
    assert app_client.get("/tutorials").status_code == 200
    assert app_client.get("/eval/runs").status_code == 200
    assert app_client.get("/health").status_code == 200


def test_nothing_is_blocked_when_public_mode_is_off(app_client):
    assert app_client.get("/admin/query-logs").status_code == 200
