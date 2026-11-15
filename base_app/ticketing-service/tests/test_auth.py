from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from tests.conftest import DEFAULT_PASSWORD
from ticketing.models import ApiSession, Role, User


def test_login_and_me(client, make_user, login):
    user = make_user(role=Role.AGENT, email="daniel@example.com")
    headers = login(user)

    resp = client.get("/api/v1/auth/me", headers=headers)

    assert resp.status_code == 200
    assert resp.json()["email"] == "daniel@example.com"
    assert resp.json()["role"] == "agent"


def test_login_normalizes_email(client, make_user):
    make_user(email="priya@example.com")

    resp = client.post(
        "/api/v1/auth/login", json={"email": "  Priya@Example.COM ", "password": DEFAULT_PASSWORD}
    )

    assert resp.status_code == 200


def test_token_is_stored_hashed(client, make_user, db):
    make_user(email="elif@example.com")
    token = client.post(
        "/api/v1/auth/login", json={"email": "elif@example.com", "password": DEFAULT_PASSWORD}
    ).json()["access_token"]

    stored = db.scalars(select(ApiSession.token_hash)).all()

    assert token not in stored
    assert len(stored) == 1


def test_wrong_password_and_unknown_user_look_the_same(client, make_user):
    make_user(email="known@example.com")

    wrong = client.post(
        "/api/v1/auth/login", json={"email": "known@example.com", "password": "nope-nope-nope"}
    )
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "ghost@example.com", "password": "nope-nope-nope"}
    )

    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]


def test_inactive_user_cannot_login(client, make_user):
    make_user(email="gone@example.com", is_active=False)

    resp = client.post(
        "/api/v1/auth/login", json={"email": "gone@example.com", "password": DEFAULT_PASSWORD}
    )

    assert resp.status_code == 401


def test_missing_or_bad_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    resp = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer not-a-token"})
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


def test_logout_revokes_token(client, make_user, login):
    headers = login(make_user())

    assert client.post("/api/v1/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_expired_session_is_rejected(client, make_user, login, db):
    headers = login(make_user())
    session = db.scalars(select(ApiSession)).one()
    session.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_deactivated_user_loses_access(client, make_user, login, db):
    user = make_user()
    headers = login(user)
    db.get(User, user.id).is_active = False
    db.commit()

    assert client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_change_password_revokes_other_sessions(client, make_user, login):
    user = make_user()
    current = login(user)
    other = login(user)

    resp = client.post(
        "/api/v1/auth/password",
        headers=current,
        json={"current_password": DEFAULT_PASSWORD, "new_password": "a much longer passphrase"},
    )

    assert resp.status_code == 204
    assert client.get("/api/v1/auth/me", headers=current).status_code == 200
    assert client.get("/api/v1/auth/me", headers=other).status_code == 401
    login(user, password="a much longer passphrase")


def test_change_password_requires_current_password(client, make_user, login):
    headers = login(make_user())

    resp = client.post(
        "/api/v1/auth/password",
        headers=headers,
        json={"current_password": "wrong-password", "new_password": "a much longer passphrase"},
    )

    assert resp.status_code == 400


def test_login_upgrades_old_hashes(client, make_user, db, app):
    user = make_user()
    app.state.settings.password_hash_iterations = 2_000

    client.post("/api/v1/auth/login", json={"email": user.email, "password": DEFAULT_PASSWORD})

    db.expire_all()
    assert db.get(User, user.id).password_hash.startswith("pbkdf2_sha256$2000$")
