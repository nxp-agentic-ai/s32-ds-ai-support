# Copyright 2026 NXP
#
# NXP Proprietary. This software is owned or controlled by NXP and may
# only be used strictly in accordance with the applicable license terms.
# By expressly accepting such terms or by downloading, installing,
# activating and/or otherwise using the software, you are agreeing that
# you have read, and that you agree to comply with and are bound by,
# such license terms.  If you do not agree to be bound by the applicable
# license terms, then you may not retain, install, activate or otherwise
# use the software.

"""Headless S32CT server-mode session lifecycle management."""

from .registry import S32CTSessionRegistry
from .server_session import (
    ServerMode,
    ServerModeUnsupportedError,
    SessionClientProxy,
    SessionState,
    S32CTServerSession,
    SessionError,
)
from .surface_cache import SURFACE_CACHE_VERSION, SurfaceCache, surface_cache_dir

__all__ = [
    "ServerMode",
    "ServerModeUnsupportedError",
    "SessionClientProxy",
    "SessionState",
    "S32CTServerSession",
    "S32CTSessionRegistry",
    "SessionError",
    "SURFACE_CACHE_VERSION",
    "SurfaceCache",
    "surface_cache_dir",
]
