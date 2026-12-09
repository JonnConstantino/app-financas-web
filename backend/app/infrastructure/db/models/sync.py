from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db.base import Base


class DatasetState(Base):
    """Single-owner authoritative dataset identity, epoch, and monotonic commit cursor."""

    __tablename__ = "dataset_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    dataset_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    epoch: Mapped[str] = mapped_column(String(36), nullable=False)
    protocol_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    initialized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    current_cursor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class EntityRevision(Base):
    """Authoritative server-assigned revision and tombstone registry (survives hard deletes)."""

    __tablename__ = "entity_revisions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "entity_type", "entity_id", name="uq_entity_revisions_key"),
        Index("ix_entity_revisions_dataset_type", "dataset_id", "entity_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(String(36), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SyncOperation(Base):
    """Idempotent operation ledger preserving exact outcome for lost-ACK retries."""

    __tablename__ = "sync_operations"
    __table_args__ = (
        Index("ix_sync_operations_dataset_epoch", "dataset_id", "epoch"),
        Index("ix_sync_operations_created_at", "created_at"),
    )

    operation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(36), nullable=False)
    epoch: Mapped[str] = mapped_column(String(36), nullable=False)
    device_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("devices.id", ondelete="RESTRICT"),
        nullable=True,
    )
    command: Mapped[str] = mapped_column(String(64), nullable=False)
    command_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    commit_cursor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    response_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SyncCommit(Base):
    """Atomic commit envelope ordered strictly by monotonic cursor allocated under lock."""

    __tablename__ = "sync_commits"
    __table_args__ = (
        UniqueConstraint("dataset_id", "cursor", name="uq_sync_commits_dataset_cursor"),
        Index("ix_sync_commits_dataset_epoch_cursor", "dataset_id", "epoch", "cursor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dataset_id: Mapped[str] = mapped_column(String(36), nullable=False)
    epoch: Mapped[str] = mapped_column(String(36), nullable=False)
    cursor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    operation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("sync_operations.operation_id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    device_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("devices.id", ondelete="RESTRICT"),
        nullable=True,
    )
    committed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SyncCommitChange(Base):
    """Immutable per-entity upsert/tombstone entries belonging to a single SyncCommit."""

    __tablename__ = "sync_commit_changes"
    __table_args__ = (
        UniqueConstraint("commit_id", "seq", name="uq_sync_commit_changes_commit_seq"),
        Index("ix_sync_commit_changes_entity", "entity_type", "entity_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    commit_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("sync_commits.id", ondelete="RESTRICT"),
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    data_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class ReportedConflict(Base):
    """Minimal conflict metadata reported by Android clients for visibility in web settings."""

    __tablename__ = "reported_conflicts"
    __table_args__ = (
        UniqueConstraint("device_id", "operation_id", name="uq_reported_conflicts_device_op"),
        Index("ix_reported_conflicts_resolved", "resolved"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    device_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("devices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    operation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(48), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    command: Mapped[str] = mapped_column(String(64), nullable=False)
    expected_revision: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    server_revision: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
