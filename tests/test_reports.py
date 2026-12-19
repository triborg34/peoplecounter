"""Tests for the report aggregation and the count statistics service."""
from __future__ import annotations

import datetime as dt

import pytest

from app.db.models import Camera, CounterLine, CountEvent
from app.services import reports as report_service
from app.services import stats as stats_service


def seed(db) -> None:
    """One camera, one line and four stored events across two hours."""
    with db.session_scope() as session:
        camera = Camera(name="Report camera", source_type="file", file_path="n/a", enabled=False)
        session.add(camera)
        session.flush()
        line = CounterLine(
            camera_id=camera.id, name="Door", x1=0.5, y1=0.0, x2=0.5, y2=1.0, direction="IO"
        )
        session.add(line)
        session.flush()
        base = dt.datetime(2024, 5, 1, 9, 0, 0)
        for index, direction in enumerate(("IN", "IN", "OUT", "IN")):
            session.add(
                CountEvent(
                    ts=base + dt.timedelta(minutes=15 * index),
                    camera_id=camera.id,
                    kind="line",
                    target_id=line.id,
                    target_name="Door",
                    direction=direction,
                    track_id=index,
                    confidence=0.9,
                )
            )


def _filters() -> report_service.ReportFilters:
    return report_service.ReportFilters(
        start=dt.datetime(2024, 5, 1, 0, 0), end=dt.datetime(2024, 5, 2, 0, 0)
    )


def test_summarise_aggregates_every_section_in_one_query(db):
    seed(db)
    with db.session_scope() as session:
        data = report_service.summarise(session, _filters(), "hour")

    assert data["totals"] == {"in": 3, "out": 1, "total": 4, "events": 4}
    assert [row["bucket"] for row in data["timeseries"]] == ["2024-05-01 09:00"]
    assert data["timeseries"][0]["total"] == 4
    assert data["by_camera"] == [
        {"camera_id": 1, "camera_name": "Report camera", "in": 3, "out": 1, "total": 4}
    ]
    assert data["by_target"][0]["target_name"] == "Door"
    assert data["peak_hours"][0] == {"hour": 9, "label": "09:00", "count": 4}
    assert len(data["events"]) == 4


def test_summarise_matches_the_single_purpose_helpers(db):
    seed(db)
    filters = _filters()
    with db.session_scope() as session:
        data = report_service.summarise(session, filters, "day")
        assert data["totals"] == report_service.totals(session, filters)
        assert data["by_camera"] == report_service.summary_by_camera(session, filters)
        assert data["by_target"] == report_service.summary_by_target(session, filters)
        assert data["peak_hours"] == report_service.peak_hours(session, filters)
        assert data["events"] == report_service.event_rows(session, filters)
        assert data["timeseries"] == report_service.timeseries(session, filters, "day")


def test_max_events_bounds_the_event_list(db):
    seed(db)
    with db.session_scope() as session:
        data = report_service.summarise(session, _filters(), "hour", max_events=2)
    assert len(data["events"]) == 2
    assert data["totals"]["total"] == 4


def test_count_statistics_window_and_timeline(db):
    seed(db)
    with db.session_scope() as session:
        data = stats_service.count_statistics(
            session, interval="day", now=dt.datetime(2024, 5, 1, 12, 0, tzinfo=dt.timezone.utc)
        )
    assert data["total_in"] == 3
    assert data["total_out"] == 1
    assert data["net_count"] == 2
    assert data["by_camera"]["Report camera"]["net"] == 2
    assert data["timeline"][0]["timestamp"] == "2024-05-01 09:00"


def test_count_statistics_window_excludes_older_events(db):
    seed(db)
    with db.session_scope() as session:
        data = stats_service.count_statistics(
            session, interval="hour", now=dt.datetime(2024, 5, 1, 12, 0, tzinfo=dt.timezone.utc)
        )
    assert data["total_in"] == 0
    assert data["timeline"] == []


def test_window_start_uses_local_midnight_for_today():
    now = dt.datetime(2024, 5, 1, 12, 30, tzinfo=dt.timezone.utc)
    start = stats_service.window_start("day", today=True, now=now)
    local_midnight = now.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    assert start == local_midnight.astimezone(dt.timezone.utc).replace(tzinfo=None)


def test_invalid_interval_is_rejected_by_the_endpoint(client):
    from tests.conftest import auth_headers, login

    headers = auth_headers(login(client))
    assert client.get("/api/v1/counts/stats?interval=decade", headers=headers).status_code == 422


def test_stats_endpoint_returns_the_aggregates(client):
    from tests.conftest import auth_headers, login

    headers = auth_headers(login(client))
    response = client.get("/api/v1/counts/stats?interval=day", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"total_in", "total_out", "net_count", "by_camera", "by_zone", "timeline"}


@pytest.mark.parametrize("fmt", ["yaml", "json"])
def test_export_rejects_an_unknown_format(client, fmt):
    from tests.conftest import auth_headers, login

    headers = auth_headers(login(client))
    response = client.get("/api/v1/reports/export?format=" + fmt, headers=headers)
    assert response.status_code == 400
    assert "unsupported export format" in response.json()["detail"]


def test_export_defaults_to_csv_when_the_format_is_empty(client):
    from tests.conftest import auth_headers, login

    headers = auth_headers(login(client))
    response = client.get("/api/v1/reports/export?format=", headers=headers)
    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]
