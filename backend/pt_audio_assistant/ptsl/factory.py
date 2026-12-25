from __future__ import annotations

import threading
from typing import Optional

from pt_audio_assistant.config import settings
from pt_audio_assistant.models import ConnectionStatus, PTSLMode
from pt_audio_assistant.ptsl.adapter import PTSLAdapter
from pt_audio_assistant.ptsl.live_adapter import LivePTSLAdapter
from pt_audio_assistant.ptsl.mock_adapter import MockPTSLAdapter


class PTSLManager:
    """Manages active live or mock PTSL adapter and supports runtime switching."""

    def __init__(
        self,
        mode: PTSLMode | None = None,
        host: str | None = None,
        port: int | None = None,
    ):
        self._lock = threading.RLock()
        self.mode: PTSLMode = mode or settings.ptsl_mode
        self.host: str = host or settings.ptsl_host
        self.port: int = port or settings.ptsl_port
        self._adapter: Optional[PTSLAdapter] = None
        self._last_error: Optional[str] = None
        self._notes: str = ""

    def configure(self, mode: PTSLMode, host: str, port: int) -> ConnectionStatus:
        with self._lock:
            if self._adapter is not None:
                self._adapter.close()
                self._adapter = None
            self.mode = mode
            self.host = host
            self.port = port
            self._last_error = None
            self._notes = ""
            return self.status()

    def get_adapter(self) -> PTSLAdapter:
        with self._lock:
            if self._adapter is not None:
                return self._adapter
            if self.mode == "mock":
                self._adapter = MockPTSLAdapter(host=self.host, port=self.port)
                self._notes = "Using built-in Mock Pro Tools 2026.11 Simulator."
                self._last_error = None
                return self._adapter
            if self.mode == "live":
                self._adapter = LivePTSLAdapter(
                    host=self.host,
                    port=self.port,
                    company_name=settings.ptsl_company_name,
                    app_name=settings.ptsl_app_name,
                )
                self._notes = "Configured for live Pro Tools 2026.11 PTSL server."
                return self._adapter

            # Auto mode: attempt live connection once; fall back cleanly to mock simulator.
            live = LivePTSLAdapter(
                host=self.host,
                port=self.port,
                company_name=settings.ptsl_company_name,
                app_name=settings.ptsl_app_name,
            )
            if live.is_connected():
                self._adapter = live
                self._notes = "Connected to live Pro Tools 2026.11 PTSL server."
                self._last_error = None
            else:
                live.close()
                self._adapter = MockPTSLAdapter(host=self.host, port=self.port)
                self._notes = (
                    "Pro Tools PTSL not detected on "
                    f"{self.host}:{self.port}; running in Mock Simulator mode."
                )
                self._last_error = None
            return self._adapter

    def status(self) -> ConnectionStatus:
        adapter = self.get_adapter()
        connected = False
        ptsl_ver = ""
        err = self._last_error
        try:
            connected = adapter.is_connected()
            if connected:
                ptsl_ver = adapter.get_ptsl_version()
                session = adapter.get_session_info()
                err = None
            else:
                from pt_audio_assistant.models import SessionInfo

                session = SessionInfo()
                err = f"Unable to reach Pro Tools PTSL at {self.host}:{self.port}"
        except Exception as exc:
            from pt_audio_assistant.models import SessionInfo

            connected = False
            session = SessionInfo()
            err = str(exc)

        return ConnectionStatus(
            mode=self.mode,
            active_backend=adapter.backend_name,
            connected=connected,
            host=self.host,
            port=self.port,
            ptsl_version=ptsl_ver,
            session=session,
            error=err,
            notes=self._notes,
        )


ptsl_manager = PTSLManager()
