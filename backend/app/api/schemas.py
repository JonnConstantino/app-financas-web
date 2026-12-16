from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import SERVER_CAPABILITIES


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HealthResponse(ApiModel):
    service: Literal["financas"] = "financas"
    protocolVersion: Literal[1] = 1


class OwnerProfileResponse(ApiModel):
    id: str
    username: str
    displayName: str
    financialTimezone: str
    createdAt: datetime
    updatedAt: datetime


class DatasetSummaryResponse(ApiModel):
    datasetId: str
    epoch: str
    protocolVersion: int
    schemaVersion: int
    initialized: bool
    currentCursor: str
    capabilities: list[str] = Field(default_factory=lambda: list(SERVER_CAPABILITIES))


class SessionStatusResponse(ApiModel):
    authenticated: bool
    ownerInitialized: bool
    csrfToken: str | None = None
    owner: OwnerProfileResponse | None = None
    dataset: DatasetSummaryResponse | None = None


class LoginRequest(ApiModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class PasswordChangeRequest(ApiModel):
    currentPassword: str = Field(min_length=1, max_length=256)
    newPassword: str = Field(min_length=12, max_length=256)


class ProfileUpdateRequest(ApiModel):
    displayName: str | None = Field(default=None, min_length=1, max_length=100)
    financialTimezone: str | None = Field(default=None, min_length=1, max_length=64)


class CreatePairingCodeRequest(ApiModel):
    label: str | None = Field(default=None, max_length=80)
    ttlSeconds: int | None = Field(default=None, ge=60, le=900)


class PairingCodeCreatedResponse(ApiModel):
    id: str
    code: str
    label: str | None
    expiresAt: datetime
    createdAt: datetime


class PairingCodeSummaryResponse(ApiModel):
    id: str
    label: str | None
    status: Literal["active", "consumed", "revoked", "expired"]
    expiresAt: datetime
    createdAt: datetime
    consumedAt: datetime | None


class PairingCodeListResponse(ApiModel):
    items: list[PairingCodeSummaryResponse]


class PairDeviceRequest(ApiModel):
    pairingCode: str = Field(min_length=8, max_length=64)
    deviceId: str = Field(min_length=32, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    platform: str = Field(default="android", max_length=32)
    protocolVersion: int
    clientCapabilities: list[str] | None = None


class PairDeviceResponse(ApiModel):
    deviceId: str
    token: str
    datasetId: str
    epoch: str
    protocolVersion: int
    schemaVersion: int
    capabilities: list[str] = Field(default_factory=lambda: list(SERVER_CAPABILITIES))


class DeviceSummaryResponse(ApiModel):
    id: str
    name: str
    platform: str
    protocolVersion: int
    status: Literal["active", "revoked"]
    pairedAt: datetime
    lastSeenAt: datetime | None
    lastSyncAt: datetime | None
    lastCursor: str | None
    revokedAt: datetime | None


class DeviceListResponse(ApiModel):
    items: list[DeviceSummaryResponse]


class SyncStatusResponse(ApiModel):
    service: Literal["financas"] = "financas"
    protocolVersion: int
    schemaVersion: int
    datasetId: str
    epoch: str
    initialized: bool
    currentCursor: str
    serverTimeUtc: datetime
    capabilities: list[str] = Field(default_factory=lambda: list(SERVER_CAPABILITIES))
    requiredCapabilities: list[str] = Field(default_factory=list)
