import pytest
from fastapi.testclient import TestClient

from ticketing.config import Settings
from ticketing.main import create_app
from ticketing.models import Base, Macro, Organization, Role, Tag, Ticket, User
from ticketing.security import hash_password
from ticketing.sla import ensure_default_policies

TEST_ITERATIONS = 1_000
DEFAULT_PASSWORD = "correct horse battery"


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        password_hash_iterations=TEST_ITERATIONS,
        login_rate_limit=1_000,
        log_format="text",
    )


@pytest.fixture
def app(settings):
    app = create_app(settings)
    Base.metadata.create_all(app.state.engine)
    with app.state.session_factory() as session:
        ensure_default_policies(session)
        session.commit()
    yield app
    app.state.engine.dispose()


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db(app):
    with app.state.session_factory() as session:
        yield session


@pytest.fixture
def make_org(db):
    def _make(name="Northwind Traders", plan="business"):
        org = Organization(name=name, plan=plan)
        db.add(org)
        db.commit()
        return org

    return _make


@pytest.fixture
def make_user(db):
    counter = iter(range(1, 10_000))

    def _make(
        role=Role.AGENT, organization=None, email=None, password=DEFAULT_PASSWORD, is_active=True
    ):
        user = User(
            email=email or f"{role.value}{next(counter)}@example.com",
            display_name=f"{role.value.title()} User",
            role=role,
            organization_id=organization.id if organization else None,
            password_hash=hash_password(password, iterations=TEST_ITERATIONS),
            is_active=is_active,
        )
        db.add(user)
        db.commit()
        return user

    return _make


@pytest.fixture
def login(client):
    def _login(user, password=DEFAULT_PASSWORD):
        resp = client.post("/api/v1/auth/login", json={"email": user.email, "password": password})
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    return _login


@pytest.fixture
def make_ticket(db):
    def _make(requester, subject="Printer on fire", **fields):
        ticket = Ticket(
            organization_id=requester.organization_id,
            requester_id=requester.id,
            subject=subject,
            body=fields.pop("body", "It is literally on fire."),
            **fields,
        )
        db.add(ticket)
        db.commit()
        return ticket

    return _make


@pytest.fixture
def make_tag(db):
    def _make(name):
        tag = Tag(name=name)
        db.add(tag)
        db.commit()
        return tag

    return _make


@pytest.fixture
def desk(make_org, make_user):
    """Two orgs: two customers in the first, one in the other, plus an agent and an admin."""
    org = make_org("Northwind Traders")
    other_org = make_org("Contoso")
    return {
        "org": org,
        "other_org": other_org,
        "customer": make_user(role=Role.CUSTOMER, organization=org),
        "colleague": make_user(role=Role.CUSTOMER, organization=org),
        "outsider": make_user(role=Role.CUSTOMER, organization=other_org),
        "agent": make_user(role=Role.AGENT),
        "admin": make_user(role=Role.ADMIN),
    }


@pytest.fixture
def make_macro(db):
    def _make(title="Ask for logs", **fields):
        fields.setdefault("add_tags", [])
        macro = Macro(title=title, **fields)
        db.add(macro)
        db.commit()
        return macro

    return _make
