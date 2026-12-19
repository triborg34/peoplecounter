"""Aggregations behind the live-counting endpoints.

The router stays thin: everything that has to know about time windows, naive
UTC storage or the shape of the aggregation lives here, where it is testable
without an HTTP client.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..db.models import Camera, CounterArea, CountEvent

#: ``interval`` query values -> (window length, strftime group format).
INTERVALS: Dict[str, tuple] = {
    "hour": (dt.timedelta(hours=1), "%Y-%m-%d %H:%M"),
    "day": (dt.timedelta(days=1), "%Y-%m-%d %H:00"),
    "week": (dt.timedelta(weeks=1), "%Y-%m-%d"),
    "month": (dt.timedelta(days=30), "%Y-%m-%d"),
}

#: "today" means the calendar day just gone in the user's local time, grouped
#: per hour, not a rolling 24h window (which would pull in yesterday evening
#: and hide the meaning of a label like "today's entries").
TODAY_FORMAT = "%Y-%m-%d %H:00"
MAX_LAST_EVENTS = 1000


def _naive_utc(value: dt.datetime) -> dt.datetime:
    """CountEvent.ts is stored as naive UTC, so window bounds must match."""
    return value.astimezone(dt.timezone.utc).replace(tzinfo=None) if value.tzinfo else value


def window_start(interval: str, today: bool = False, now: Optional[dt.datetime] = None) -> dt.datetime:
    """Start of the reporting window, as naive UTC."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if today:
        local_midnight = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        return _naive_utc(local_midnight)
    length, _ = INTERVALS.get(interval, INTERVALS["month"])
    return _naive_utc(now - length)


def group_format(interval: str, today: bool = False) -> str:
    if today:
        return TODAY_FORMAT
    _, fmt = INTERVALS.get(interval, INTERVALS["month"])
    return fmt


def _is_in(direction: Optional[str]) -> bool:
    """The engine stores "IN"/"OUT"; compare case-insensitively."""
    return (direction or "").strip().upper() == "IN"


def count_statistics(
    session: Session,
    interval: str = "day",
    camera_id: Optional[int] = None,
    zone_id: Optional[int] = None,
    today: bool = False,
    now: Optional[dt.datetime] = None,
) -> Dict[str, Any]:
    """Totals, per-camera/per-zone breakdown and a timeline for one window."""
    start_time = window_start(interval, today, now)
    fmt = group_format(interval, today)

    query = session.query(
        CountEvent.ts, CountEvent.camera_id, CountEvent.target_id, CountEvent.direction
    ).filter(CountEvent.ts >= start_time)
    if camera_id is not None:
        query = query.filter(CountEvent.camera_id == camera_id)
    if zone_id is not None:
        query = query.filter(CountEvent.target_id == zone_id)

    total_in = 0
    total_out = 0
    by_camera: Dict[str, Dict[str, int]] = {}
    by_zone: Dict[str, Dict[str, int]] = {}
    timeline: Dict[str, Dict[str, int]] = {}

    camera_names = {camera.id: camera.name for camera in session.query(Camera).all()}
    zone_names = {zone.id: zone.name for zone in session.query(CounterArea).all()}

    for event in query.all():
        timestamp = event.ts
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=dt.timezone.utc)
        bucket = timeline.setdefault(timestamp.strftime(fmt), {"in": 0, "out": 0})

        in_event = _is_in(event.direction)
        key = "in" if in_event else "out"
        if in_event:
            total_in += 1
        else:
            total_out += 1
        bucket[key] += 1

        camera_name = camera_names.get(event.camera_id, "camera_%s" % event.camera_id)
        camera_entry = by_camera.setdefault(camera_name, {"in": 0, "out": 0, "net": 0})
        camera_entry[key] += 1
        camera_entry["net"] = camera_entry["in"] - camera_entry["out"]

        # CountEvent has no zone_id column: zone/line identity is target_id.
        if event.target_id is not None:
            zone_name = zone_names.get(event.target_id, "zone_%s" % event.target_id)
            zone_entry = by_zone.setdefault(zone_name, {"in": 0, "out": 0, "net": 0})
            zone_entry[key] += 1
            zone_entry["net"] = zone_entry["in"] - zone_entry["out"]

    return {
        "total_in": total_in,
        "total_out": total_out,
        "net_count": total_in - total_out,
        "by_camera": by_camera,
        "by_zone": by_zone,
        "timeline": [
            {"timestamp": key, "in": value["in"], "out": value["out"]}
            for key, value in sorted(timeline.items())
        ],
    }


def last_event_per_camera(session: Session, limit: int = MAX_LAST_EVENTS) -> Dict[int, CountEvent]:
    """Newest stored event of every camera (one bounded query)."""
    recent = session.query(CountEvent).order_by(CountEvent.id.desc()).limit(limit).all()
    newest: Dict[int, CountEvent] = {}
    for event in recent:
        newest.setdefault(event.camera_id, event)
    return newest


def live_counts(
    session: Session,
    per_camera: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Join the engine snapshot of every camera with names and last event."""
    camera_names = {camera.id: camera.name for camera in session.query(Camera).all()}
    zone_names = {zone.id: zone.name for zone in session.query(CounterArea).all()}
    newest = last_event_per_camera(session)

    rows: List[Dict[str, Any]] = []
    for entry in per_camera:
        camera_id = entry["camera_id"]
        total_in = entry.get("in", 0)
        total_out = entry.get("out", 0)
        zone_id = entry.get("zone_id")
        last_event = newest.get(camera_id)
        rows.append(
            {
                "camera_id": camera_id,
                "camera_name": camera_names.get(camera_id, "camera_%s" % camera_id),
                "zone_id": zone_id,
                "zone_name": zone_names.get(zone_id) if zone_id else None,
                "current_count": total_in - total_out,
                "total_in": total_in,
                "total_out": total_out,
                "last_event": (
                    {
                        "id": last_event.id,
                        "timestamp": last_event.ts,
                        "camera_id": last_event.camera_id,
                        "camera_name": camera_names.get(last_event.camera_id, ""),
                        "kind": last_event.kind,
                        "target_id": last_event.target_id,
                        "target_name": last_event.target_name,
                        "direction": last_event.direction,
                        "track_id": last_event.track_id,
                        "confidence": last_event.confidence,
                    }
                    if last_event is not None
                    else None
                ),
            }
        )
    return rows
