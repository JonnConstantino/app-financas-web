from __future__ import annotations

from fastapi import APIRouter

from app.api.schemas import HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """Minimal unauthenticated health endpoint per CONTRATO_SYNC_V1.md (zero private data)."""
    return HealthResponse(service="financas", protocolVersion=1)
