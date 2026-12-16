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

"""Run launcher-backed s32ct.* actions over the live JSON-RPC session.

The s32ct.* actions used to start the S32CT launcher for every call. When a
-serverMode session is reachable, the actions that have a JSON-RPC equivalent
run on that session instead, which avoids the launcher startup cost. The
agent-facing contract does not change: same action names, same parameters,
same result format.

Rules:

* The live path is only used when a session is ALREADY reachable. Nothing is
  launched from here; in managed mode the startup warm-up brings the session
  up. Otherwise the action runs on the CLI exactly as before.
* The live path is only used when every parameter the caller gave can be
  honoured live. Anything else (another install, an SDK override, an export
  kind the session cannot produce) goes to the CLI.
* The session has one configuration open at a time. Loading the action's
  project_path replaces it, so if another configuration (or unsaved changes)
  is open, the call stops with CONFIRMATION_REQUIRED and the agent must ask
  the user, then retry with on_open_config='save' or 'replace'.
* JSON-RPC errors are mapped onto the shared error envelope. If server mode
  turns out to be unavailable (method missing on an older install, session
  lost), the action falls back to the CLI.
* A call that gets no answer within the session's call_timeout_s is NOT a
  fallback case: S32CT is still working on it, so starting the same action on
  the CLI would run it twice. It is reported as a non-retryable ACTION_TIMEOUT.
"""

from __future__ import annotations

import contextvars
import logging
from pathlib import Path
from typing import Any, Optional

from nxp.mcp.shared.action import ActionExecutionError, errors
from nxp.mcp.shared.action.synthesis import call_timeout_error

from nxp.mcp.s32ct.client.rpc_client import RpcError, RpcTimeoutError
from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME
from nxp.mcp.s32ct.session import ServerMode, SessionError

logger = logging.getLogger(MCP_SERVER_NAME)

EXECUTION_MODE_JSONRPC = "jsonrpc_live"
EXECUTION_MODE_CLI = "cli_headless"

ON_OPEN_CONFIG_CHOICES = ("ask", "save", "replace")

# JSON-RPC error codes that mean "server mode cannot do this here", so the CLI
# should run the action instead of reporting an error.
_FALLBACK_RPC_CODES = {errors.METHOD_NOT_FOUND}

# Per-call holder shared between execute_action and the handler. It carries
# the port the caller asked for (in) and the execution mode the handler used
# (out). A dict is stored rather than plain values because the dispatcher may
# run the handler in a child task, which gets a COPY of the context: the copy
# still points at the same dict, so both directions work.
_mode_holder: contextvars.ContextVar[Optional[dict[str, Any]]] = contextvars.ContextVar(
    "s32ct_execution_mode", default=None
)


class LiveUnavailable(Exception):
    """Server mode cannot serve this call; the CLI should run it instead."""


def begin_execution_tracking(port: Optional[int] = None) -> dict[str, Any]:
    """Start a call: remember the requested port, record the path taken.

    *port* is the execute_action ``port`` argument. Handlers only receive
    ``params``, so this is how the live path finds the session for that port
    instead of always using the default one.
    """

    holder: dict[str, Any] = {"port": port}
    _mode_holder.set(holder)
    return holder


def requested_port() -> Optional[int]:
    """The port the current call asked for, or None for the default."""

    holder = _mode_holder.get()
    return holder.get("port") if holder is not None else None


def record_execution_mode(mode: str) -> None:
    """Record the path the handler actually used (no-op if nobody tracks it)."""

    holder = _mode_holder.get()
    if holder is not None:
        holder["mode"] = mode


def reachable_session(session_manager: Any) -> Any:
    """Return the session serving the requested port right now, or None.

    Never launches. Uses the port the caller passed to execute_action, so a
    call aimed at another instance never runs on the default session.
    """

    registry = getattr(session_manager, "session_registry", None)
    if registry is None or registry.mode is ServerMode.OFF:
        return None
    session = registry.existing(requested_port())
    if session is None:
        return None
    try:
        return session if session.try_attach() else None
    except OSError:
        return None


def _confirmation_required(session: Any, target: Path, reason: str) -> ActionExecutionError:
    open_mex = session.open_mex
    return ActionExecutionError(
        errors.CONFIRMATION_REQUIRED,
        "CONFIRMATION_REQUIRED",
        error_details={
            "message": (
                f"The live S32CT session already has {reason}. Running this "
                f"action loads '{target}' into the session, which replaces it. "
                "Ask the user, then call again with on_open_config='save' "
                "(save the open configuration first) or "
                "on_open_config='replace' (discard it)."
            ),
            "open_mex": str(open_mex) if open_mex else "",
            "unsaved_changes": bool(session.has_unsaved_changes),
            "open_state_known": bool(session.open_state_known),
            "requested_mex": str(target),
            "options": ["save", "replace"],
        },
    )


