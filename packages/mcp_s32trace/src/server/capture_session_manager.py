"""Tracks whether a trace capture is currently armed/active for this server.

S32Trace capture control (tc2.config -c / -d) is a stateless CLI invocation
against the live target -- there is no long-running managed process to track
(unlike S32Debugger's GTA/GDB). This session manager therefore just records
the last-known capture state (config path, timestamps) so
capture.status can report it and so repeated stop_capture calls are safe.
"""
from __future__ import annotations

import os
import time
from typing import Any



class S32TraceCaptureSessionManager:
    """Minimal in-memory capture state tracker for one MCP server process."""

    def __init__(self, installation_path: str | None = None) -> None:
        self.installation_path: str | None = installation_path
        self.active: bool = False
        self.config_path: str | None = None
        self.started_at: float | None = None
        self.stopped_at: float | None = None
        self.last_error: str | None = None

    @property
    def windows(self) -> bool:
        return os.name == "nt"

    def require_installation_path(self) -> str:
        if not self.installation_path:
            raise ValueError(
                "No S32DS installation path available for capture control. "
                "Either pass 's32ds_installation_path' as a parameter or set "
                "'installation_path' in configs/s32trace.standalone.yaml."
            )
        return self.installation_path

    def mark_started(self, config_path: str) -> None:
        self.active = True
        self.config_path = config_path
        self.started_at = time.time()
        self.stopped_at = None
        self.last_error = None

    def mark_stopped(self) -> None:
        self.active = False
        self.stopped_at = time.time()

    def mark_error(self, message: str) -> None:
        self.last_error = message

    def describe(self) -> dict[str, Any]:
        return {
            "active": self.active,
            "config_path": self.config_path,
            "started_at": self.started_at,
            "stopped_at": self.stopped_at,
            "last_error": self.last_error,
            "installation_path": self.installation_path,
        }


# Module-level singleton: capture state is process-wide, not per-call, so a
# single tracker is shared across all capture.* action invocations within
# one running MCP server instance (mirrors the TRACE_SESSION_CACHE pattern
# used by the analysis subsystem).
CAPTURE_STATE = S32TraceCaptureSessionManager()


