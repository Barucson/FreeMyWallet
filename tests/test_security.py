"""The server only serves its own page: no foreign hosts, no cross-site writes."""

from __future__ import annotations

import json

import pytest

from freemywallet.config import DataPaths
from freemywallet.main import create_app
from freemywallet.security import hostname

from .support import LOCAL_URL, local_client
from .test_service_api import wizard_plan


@pytest.fixture
def client(tmp_path):
    with local_client(create_app(DataPaths(tmp_path / "data"), backup_on_start=False)) as test_client:
        test_client.post("/api/plans", json={"plan": wizard_plan()})
        yield test_client


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1:8000", "127.0.0.1"),
        ("LOCALHOST", "localhost"),
        ("[::1]:8000", "::1"),
        ("evil.example", "evil.example"),
    ],
)
def test_hostname(host, expected):
    assert hostname(host) == expected


# ---------------------------------------------------------------- DNS rebinding


@pytest.mark.parametrize("host", ["attacker.example", "attacker.example:8000", "127.0.0.1.attacker.example", ""])
def test_foreign_hosts_are_refused(client, host):
    # An attacker's domain resolving to 127.0.0.1 must not be able to read the data.
    response = client.get("/api/backup", headers={"Host": host})
    assert response.status_code == 421
    assert response.json()["detail"]["code"] == "host_not_allowed"


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "localhost:9123"])
def test_local_hosts_are_served(client, host):
    assert client.get("/api/plan", headers={"Host": host}).status_code == 200


# ---------------------------------------------------------------- cross-site writes


def test_a_text_plain_post_cannot_replace_the_data(client):
    # A form or no-cors fetch on another site can send text/plain without a
    # preflight. It must never reach the backup import.
    backup = client.get("/api/backup").json()
    response = client.post("/api/backup", content=json.dumps(backup), headers={"Content-Type": "text/plain"})
    assert response.status_code == 415
    assert response.json()["detail"]["code"] == "json_required"


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": "http://localhost:3000"},  # another app on this computer
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
    ],
)
def test_writes_from_other_pages_are_refused(client, headers):
    response = client.delete("/api/demo", headers=headers)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "cross_origin"


def test_writes_from_the_app_page_are_accepted(client):
    headers = {"Origin": LOCAL_URL, "Sec-Fetch-Site": "same-origin"}
    response = client.post("/api/demo", json={"language": "en"}, headers=headers)
    assert response.status_code == 201


def test_reads_do_not_need_an_origin(client):
    # The browser sends no Origin on same-origin GETs.
    assert client.get("/api/plan", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 200


def test_oversized_and_unsized_bodies_are_refused(tmp_path):
    from freemywallet.security import LocalOnlyMiddleware

    app = create_app(DataPaths(tmp_path / "data"), backup_on_start=False)
    app.user_middleware.clear()
    app.add_middleware(LocalOnlyMiddleware, max_body_bytes=100)
    with local_client(app) as small:
        assert small.post("/api/plans/preview", json={"x": "y" * 200}).status_code == 413

        def chunks():
            yield b"{}"

        assert (
            small.post("/api/plans/preview", content=chunks(), headers={"Content-Type": "application/json"}).status_code
            == 411
        )


# ---------------------------------------------------------------- response headers


def test_pages_have_security_headers(client):
    headers = client.get("/").headers
    assert "script-src 'self'" in headers["content-security-policy"]
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-frame-options"] == "DENY"
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"


def test_api_answers_are_not_cached(client):
    assert client.get("/api/analysis").headers["cache-control"] == "no-store"
    assert "cache-control" not in client.get("/static/css/app.css").headers


def test_refusals_also_have_security_headers(client):
    assert client.get("/", headers={"Host": "evil.example"}).headers["x-frame-options"] == "DENY"