def open_project(session: Any, project_path: str, on_open_config: str = "ask") -> None:
    """Make *project_path* the configuration open in the session.

    Asks first (CONFIRMATION_REQUIRED) when that would replace something:
    another .mex, unsaved changes, or a state the MCP cannot see (an instance
    it attached to but did not start).
    """

    if on_open_config not in ON_OPEN_CONFIG_CHOICES:
        raise ActionExecutionError(
            errors.INVALID_PARAMS,
            "INVALID_PARAMS",
            error_details={
                "message": (
                    f"on_open_config must be one of {list(ON_OPEN_CONFIG_CHOICES)}, "
                    f"got '{on_open_config}'."
                ),
            },
        )

    target = Path(project_path).resolve()
    known = session.open_state_known
    open_mex = session.open_mex
    unsaved = session.has_unsaved_changes

    if known and open_mex == target and not unsaved:
        return  # already open and clean, nothing to replace

    if not known:
        reason = "a configuration open that the MCP did not load (state unknown)"
    elif open_mex == target:
        reason = f"unsaved changes to '{target}'"
    elif open_mex is not None:
        reason = f"'{open_mex}' open" + (" with unsaved changes" if unsaved else "")
    elif unsaved:
        reason = "a new, never-saved configuration open"
    else:
        reason = ""

    if reason:
        if on_open_config == "ask":
            raise _confirmation_required(session, target, reason)
        if on_open_config == "save":
            if known and open_mex is None:
                raise ActionExecutionError(
                    errors.FORWARD_ERROR,
                    "PRECONDITION_FAILED",
                    error_details={
                        "message": (
                            "The open configuration has never been saved, so it "
                            "has no file to save to. Save it first with "
                            "framework.saveMex and a path, or use "
                            "on_open_config='replace'."
                        ),
                    },
                )
            session.call("framework.saveMex")

    session.call("framework.loadMex", path=str(target))


# Text S32CT puts in the message when it cannot open a configuration.
_LOAD_FAILURE_MARKER = "failed to load configuration"

LOAD_FAILED_HINT = (
    "The installation running this session cannot open the configuration "
    "(its MCU / SDK is missing from this install, or the file is damaged). "
    "Retrying will not help. Check s32ct.env_installs for an installation "
    "that has this MCU, and start a session on it with s32ct.server_start "
    "(installation_path=..., port=...)."
)


def execution_failed(
    message: str,
    *,
    source: str,
    load_failed: bool = False,
    **details: Any,
) -> ActionExecutionError:
    """The error both paths raise when S32CT ran but the operation failed.

    Not retryable: S32CT answered, and the same input fails the same way.
    *source* is the path that ran it (jsonrpc_live or cli_headless).
    """

    payload: dict[str, Any] = {"message": message, "source": source, **details}
    if load_failed:
        payload["load_failed"] = True
        payload["hint"] = LOAD_FAILED_HINT
    return ActionExecutionError(
        errors.FORWARD_ERROR,
        "EXECUTION_FAILED",
        error_details=payload,
        error_type=str(errors.ErrorType.TOOL_EXECUTION_ERROR),
        retryable=False,
    )


def map_rpc_error(exc: RpcError) -> ActionExecutionError:
    """Map a JSON-RPC error reported by S32CT onto the shared error envelope.

    S32CT's own code is kept under ``s32ct_rpc_code``, never as the MCP
    error code: S32CT reuses numbers that mean something else in the MCP
    registry (it reports a load failure as -32010, which is the MCP's
    CONFIRMATION_REQUIRED).
    """

    extra: dict[str, Any] = {"s32ct_rpc_code": exc.code}
    if exc.data is not None:
        extra["s32ct_data"] = exc.data
    if exc.code == errors.INVALID_PARAMS:
        return ActionExecutionError(
            errors.INVALID_PARAMS,
            "INVALID_PARAMS",
            error_details={"message": exc.message, **extra},
            error_type=str(errors.ErrorType.VALIDATION_ERROR),
            retryable=False,
        )
    return execution_failed(
        exc.message,
        source=EXECUTION_MODE_JSONRPC,
        load_failed=_LOAD_FAILURE_MARKER in (exc.message or "").lower(),
        **extra,
    )


def call_live(session: Any, method: str, **params: Any) -> Any:
    """Call *method* on the session, translating failures.

    Raises LiveUnavailable when the CLI should take over, or a mapped
    ActionExecutionError for a real error reported by S32CT. A per-call
    timeout is mapped to a non-retryable ACTION_TIMEOUT instead of
    LiveUnavailable: S32CT may still complete the call, so running the same
    action on the CLI as well would execute it twice.
    """

    try:
        return session.call(method, **params)
    except RpcTimeoutError as exc:
        # Must come before the OSError branch below (RpcTimeoutError is a
        # TimeoutError, hence an OSError).
        raise call_timeout_error(exc, method) from exc
    except RpcError as exc:
        if exc.code in _FALLBACK_RPC_CODES:
            raise LiveUnavailable(f"{method}: {exc.message}") from exc
        raise map_rpc_error(exc) from exc
    except (SessionError, ConnectionError, OSError) as exc:
        raise LiveUnavailable(f"{method}: {exc}") from exc


__all__ = [
    "EXECUTION_MODE_CLI",
    "EXECUTION_MODE_JSONRPC",
    "LiveUnavailable",
    "ON_OPEN_CONFIG_CHOICES",
    "LOAD_FAILED_HINT",
    "begin_execution_tracking",
    "call_live",
    "execution_failed",
    "map_rpc_error",
    "open_project",
    "reachable_session",
    "record_execution_mode",
    "requested_port",
]
