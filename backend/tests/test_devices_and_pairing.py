from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from tests.conftest import TEST_ORIGIN, login_and_get_csrf


def test_full_pairing_sync_status_and_revocation_lifecycle(
    client: TestClient, initialized_owner: dict[str, str]
) -> None:
    csrf = login_and_get_csrf(client, initialized_owner["username"], initialized_owner["password"])

    # 1. Generate single-use pairing code from authenticated web session
    create_resp = client.post(
        "/api/v1/devices/pairing-codes",
        json={"label": "Moto G84 5G", "ttlSeconds": 300},
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert create_resp.status_code == 201
    code_data = create_resp.json()
    raw_code = code_data["code"]
    assert len(raw_code) == 14  # XXXX-XXXX-XXXX

    # 2. Pair Android device using the single-use code (no web cookie needed)
    device_uuid = str(uuid.uuid4())
    pair_resp = client.post(
        "/api/v1/devices/pair",
        json={
            "pairingCode": raw_code,
            "deviceId": device_uuid,
            "name": "Moto G84 5G",
            "platform": "android",
            "protocolVersion": 1,
        },
    )
    assert pair_resp.status_code == 200
    pair_body = pair_resp.json()
    assert pair_body["deviceId"] == device_uuid
    assert pair_body["protocolVersion"] == 1
    assert pair_body["schemaVersion"] == 1
    device_token = pair_body["token"]
    assert len(device_token) >= 32

    # 3. Reusing the same pairing code MUST fail
    reuse_resp = client.post(
        "/api/v1/devices/pair",
        json={
            "pairingCode": raw_code,
            "deviceId": str(uuid.uuid4()),
            "name": "Cloned Phone",
            "platform": "android",
            "protocolVersion": 1,
        },
    )
    assert reuse_resp.status_code == 401
    assert reuse_resp.json()["code"] == "INVALID_OR_EXPIRED_PAIRING_CODE"

    # 4. Sync status fails without Bearer token and succeeds with device token
    unauth_sync = client.get("/api/v1/sync/status")
    assert unauth_sync.status_code == 401

    sync_status = client.get(
        "/api/v1/sync/status",
        headers={"Authorization": f"Bearer {device_token}"},
    )
    assert sync_status.status_code == 200
    status_body = sync_status.json()
    assert status_body["service"] == "financas"
    assert status_body["protocolVersion"] == 1
    assert status_body["datasetId"] == pair_body["datasetId"]
    assert status_body["epoch"] == pair_body["epoch"]
    assert status_body["currentCursor"] == "0"

    # 5. Web lists paired devices (token NEVER exposed)
    devices_resp = client.get("/api/v1/devices")
    assert devices_resp.status_code == 200
    items = devices_resp.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == device_uuid
    assert items[0]["status"] == "active"
    assert "token" not in items[0]
    assert "tokenHash" not in items[0]

    # 6. Revoking device immediately invalidates its Bearer token
    revoke_resp = client.post(
        f"/api/v1/devices/{device_uuid}/revoke",
        headers={"Origin": TEST_ORIGIN, "X-CSRF-Token": csrf},
    )
    assert revoke_resp.status_code == 200
    assert revoke_resp.json()["status"] == "revoked"

    sync_after_revoke = client.get(
        "/api/v1/sync/status",
        headers={"Authorization": f"Bearer {device_token}"},
    )
    assert sync_after_revoke.status_code == 401
    assert sync_after_revoke.json()["code"] == "DEVICE_TOKEN_REVOKED"


def test_pairing_rejects_incompatible_protocol_version(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/devices/pair",
        json={
            "pairingCode": "ABCD-EFGH-2345",
            "deviceId": str(uuid.uuid4()),
            "name": "Future Client",
            "platform": "android",
            "protocolVersion": 99,
        },
    )
    assert resp.status_code == 422
    assert resp.json()["code"] == "UNSUPPORTED_PROTOCOL_VERSION"
