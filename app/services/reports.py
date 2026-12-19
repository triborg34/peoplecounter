"""Report queries and aggregation over the stored count events."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Camera, CountEvent

MAX_EVENT_ROWS = 2000


@dataclass
class ReportFilters:
    start: Optional[dt.datetime] = None
    end: Optional[dt.datetime] = None
    camera_ids: List[int] = field(default_factory=list)
    kind: Optional[str] = None          # line | area
    target_id: Optional[int] = None
    direction: Optional[str] = None     # IN | OUT

    def describe(self) -> str:
        parts = []
        if self.start:
            parts.append("from " + self.start.isoformat(sep=" ", timespec="minutes"))
        if self.end:
            parts.append("to " + self.end.isoformat(sep=" ", timespec="minutes"))
        if self.camera_ids:
            parts.append("cameras " + ",".join(str(c) for c in self.camera_ids))
        if self.kind:
            parts.append("kind " + self.kind)
        if self.direction:
            parts.append("direction " + self.direction)
        return ", ".join(parts) or "all events"


def _apply_filters(statement, filters: ReportFilters):
    if filters.start:
        statement = statement.where(CountEvent.ts >= filters.start)
    if filters.end:
        statement = statement.where(CountEvent.ts <= filters.end)
    if filters.camera_ids:
        statement = statement.where(CountEvent.camera_id.in_(filters.camera_ids))
    if filters.kind:
        statement = statement.where(CountEvent.kind == filters.kind)
    if filters.target_id is not None:
        statement = statement.where(CountEvent.target_id == filters.target_id)
    if filters.direction:
        statement = statement.where(CountEvent.direction == filters.direction)
    return statement


def fetch_events(session: Session, filters: ReportFilters) -> List[CountEvent]:
    statement = select(CountEvent).where(CountEvent.id > 0)
    statement = _apply_filters(statement, filters).order_by(CountEvent.ts)
    return list(session.execute(statement).scalars())


def floor_bucket(timestamp: dt.datetime, interval: str) -> dt.datetime:
    timestamp = timestamp.replace(second=0, microsecond=0)
    if interval == "minute":
        return timestamp
    if interval == "hour":
        return timestamp.replace(minute=0)
    if interval == "day":
        return timestamp.replace(hour=0)
    if interval == "week":
        start = timestamp - dt.timedelta(days=timestamp.weekday())
        return start.replace(hour=0)
    if interval == "month":
        return timestamp.replace(day=1, hour=0)
    raise ValueError("unsupported interval: " + str(interval))


def bucket_label(bucket: dt.datetime, interval: str) -> str:
    if interval == "minute":
        return bucket.strftime("%Y-%m-%d %H:%M")
    if interval == "hour":
        return bucket.strftime("%Y-%m-%d %H:00")
    if interval == "day":
        return bucket.strftime("%Y-%m-%d")
    if interval == "week":
        return bucket.strftime("%Y-W%V")
    if interval == "month":
        return bucket.strftime("%Y-%m")
    return bucket.strftime("%Y-%m-%d %H:%M")


def _empty_counts() -> Dict[str, int]:
    return {"in": 0, "out": 0, "total": 0}


def _add(entry: Dict[str, Any], direction: str) -> None:
    entry["out" if direction == "OUT" else "in"] += 1
    entry["total"] += 1


def _camera_names(session: Session) -> Dict[int, str]:
    return {camera.id: camera.name for camera in session.execute(select(Camera)).scalars()}


def _event_row(event: CountEvent, camera_names: Dict[int, str]) -> Dict[str, Any]:
    return {
        "timestamp": event.ts.isoformat(sep=" "),
        "camera_id": event.camera_id,
        "camera_name": camera_names.get(event.camera_id, ""),
        "kind": event.kind,
        "target_id": event.target_id,
        "target_name": event.target_name,
        "direction": event.direction,
        "track_id": event.track_id,
        "confidence": round(event.confidence, 3),
    }


def summarise(
    session: Session,
    filters: ReportFilters,
    interval: str = "hour",
    max_events: int = MAX_EVENT_ROWS,
) -> Dict[str, Any]:
    """Every aggregation of a report in a single pass over one query.

    The individual helpers below exist for callers that only need one piece;
    the report endpoint uses this so a dashboard refresh reads the events once
    instead of once per section.
    """
    events = fetch_events(session, filters)
    camera_names = _camera_names(session)

    totals = {"in": 0, "out": 0, "total": 0, "events": len(events)}
    series: Dict[dt.datetime, Dict[str, int]] = {}
    per_camera: Dict[int, Dict[str, Any]] = {}
    per_target: Dict[Tuple[str, int], Dict[str, Any]] = {}
    per_hour: Dict[int, int] = {}

    for event in events:
        _add(totals, event.direction)

        bucket = series.setdefault(floor_bucket(event.ts, interval), _empty_counts())
        _add(bucket, event.direction)

        camera_entry = per_camera.setdefault(
            event.camera_id,
            {
                "camera_id": event.camera_id,
                "camera_name": camera_names.get(event.camera_id, ""),
                **_empty_counts(),
            },
        )
        _add(camera_entry, event.direction)

        target_entry = per_target.setdefault(
            (event.kind, event.target_id or 0),
            {
                "kind": event.kind,
                "target_id": event.target_id,
                "target_name": event.target_name,
                **_empty_counts(),
            },
        )
        _add(target_entry, event.direction)

        per_hour[event.ts.hour] = per_hour.get(event.ts.hour, 0) + 1

    return {
        "totals": totals,
        "timeseries": [
            {"bucket": bucket_label(key, interval), "start": key.isoformat(), **series[key]}
            for key in sorted(series)
        ],
        "by_camera": sorted(per_camera.values(), key=lambda item: item["camera_id"]),
        "by_target": sorted(per_target.values(), key=lambda item: (item["kind"], item["target_id"] or 0)),
        "peak_hours": [
            {"hour": hour, "label": "{:02d}:00".format(hour), "count": count}
            for hour, count in sorted(per_hour.items(), key=lambda item: (-item[1], item[0]))
        ],
        "events": [_event_row(event, camera_names) for event in events[:max_events]],
    }


# -- single-purpose helpers (used by exports and scripts) ---------------
def timeseries(session: Session, filters: ReportFilters, interval: str = "hour") -> List[Dict[str, Any]]:
    buckets: Dict[dt.datetime, Dict[str, int]] = {}
    for event in fetch_events(session, filters):
        _add(buckets.setdefault(floor_bucket(event.ts, interval), _empty_counts()), event.direction)
    return [
        {"bucket": bucket_label(key, interval), "start": key.isoformat(), **buckets[key]}
        for key in sorted(buckets)
    ]


def summary_by_camera(session: Session, filters: ReportFilters) -> List[Dict[str, Any]]:
    names = _camera_names(session)
    result: Dict[int, Dict[str, Any]] = {}
    for event in fetch_events(session, filters):
        _add(
            result.setdefault(
                event.camera_id,
                {
                    "camera_id": event.camera_id,
                    "camera_name": names.get(event.camera_id, ""),
                    **_empty_counts(),
                },
            ),
            event.direction,
        )
    return sorted(result.values(), key=lambda item: item["camera_id"])


def summary_by_target(session: Session, filters: ReportFilters) -> List[Dict[str, Any]]:
    result: Dict[Tuple[str, int], Dict[str, Any]] = {}
    for event in fetch_events(session, filters):
        _add(
            result.setdefault(
                (event.kind, event.target_id or 0),
                {
                    "kind": event.kind,
                    "target_id": event.target_id,
                    "target_name": event.target_name,
                    **_empty_counts(),
                },
            ),
            event.direction,
        )
    return sorted(result.values(), key=lambda item: (item["kind"], item["target_id"] or 0))


def peak_hours(session: Session, filters: ReportFilters) -> List[Dict[str, Any]]:
    """Busiest hour of the day, based on the number of counted events."""
    counter: Dict[int, int] = {}
    for event in fetch_events(session, filters):
        counter[event.ts.hour] = counter.get(event.ts.hour, 0) + 1
    return [
        {"hour": hour, "label": "{:02d}:00".format(hour), "count": count}
        for hour, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    ]


def totals(session: Session, filters: ReportFilters) -> Dict[str, int]:
    events = fetch_events(session, filters)
    in_count = sum(1 for event in events if event.direction == "IN")
    out_count = sum(1 for event in events if event.direction == "OUT")
    return {"in": in_count, "out": out_count, "total": in_count + out_count, "events": len(events)}


def event_rows(session: Session, filters: ReportFilters) -> List[Dict[str, Any]]:
    camera_names = _camera_names(session)
    return [_event_row(event, camera_names) for event in fetch_events(session, filters)]
