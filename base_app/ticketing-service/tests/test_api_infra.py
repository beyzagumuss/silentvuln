import json
import logging

from sqlalchemy import select

from tests.conftest import DEFAULT_PASSWORD
from ticketing.models import AuditEvent
from ticketing.observability import JsonFormatter, request_id_var
from ticketing.ratelimit import RateLimiter


class FakeClock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now


def test_every_response_has_a_request_id(client):
    first = client.get("/health").headers["X-Request-ID"]
    second = client.get("/health").headers["X-Request-ID"]

    assert len(first) == 32 and first != second


def test_valid_incoming_request_id_is_kept(client):
    resp = client.get("/health", headers={"X-Request-ID": "lb-7f3a.12_9"})

    assert resp.headers["X-Request-ID"] == "lb-7f3a.12_9"


def test_malformed_request_id_is_replaced(client):
    for bad in ("has spaces", "x" * 65, 'inj"ect', "a;b"):
        resp = client.get("/health", headers={"X-Request-ID": bad})
        assert resp.headers["X-Request-ID"] != bad


def test_errors_carry_request_id(client, desk, login):
    not_found = client.get(
        "/api/v1/tickets/999", headers={**login(desk["agent"]), "X-Request-ID": "req-404"}
    )
    invalid = client.get("/api/v1/tickets?limit=0", headers=login(desk["agent"]))

    assert not_found.json() == {"detail": "Ticket not found", "request_id": "req-404"}
    assert invalid.status_code == 422
    assert invalid.json()["request_id"] == invalid.headers["X-Request-ID"]
    assert isinstance(invalid.json()["detail"], list)


def test_validation_errors_do_not_echo_input(client, desk, login):
    resp = client.post(
        "/api/v1/auth/password",
        headers=login(desk["agent"]),
        json={"current_password": DEFAULT_PASSWORD, "new_password": "shortpw1"},
    )

    assert resp.status_code == 422
    assert "shortpw1" not in resp.text
    assert DEFAULT_PASSWORD not in resp.text


def test_unhandled_errors_return_generic_500(app, desk, login):
    from fastapi.testclient import TestClient

    @app.get("/api/v1/boom")
    def boom():
        raise RuntimeError("database password is swordfish")

    with TestClient(app, raise_server_exceptions=False) as c:
        resp = c.get("/api/v1/boom", headers={"X-Request-ID": "req-500"})

    assert resp.status_code == 500
    assert resp.json() == {"detail": "Internal server error", "request_id": "req-500"}
    assert resp.headers["X-Request-ID"] == "req-500"
    assert "swordfish" not in resp.text


def test_audit_events_record_request_id(client, desk, login, db):
    client.post(
        "/api/v1/tags",
        headers={**login(desk["admin"]), "X-Request-ID": "req-audit-1"},
        json={"name": "billing"},
    )

    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "tag.created")).one()
    assert event.request_id == "req-audit-1"


def test_api_responses_are_not_cached(client, desk, login):
    resp = client.get("/api/v1/auth/me", headers=login(desk["agent"]))

    assert resp.headers["Cache-Control"] == "no-store"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_access_log_has_request_fields(client, desk, login, caplog):
    headers = {**login(desk["agent"]), "X-Request-ID": "req-log"}
    with caplog.at_level(logging.INFO, logger="ticketing.access"):
        client.get("/api/v1/auth/me?token=should-not-be-logged", headers=headers)

    (record,) = [r for r in caplog.records if getattr(r, "path", None) == "/api/v1/auth/me"]
    assert record.status == 200
    assert record.user_id == desk["agent"].id
    assert record.method == "GET"
    assert "should-not-be-logged" not in json.dumps(record.__dict__, default=str)


def test_json_formatter_includes_request_id_and_extras():
    token = request_id_var.set("req-fmt")
    try:
        record = logging.LogRecord(
            "ticketing.test", logging.INFO, __file__, 1, "hello %s", ("x",), None
        )
        record.status = 201
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)

    assert line["message"] == "hello x"
    assert line["request_id"] == "req-fmt"
    assert line["status"] == 201
    assert line["level"] == "INFO"


def test_rate_limiter_window():
    clock = FakeClock()
    limiter = RateLimiter(limit=2, window_seconds=60, clock=clock)

    assert limiter.hit("k") is None
    assert limiter.hit("k") is None
    assert limiter.hit("k") == 60
    assert limiter.hit("other") is None
    clock.now += 30
    assert limiter.hit("k") == 30
    clock.now += 31
    assert limiter.hit("k") is None


def test_login_is_rate_limited_per_email(app, client, make_user):
    user = make_user(email="limited@example.com")
    app.state.login_limiter = RateLimiter(limit=3, window_seconds=300)
    bad = {"email": user.email, "password": "wrong password!"}

    codes = [client.post("/api/v1/auth/login", json=bad).status_code for _ in range(3)]
    blocked = client.post(
        "/api/v1/auth/login", json={"email": user.email, "password": DEFAULT_PASSWORD}
    )
    other = client.post(
        "/api/v1/auth/login", json={"email": "someone@example.com", "password": "x" * 12}
    )

    assert codes == [401, 401, 401]
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    assert other.status_code == 401


def test_rate_limit_key_ignores_email_case(app, client, make_user):
    make_user(email="case@example.com")
    app.state.login_limiter = RateLimiter(limit=1, window_seconds=300)

    client.post("/api/v1/auth/login", json={"email": "case@example.com", "password": "x" * 12})
    resp = client.post(
        "/api/v1/auth/login", json={"email": "CASE@Example.com", "password": "x" * 12}
    )

    assert resp.status_code == 429


def test_password_change_is_rate_limited(app, client, desk, login):
    app.state.password_limiter = RateLimiter(limit=3, window_seconds=300)
    headers = login(desk["agent"])

    def attempt(current):
        return client.post(
            "/api/v1/auth/password",
            headers=headers,
            json={"current_password": current, "new_password": "a brand new passphrase"},
        ).status_code

    assert [attempt(f"guess number {i}") for i in range(3)] == [400, 400, 400]
    assert attempt(DEFAULT_PASSWORD) == 429
