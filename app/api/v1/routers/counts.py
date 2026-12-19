"""Live counting endpoints."""
from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ....db.models import Camera, CountEvent
from ....services import audit
from ....services import auth as auth_service
from ....services import stats as stats_service
from ...deps import client_ip, get_db, get_runtime, require_permission
from ..schemas import (
    CountEventOut,
    CountsOut,
    CountStatsOut,
    GlobalCountsOut,
    LiveCountOut,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/counts", tags=["counts"])


@router.get("", response_model=GlobalCountsOut)
def global_counts(
    runtime=Depends(get_runtime),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> GlobalCountsOut:
    snapshot = runtime.counts_snapshot()
    return GlobalCountsOut(summary=snapshot["global"], per_camera=snapshot["per_camera"])


@router.get("/camera/{camera_id}", response_model=CountsOut)
def camera_counts(
    camera_id: int,
    runtime=Depends(get_runtime),
    session: Session = Depends(get_db),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> CountsOut:
    if session.get(Camera, camera_id) is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    return CountsOut(**runtime.camera_counts(camera_id))


@router.get("/stats", response_model=CountStatsOut)
def count_stats(
    interval: str = Query("day", pattern="^(hour|day|week|month)$"),
    camera_id: Optional[int] = None,
    zone_id: Optional[int] = None,
    today: bool = Query(False),
    session: Session = Depends(get_db),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> CountStatsOut:
    """Aggregated count statistics with a timeline."""
    return CountStatsOut(
        **stats_service.count_statistics(
            session, interval=interval, camera_id=camera_id, zone_id=zone_id, today=today
        )
    )


@router.get("/live", response_model=List[LiveCountOut])
def live_counts(
    runtime=Depends(get_runtime),
    session: Session = Depends(get_db),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> List[LiveCountOut]:
    """Live counts of every camera."""
    snapshot = runtime.counts_snapshot()
    return [LiveCountOut(**row) for row in stats_service.live_counts(session, snapshot["per_camera"])]


@router.get("/events", response_model=List[CountEventOut])
def recent_events(
    limit: int = 100,
    camera_id: Optional[int] = None,
    session: Session = Depends(get_db),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> List[CountEventOut]:
    statement = select(CountEvent).order_by(CountEvent.id.desc()).limit(max(1, min(limit, 1000)))
    if camera_id is not None:
        statement = statement.where(CountEvent.camera_id == camera_id)
    events = session.execute(statement).scalars().all()
    names = {camera.id: camera.name for camera in session.execute(select(Camera)).scalars()}
    return [
        CountEventOut(
            id=event.id,
            timestamp=event.ts,
            camera_id=event.camera_id,
            camera_name=names.get(event.camera_id, ""),
            kind=event.kind,
            target_id=event.target_id,
            target_name=event.target_name,
            direction=event.direction,
            track_id=event.track_id,
            confidence=event.confidence,
        )
        for event in events
    ]


@router.post("/reset")
def reset_counters(
    request: Request,
    camera_id: Optional[int] = None,
    runtime=Depends(get_runtime),
    session: Session = Depends(get_db),
    user: object = Depends(require_permission(auth_service.PERM_COUNTERS_RESET)),
) -> dict:
    runtime.reset_counters(camera_id)
    audit.record(
        session,
        "counters_reset",
        user=user,
        entity_type="counter",
        entity_id=camera_id,
        details="camera=%s" % (camera_id or "all"),
        ip_address=client_ip(request),
    )
    session.commit()
    return {"ok": True, "camera_id": camera_id}
