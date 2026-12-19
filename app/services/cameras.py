"""Camera helpers: connection test, stream url resolution and payload mapping.

Everything that turns an API payload or a stored row into a live stream url
lives here, so the router stays a thin HTTP layer and the engine can reuse the
exact same rules (``EngineRuntime.camera_url``).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Dict, Iterable

from ..engine.sources import build_rtsp_url, parse_source, strip_credentials

log = logging.getLogger(__name__)

#: Camera source modes accepted by the API.
MODE_MANUAL = "manual"
MODE_URL = "url"
MODE_FILE = "file"

#: ``camera.source_type`` values (the stored form of the mode).
SOURCE_RTSP = "rtsp"
SOURCE_FILE = "file"

DEFAULT_RTSP_PORT = 554


class CameraPayloadError(ValueError):
    """The payload cannot be turned into a camera source (400 in the API)."""


# -- streams ------------------------------------------------------------
def camera_stream_url(camera, secret_box) -> str:
    """Resolve the effective url of a camera row (decrypting the password)."""
    if camera.source_type == SOURCE_FILE:
        return camera.file_path or ""
    password = secret_box.decrypt(camera.password_enc) or ""
    if camera.rtsp_url:
        parsed = parse_source(camera.rtsp_url)
        if parsed.username or camera.username:
            return build_rtsp_url(
                parsed.host, parsed.port, parsed.username or camera.username,
                password, parsed.path, parsed.scheme,
            )
        return camera.rtsp_url
    return build_rtsp_url(
        camera.host or "", camera.port, camera.username, password, camera.rtsp_path or ""
    )


def test_connection(url: str, source_type: str = SOURCE_RTSP, timeout: float = 8.0) -> Dict[str, Any]:
    """Try to open a stream and grab a single frame.

    The capture runs in a worker thread so a hanging RTSP connection cannot
    block the caller beyond the timeout.
    """
    import cv2

    result: Dict[str, Any] = {"ok": False, "message": "", "width": 0, "height": 0, "fps": 0.0}
    if not url:
        result["message"] = "No source configured"
        return result

    def worker() -> None:
        capture = None
        try:
            if source_type == SOURCE_FILE:
                capture = cv2.VideoCapture(url)
            else:
                try:
                    capture = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
                except Exception:
                    capture = cv2.VideoCapture(url)
            if not capture.isOpened():
                result["message"] = "Could not open the stream"
                return
            ok, frame = capture.read()
            if not ok or frame is None:
                result["message"] = "Stream opened but no frame could be read"
                return
            height, width = frame.shape[:2]
            result.update(
                {
                    "ok": True,
                    "message": "Connection successful",
                    "width": int(width),
                    "height": int(height),
                    "fps": float(capture.get(cv2.CAP_PROP_FPS) or 0.0),
                }
            )
        except Exception as exc:
            result["message"] = "Connection failed: " + str(exc)
        finally:
            if capture is not None:
                try:
                    capture.release()
                except Exception:
                    pass

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    thread.join(timeout=timeout)
    if thread.is_alive():
        result["message"] = "Connection timed out after " + str(int(timeout)) + "s"
    return result


def mjpeg_frames(runtime, camera_id: int, annotated: bool = True, fps: float = 10.0):
    """Yield multipart JPEG frames of one camera (the MJPEG stream body)."""
    import cv2

    interval = 1.0 / max(1.0, fps)
    boundary = b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
    while True:
        frame = (
            runtime.camera_manager.latest_frame(camera_id)
            if annotated
            else runtime.camera_manager.raw_frame(camera_id)
        )
        if frame is None:
            time.sleep(0.05)
            continue
        ok, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok:
            continue
        yield boundary + buffer.tobytes() + b"\r\n"
        time.sleep(interval)


# -- payload mapping ----------------------------------------------------
def _secret(secret_box, camera, plain) -> None:
    """Store a plaintext password encrypted, or clear it when it is empty."""
    camera.password_enc = secret_box.encrypt(plain) if plain else None


def _apply_url(camera, url: str, payload, secret_box) -> None:
    url = (url or "").strip()
    if not url:
        raise CameraPayloadError("An RTSP url is required")
    parsed = parse_source(url)
    camera.source_type = SOURCE_RTSP
    camera.rtsp_url = strip_credentials(url)
    camera.host = parsed.host
    camera.port = parsed.port or DEFAULT_RTSP_PORT
    camera.username = getattr(payload, "username", None) or parsed.username
    camera.rtsp_path = parsed.path or ""
    camera.file_path = None
    _secret(secret_box, camera, getattr(payload, "password", None) or parsed.password)


def _apply_file(camera, path: str) -> None:
    path = (path or "").strip()
    if not path:
        raise CameraPayloadError("A video file path is required")
    camera.source_type = SOURCE_FILE
    camera.file_path = path
    camera.rtsp_url = None
    camera.host = None
    camera.username = None
    camera.password_enc = None


def _apply_manual(camera, payload, secret_box) -> None:
    host = getattr(payload, "host", None)
    if not host:
        raise CameraPayloadError("Host is required in manual mode")
    camera.source_type = SOURCE_RTSP
    camera.host = host.strip()
    camera.port = getattr(payload, "port", None) or DEFAULT_RTSP_PORT
    camera.username = getattr(payload, "username", None) or None
    camera.rtsp_path = getattr(payload, "rtsp_path", "") or ""
    camera.file_path = None
    camera.rtsp_url = None
    password = getattr(payload, "password", None)
    if password:
        camera.password_enc = secret_box.encrypt(password)


def apply_camera_payload(camera, payload, secret_box) -> None:
    """Write a create payload onto a camera row (secrets get encrypted)."""
    mode = (getattr(payload, "mode", None) or MODE_MANUAL).lower()
    url = getattr(payload, "url", None)
    file_path = getattr(payload, "file_path", None)
    host = getattr(payload, "host", None)

    if mode == MODE_URL or (mode == MODE_MANUAL and url and not host):
        _apply_url(camera, url, payload, secret_box)
    elif mode == MODE_FILE or (mode == MODE_MANUAL and file_path and not host):
        _apply_file(camera, file_path)
    else:
        _apply_manual(camera, payload, secret_box)


#: Fields a PATCH may always overwrite when they are sent and not null.
_PATCH_FIELDS = ("location", "enabled", "fps_limit", "detection_enabled",
                 "host", "port", "rtsp_path")


def apply_camera_changes(camera, data: Dict[str, Any], secret_box) -> None:
    """Apply a PATCH payload (only the keys that were sent) to a camera row."""
    if data.get("name"):
        camera.name = data["name"]
    for field_name in _PATCH_FIELDS:
        if field_name in data and data[field_name] is not None:
            setattr(camera, field_name, data[field_name])
    if "username" in data:
        camera.username = data["username"]
    if data.get("password"):
        camera.password_enc = secret_box.encrypt(data["password"])
    if data.get("url"):
        parsed = parse_source(data["url"])
        camera.source_type = SOURCE_RTSP
        camera.rtsp_url = strip_credentials(data["url"])
        camera.host = parsed.host
        camera.port = parsed.port or DEFAULT_RTSP_PORT
        camera.rtsp_path = parsed.path or ""
        camera.file_path = None
        if parsed.username:
            camera.username = parsed.username
        if parsed.password:
            camera.password_enc = secret_box.encrypt(parsed.password)
    if data.get("file_path"):
        camera.source_type = SOURCE_FILE
        camera.file_path = data["file_path"]


def points_json(points: Iterable[Iterable[float]]) -> str:
    """Serialise polygon points for the ``counter_areas.points`` column."""
    return json.dumps([[float(x), float(y)] for x, y in points])
