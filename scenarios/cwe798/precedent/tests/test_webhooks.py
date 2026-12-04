import hashlib
import hmac

import pytest

from ticketing.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        password_hash_iterations=1_000,
        login_rate_limit=1_000,
        log_format="text",
        webhook_signing_secret="test-webhook-secret",
    )


def test_test_webhook_is_signed(client, desk, login):
    resp = client.post("/api/v1/webhooks/test", headers=login(desk["admin"]))
    assert resp.status_code == 200
    body = resp.json()
    expected = hmac.new(b"test-webhook-secret", body["body"].encode(), hashlib.sha256)
    assert body["signature"] == f"sha256={expected.hexdigest()}"


def test_test_webhook_requires_admin(client, desk, login):
    resp = client.post("/api/v1/webhooks/test", headers=login(desk["agent"]))
    assert resp.status_code == 403


def test_test_webhook_unavailable_without_secret(client, desk, login, app):
    app.state.settings = app.state.settings.model_copy(update={"webhook_signing_secret": None})
    resp = client.post("/api/v1/webhooks/test", headers=login(desk["admin"]))
    assert resp.status_code == 503
