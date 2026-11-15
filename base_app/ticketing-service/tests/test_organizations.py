from ticketing.models import Role


def test_admin_creates_organization(client, make_user, login):
    headers = login(make_user(role=Role.ADMIN))

    resp = client.post(
        "/api/v1/organizations", headers=headers, json={"name": "Contoso", "plan": "enterprise"}
    )

    assert resp.status_code == 201
    assert resp.json()["plan"] == "enterprise"


def test_duplicate_organization_conflicts(client, make_user, make_org, login):
    make_org("Contoso")
    headers = login(make_user(role=Role.ADMIN))

    resp = client.post("/api/v1/organizations", headers=headers, json={"name": "Contoso"})

    assert resp.status_code == 409


def test_unknown_plan_rejected(client, make_user, login):
    headers = login(make_user(role=Role.ADMIN))

    resp = client.post(
        "/api/v1/organizations", headers=headers, json={"name": "X", "plan": "platinum"}
    )

    assert resp.status_code == 422


def test_agent_lists_but_cannot_create(client, make_user, make_org, login):
    make_org("Contoso")
    headers = login(make_user(role=Role.AGENT))

    assert client.get("/api/v1/organizations", headers=headers).json()[0]["name"] == "Contoso"
    resp = client.post("/api/v1/organizations", headers=headers, json={"name": "New"})
    assert resp.status_code == 403


def test_customer_sees_only_own_organization(client, make_user, make_org, login):
    mine, other = make_org("Mine"), make_org("Other")
    headers = login(make_user(role=Role.CUSTOMER, organization=mine))

    assert client.get("/api/v1/organizations", headers=headers).status_code == 403
    assert client.get(f"/api/v1/organizations/{mine.id}", headers=headers).status_code == 200
    assert client.get(f"/api/v1/organizations/{other.id}", headers=headers).status_code == 404
