from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.application.auth_service import create_owner_account
from app.core.config import Settings
from app.infrastructure.db.session import build_engine, build_session_factory
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
TEST_ORIGIN = "https://financas.home.arpa"


def build_alembic_config(db_url: str) -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture()
def db_url(tmp_path: Path) -> str:
    db_file = tmp_path / "test_financas.sqlite3"
    url = f"sqlite:///{db_file}"
    command.upgrade(build_alembic_config(url), "head")
    return url


@pytest.fixture()
def test_settings(db_url: str) -> Settings:
    return Settings(
        APP_ENV="test",
        DATABASE_URL=db_url,
        APP_ORIGIN=TEST_ORIGIN,
        FINANCIAL_TIMEZONE="America/Sao_Paulo",
        COOKIE_SECURE=False,
        LOGIN_RATE_LIMIT_MAX=5,
        LOGIN_RATE_LIMIT_WINDOW_SECONDS=60,
        PAIR_RATE_LIMIT_MAX=5,
        PAIR_RATE_LIMIT_WINDOW_SECONDS=60,
    )


@pytest.fixture()
def client(test_settings: Settings) -> Generator[TestClient, None, None]:
    engine = build_engine(test_settings.database_url)
    app = create_app(settings=test_settings, engine=engine)
    with TestClient(app, base_url=TEST_ORIGIN) as test_client:
        yield test_client
    engine.dispose()


@pytest.fixture()
def initialized_owner(test_settings: Settings) -> dict[str, str]:
    engine = build_engine(test_settings.database_url)
    session_factory = build_session_factory(engine)
    with session_factory() as db:
        owner = create_owner_account(
            db,
            username="jhonatan",
            display_name="Jhonatan Constantino",
            password="SenhaSuperSegura2026!",
            financial_timezone="America/Sao_Paulo",
        )
        result = {"id": owner.id, "username": owner.username, "password": "SenhaSuperSegura2026!"}
    engine.dispose()
    return result


def login_and_get_csrf(client: TestClient, username: str, password: str) -> str:
    resp = client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
        headers={"Origin": TEST_ORIGIN},
    )
    assert resp.status_code == 200, resp.text
    csrf_token = resp.json()["csrfToken"]
    assert isinstance(csrf_token, str) and len(csrf_token) >= 20
    return csrf_token
