"""Camera CRUD, status, snapshots and MJPEG streaming."""
from __future__ import annotations

import logging
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ....db.models import Camera
from ....services import audit
from ....services import auth as auth_service
from ....services.cameras import (
    CameraPayloadError,
    apply_camera_changes,
    apply_camera_payload,
    camera_stream_url,
    mjpeg_frames,
    test_connection,
)
from ...deps import client_ip, get_db, get_runtime, require_permission
from ..schemas import (
    CameraCreate,
    CameraOut,
    CameraStatusOut,
    CameraUpdate,
    TestConnectionResult,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/cameras", tags=["cameras"])

STREAM_HEADERS = {"Cache-Control": "no-cache", "Pragma": "no-cache"}
STREAM_MEDIA_TYPE = "multipart/x-mixed-replace; boundary=frame"


def _status_of(runtime, camera_id: int) -> dict:
    for info in runtime.camera_manager.camera_status():
        if info["camera_id"] == camera_id:
            return info
    return {}


def _camera_out(camera: Camera, runtime) -> CameraOut:
    status_info = _status_of(runtime, camera.id)
    return CameraOut(
        id=camera.id,
        name=camera.name,
        location=camera.location or "",
        source_type=camera.source_type,
        enabled=camera.enabled,
        host=camera.host,
        port=camera.port,
        username=camera.username,
        has_password=bool(camera.password_enc),
        rtsp_path=camera.rtsp_path or "",
        rtsp_url=camera.rtsp_url,
        file_path=camera.file_path,
        fps_limit=camera.fps_limit,
        detection_enabled=camera.detection_enabled,
        use_gpu=camera.use_gpu,
        color=camera.color,
        status=status_info.get("status", "offline"),
        live_fps=status_info.get("fps", 0.0),
        last_error=status_info.get("error", ""),
    )


def _get_camera_or_404(session: Session, camera_id: int) -> Camera:
    camera = session.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status_code=404, detail="Camera not found")
    return camera


@router.get("", response_model=List[CameraOut])
def list_cameras(
    session: Session = Depends(get_db),
    runtime=Depends(get_runtime),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> List[CameraOut]:
    cameras = session.execute(select(Camera).order_by(Camera.name)).scalars().all()
    return [_camera_out(camera, runtime) for camera in cameras]


@router.post("", response_model=CameraOut, status_code=201)
def create_camera(
    payload: CameraCreate,
    request: Request,
    session: Session = Depends(get_db),
    runtime=Depends(get_runtime),
    user: object = Depends(require_permission(auth_service.PERM_CAMERAS_MANAGE)),
) -> CameraOut:
    if session.query(Camera).filter(Camera.name == payload.name).first():
        raise HTTPException(status_code=409, detail="A camera with this name already exists")

    camera = Camera(
        name=payload.name,
        location=payload.location or "",
        fps_limit=payload.fps_limit,
        detection_enabled=payload.detection_enabled,
        enabled=payload.enabled,
    )
    try:
        apply_camera_payload(camera, payload, runtime.secret_box)
    except CameraPayloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    session.add(camera)
    session.flush()
    audit.record(
        session, "camera_created", user=user, entity_type="camera", entity_id=camera.id,
        details=camera.name, ip_address=client_ip(request),
    )
    session.commit()
    runtime.sync_camera(camera.id)
    return _camera_out(camera, runtime)


@router.get("/{camera_id}", response_model=CameraOut)
def get_camera(
    camera_id: int,
    session: Session = Depends(get_db),
    runtime=Depends(get_runtime),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> CameraOut:
    return _camera_out(_get_camera_or_404(session, camera_id), runtime)


@router.patch("/{camera_id}", response_model=CameraOut)
def update_camera(
    camera_id: int,
    payload: CameraUpdate,
    request: Request,
    session: Session = Depends(get_db),
    runtime=Depends(get_runtime),
    user: object = Depends(require_permission(auth_service.PERM_CAMERAS_MANAGE)),
) -> CameraOut:
    camera = _get_camera_or_404(session, camera_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("name"):
        clash = session.query(Camera).filter(Camera.name == data["name"], Camera.id != camera_id).first()
        if clash:
            raise HTTPException(status_code=409, detail="A camera with this name already exists")
    apply_camera_changes(camera, data, runtime.secret_box)
    audit.record(
        session, "camera_updated", user=user, entity_type="camera", entity_id=camera.id,
        details=",".join(sorted(data)), ip_address=client_ip(request),
    )
    session.commit()
    runtime.sync_camera(camera_id)
    return _camera_out(camera, runtime)


@router.delete("/{camera_id}", status_code=204)
def delete_camera(
    camera_id: int,
    request: Request,
    session: Session = Depends(get_db),
    runtime=Depends(get_runtime),
    user: object = Depends(require_permission(auth_service.PERM_CAMERAS_MANAGE)),
) -> None:
    camera = _get_camera_or_404(session, camera_id)
    name = camera.name
    runtime.remove_camera(camera_id)
    session.delete(camera)
    audit.record(
        session, "camera_deleted", user=user, entity_type="camera", entity_id=camera_id,
        details=name, ip_address=client_ip(request),
    )
    session.commit()


@router.post("/{camera_id}/test", response_model=TestConnectionResult)
def test_camera_connection(
    camera_id: int,
    session: Session = Depends(get_db),
    runtime=Depends(get_runtime),
    _: object = Depends(require_permission(auth_service.PERM_CAMERAS_MANAGE)),
) -> TestConnectionResult:
    camera = _get_camera_or_404(session, camera_id)
    url = camera_stream_url(camera, runtime.secret_box)
    return TestConnectionResult(**test_connection(url, camera.source_type))


@router.get("/{camera_id}/status", response_model=CameraStatusOut)
def camera_status(
    camera_id: int,
    session: Session = Depends(get_db),
    runtime=Depends(get_runtime),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> CameraStatusOut:
    camera = _get_camera_or_404(session, camera_id)
    info = _status_of(runtime, camera_id)
    if info:
        return CameraStatusOut(**info)
    return CameraStatusOut(camera_id=camera_id, name=camera.name, status="offline")


@router.get("/{camera_id}/snapshot")
def camera_snapshot(
    camera_id: int,
    runtime=Depends(get_runtime),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> Response:
    import cv2

    frame = runtime.camera_manager.latest_frame(camera_id)
    if frame is None:
        raise HTTPException(status_code=404, detail="No frame available for this camera")
    ok, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise HTTPException(status_code=500, detail="Could not encode the snapshot")
    return Response(content=buffer.tobytes(), media_type="image/jpeg")


@router.get("/{camera_id}/stream")
def stream_camera(
    camera_id: int,
    fps: float = 10.0,
    runtime=Depends(get_runtime),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> StreamingResponse:
    return StreamingResponse(
        mjpeg_frames(runtime, camera_id, annotated=True, fps=fps),
        media_type=STREAM_MEDIA_TYPE,
        headers=STREAM_HEADERS,
    )


@router.get("/{camera_id}/stream/raw")
def stream_camera_raw(
    camera_id: int,
    fps: float = 10.0,
    runtime=Depends(get_runtime),
    _: object = Depends(require_permission(auth_service.PERM_VIEW)),
) -> StreamingResponse:
    return StreamingResponse(
        mjpeg_frames(runtime, camera_id, annotated=False, fps=fps),
        media_type=STREAM_MEDIA_TYPE,
        headers=STREAM_HEADERS,
    )
