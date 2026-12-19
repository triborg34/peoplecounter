"""Headless API server (the only entry point of the application).

Usage:
    python -m app                    # equivalent to `python -m app.server`
    python -m app.server             # uses the configured host/port
    python -m app.server --host 0.0.0.0 --port 8080 --no-web
"""
from __future__ import annotations

import argparse
import logging
import threading
from typing import List, Optional

from .config import Settings, get_settings
from .logging_setup import setup_logging
from .webui import launch_webui, stop_dev_webui

log = logging.getLogger(__name__)


def create_server_app(settings: Optional[Settings] = None, runtime=None, manage_runtime: bool = True):
    """Build the FastAPI app for a server run (runtime lifecycle owned here)."""
    from .api.app import create_app

    return create_app(
        runtime=runtime,
        settings=settings or get_settings(),
        manage_runtime=manage_runtime,
    )


def run_server(
    settings: Optional[Settings] = None,
    host: Optional[str] = None,
    port: Optional[int] = None,
    runtime=None,
    open_web: Optional[bool] = None,
) -> None:
    import uvicorn

    settings = settings or get_settings()
    setup_logging(
        settings.log_level, settings.log_dir, settings.log_max_bytes, settings.log_backup_count
    )
    app = create_server_app(settings, runtime=runtime)

    # Web UI: a production build is always served; the Vite dev server and the
    # browser window only when the launcher is enabled (--no-web switches it off).
    effective = "off" if open_web is False else settings.web_ui
    settings = settings.model_copy(update={"web_ui": effective})
    dev_proc = launch_webui(app, settings, host or settings.api_host, int(port or settings.api_port))

    try:
        uvicorn.run(
            app,
            host=host or settings.api_host,
            port=int(port or settings.api_port),
            log_level=settings.log_level.lower(),
            # Bound the graceful phase: MJPEG / WebSocket clients that never
            # disconnect would otherwise stall the shutdown forever.
            timeout_graceful_shutdown=2.0,
        )
    except KeyboardInterrupt:
        log.info("Server received KeyboardInterrupt - exiting gracefully")
    finally:
        log.info("Cleaning up and stopping background processes...")
        stop_dev_webui(dev_proc)
        rt = getattr(app.state, "runtime", None)
        if rt is not None and rt.started:
            try:
                rt.stop()
            except Exception:  # pragma: no cover - best effort on the way out
                log.exception("Failed to stop the engine runtime")
        log.info("Graceful shutdown complete.")


class EmbeddedApiServer:
    """Runs the FastAPI app on a background thread inside the same process.

    The caller owns the engine runtime (``manage_runtime=False``), so stopping
    the server never tears down the pipeline that the surrounding process is
    still using. Used by the test-suite and by embeddings of the API.
    """

    def __init__(self, runtime, host: Optional[str] = None, port: Optional[int] = None,
                 settings: Optional[Settings] = None):
        import uvicorn

        self.settings = settings or get_settings()
        self.host = host or self.settings.api_host
        self.port = int(port or self.settings.api_port)
        self.runtime = runtime
        self.app = create_server_app(self.settings, runtime=runtime, manage_runtime=False)
        self._config = uvicorn.Config(
            self.app,
            host=self.host,
            port=self.port,
            log_level=self.settings.log_level.lower(),
            lifespan="on",
            # Bound the graceful phase: MJPEG / WebSocket clients that never
            # disconnect would otherwise stall the shutdown for the whole join
            # timeout below (and keep the port bound afterwards).
            timeout_graceful_shutdown=2.0,
        )
        self._server = uvicorn.Server(self._config)
        self._thread: Optional[threading.Thread] = None

    @property
    def running(self) -> bool:
        return self._server is not None and self._server.started

    @property
    def url(self) -> str:
        return "http://" + self.host + ":" + str(self.port)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return

        def _run() -> None:
            try:
                self._server.run()
            except Exception:  # pragma: no cover - defensive
                log.exception("Embedded API server crashed")

        self._thread = threading.Thread(target=_run, name="api-server", daemon=True)
        self._thread.start()
        log.info("Embedded API server starting on %s", self.url)

    def stop(self, timeout: float = 6.0) -> None:
        # Remember the ws loops we started so we can wake them below; new
        # WebSocket connections are no longer accepted after should_exit is set.
        loops = self._pending_ws_loops()
        if self._server is not None:
            self._server.should_exit = True
        self._wake_ws_loops(loops)
        if self._thread:
            self._thread.join(timeout=timeout)
            self._thread = None
        if self._wake_ws_loops(loops):
            log.info(
                "Embedded API server stopped (forced %d lingering WebSocket(s) closed)", len(loops)
            )
        else:
            log.info("Embedded API server stopped")

    def _pending_ws_loops(self, limit: int = 50) -> List[threading.Event]:
        """Stop events of the WebSocket loops still waiting for the next event.

        uvicorn's graceful shutdown waits for every open WebSocket until its
        client disconnects. That would stall the shutdown for the whole
        timeout, because MJPEG views and WebSocket feeds are long lived. The
        same events are used by each ws loop as its stop flag, so we can wake
        them up here to let uvicorn finish quickly.
        """
        loops: List[threading.Event] = []
        for loop in getattr(self.runtime, "api_ws_loops", []):
            if len(loops) >= limit:
                break
            if isinstance(loop, threading.Event):
                loops.append(loop)
        return loops

    @staticmethod
    def _wake_ws_loops(loops: List[threading.Event]) -> int:
        """Signal the wake-up loop and return how many were signalled."""
        signalled = 0
        for loop in loops:
            try:
                loop.set()
                signalled += 1
            except Exception:  # pragma: no cover - defensive
                pass
        return signalled


def main() -> None:
    parser = argparse.ArgumentParser(description="People counter API server")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", default=None, type=int)
    parser.add_argument(
        "--no-web",
        action="store_true",
        help="do not start the Vite dev server and do not open a browser "
             "(a built web-ui/dist is still served)",
    )
    args = parser.parse_args()
    try:
        run_server(host=args.host, port=args.port, open_web=False if args.no_web else None)
    except KeyboardInterrupt:
        print("\n[INFO] Application gracefully stopped.")


if __name__ == "__main__":
    main()
