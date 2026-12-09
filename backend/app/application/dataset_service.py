from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import utc_now
from app.infrastructure.db.models.sync import DatasetState


def ensure_dataset_state(db: Session, settings: Settings) -> DatasetState:
    state = db.scalar(select(DatasetState).where(DatasetState.id == 1))
    if state is not None:
        return state
    now = utc_now()
    state = DatasetState(
        id=1,
        dataset_id=str(uuid.uuid4()),
        epoch=str(uuid.uuid4()),
        protocol_version=settings.protocol_version,
        schema_version=settings.schema_version,
        initialized=False,
        current_cursor=0,
        created_at=now,
        updated_at=now,
    )
    db.add(state)
    db.commit()
    db.refresh(state)
    return state


def rotate_dataset_epoch(db: Session, settings: Settings) -> DatasetState:
    """Rotates dataset epoch (required after authoritative restore to force explicit rejoin)."""
    state = ensure_dataset_state(db, settings)
    state.epoch = str(uuid.uuid4())
    state.updated_at = utc_now()
    db.commit()
    db.refresh(state)
    return state
