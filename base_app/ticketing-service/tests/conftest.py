import pytest
from fastapi.testclient import TestClient

from ticketing.config import Settings
from ticketing.main import create_app
from ticketing.models import Base, Organization, Role, User
from ticketing.security import hash_password

TEST_ITERATIONS = 1_000
DEFAULT_PASSWORD = "correct horse battery"


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        password_hash_iterations=TEST_ITERATIONS,
    )


@pytest.fixture
def app(settings):
    app = create_app(settings)
    Base.metadata.create_all(app.state.engine)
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

    def _make(role=Role.AGENT, organization=None, email=None, password=DEFAULT_PASSWORD,
              is_active=True):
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
        resp = client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": password}
        )
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    return _login
