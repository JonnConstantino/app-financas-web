from __future__ import annotations

from pathlib import Path

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.infrastructure.db.session import build_engine
from tests.conftest import build_alembic_config


def test_health_returns_minimal_contract_without_auth(client: TestClient) -> None:
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json() == {"service": "financas", "protocolVersion": 1}
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Cache-Control") == "no-store"
    assert resp.headers.get("X-Request-Id", "").startswith("req_")


def test_alembic_upgrade_downgrade_upgrade_cycle(tmp_path: Path) -> None:
    db_file = tmp_path / "cycle.sqlite3"
    url = f"sqlite:///{db_file}"
    cfg = build_alembic_config(url)

    command.upgrade(cfg, "head")
    engine = build_engine(url)
    tables_after_up = set(inspect(engine).get_table_names())
    expected_tables = {
        "owner_accounts",
        "web_sessions",
        "devices",
        "pairing_codes",
        "dataset_state",
        "entity_revisions",
        "sync_operations",
        "sync_commits",
        "sync_commit_changes",
        "reported_conflicts",
        "accounts",
        "categories",
        "credit_cards",
        "transactions",
        "transfers",
        "credit_purchases",
        "invoices",
        "credit_installments",
        "invoice_payments",
        "invoice_allocations",
        "credit_adjustments",
        "loans",
        "loan_installments",
        "loan_payments",
        "loan_adjustments",
        "recurring_rules",
        "recurring_occurrences",
        "budgets",
        "goals",
        "goal_reservation_events",
        "reminder_preferences",
    }
    assert expected_tables.issubset(tables_after_up)

    command.downgrade(cfg, "base")
    tables_after_down = set(inspect(engine).get_table_names())
    assert not (expected_tables & tables_after_down)

    command.upgrade(cfg, "head")
    tables_reup = set(inspect(engine).get_table_names())
    assert expected_tables.issubset(tables_reup)
    engine.dispose()
