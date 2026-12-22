from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ..services.real_scores import real_scores

router = APIRouter(prefix="/api/real-matches", tags=["real matches"])


@router.get("")
async def real_matches() -> dict[str, Any]:
    """Real scores from outside. Kept apart from /api/matches, whose matches have balls, predictions and a socket."""
    return await real_scores.view()
