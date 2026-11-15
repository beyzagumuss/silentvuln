from ticketing.models import Role


def test_admin_creates_customer(client, make_user, make_org, login):
    org = make_org()
    headers = login(make_user(role=Role.ADMIN))

    resp = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "Buyer@Northwind.example",
            "display_name": "Sam Buyer",
            "role": "customer",
            "organization_id": org.id,
            "password": "long enough password",
        },
    )

    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "buyer@northwind.example"
    assert "password" not in body and "password_hash" not in body


def test_created_password_is_not_stored_in_plaintext(client, make_user, login, db):
    from ticketing.models import User

    headers = login(make_user(role=Role.ADMIN))
    client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "new@example.com",
            "display_name": "New Agent",
            "role": "agent",
            "password": "long enough password",
        },
    )

    stored = db.query(User).filter_by(email="new@example.com").one().password_hash
    assert "long enough password" not in stored
    assert stored.startswith("pbkdf2_sha256$")


def test_agent_cannot_create_users(client, make_user, login):
    headers = login(make_user(role=Role.AGENT))

    resp = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "x@example.com",
            "display_name": "X",
            "role": "agent",
            "password": "long enough password",
        },
    )

    assert resp.status_code == 403


def test_customer_needs_organization(client, make_user, login):
    headers = login(make_user(role=Role.ADMIN))

    resp = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "c@example.com",
            "display_name": "C",
            "role": "customer",
            "password": "long enough password",
        },
    )

    assert resp.status_code == 422


def test_short_password_rejected(client, make_user, login):
    headers = login(make_user(role=Role.ADMIN))

    resp = client.post(
        "/api/v1/users",
        headers=headers,
        json={"email": "s@example.com", "display_name": "S", "role": "agent", "password": "short"},
    )

    assert resp.status_code == 422


def test_duplicate_email_conflicts(client, make_user, login):
    make_user(email="taken@example.com")
    headers = login(make_user(role=Role.ADMIN))

    resp = client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "email": "taken@example.com",
            "display_name": "T",
            "role": "agent",
            "password": "long enough password",
        },
    )

    assert resp.status_code == 409


def test_customer_cannot_list_users_or_see_others(client, make_user, make_org, login):
    org = make_org()
    me = make_user(role=Role.CUSTOMER, organization=org)
    colleague = make_user(role=Role.CUSTOMER, organization=org)
    headers = login(me)

    assert client.get("/api/v1/users", headers=headers).status_code == 403
    assert client.get(f"/api/v1/users/{colleague.id}", headers=headers).status_code == 404
    assert client.get(f"/api/v1/users/{me.id}", headers=headers).status_code == 200


def test_staff_can_filter_users_by_organization(client, make_user, make_org, login):
    a, b = make_org("Org A"), make_org("Org B")
    make_user(role=Role.CUSTOMER, organization=a)
    make_user(role=Role.CUSTOMER, organization=b)
    headers = login(make_user(role=Role.AGENT))

    resp = client.get(f"/api/v1/users?organization_id={a.id}", headers=headers)

    assert resp.status_code == 200
    assert [u["organization_id"] for u in resp.json()] == [a.id]


def test_admin_deactivation_revokes_sessions(client, make_user, login):
    target = make_user(role=Role.AGENT)
    target_headers = login(target)
    admin_headers = login(make_user(role=Role.ADMIN))

    resp = client.patch(
        f"/api/v1/users/{target.id}", headers=admin_headers, json={"is_active": False}
    )

    assert resp.status_code == 200
    assert resp.json()["is_active"] is False
    assert client.get("/api/v1/auth/me", headers=target_headers).status_code == 401


def test_admin_cannot_deactivate_self(client, make_user, login):
    admin = make_user(role=Role.ADMIN)
    headers = login(admin)

    resp = client.patch(f"/api/v1/users/{admin.id}", headers=headers, json={"is_active": False})

    assert resp.status_code == 400
