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

import asyncio
from typing import Any, NoReturn

from nxp.mcp.s32debugger.server.s32debugger_session_manager import S32DebuggerSessionManager
from nxp.mcp.s32debugger.server.jsonrpc_socket import (
    send_jsonrpc,
    MIN_BRIDGE_PORT,
    MAX_BRIDGE_PORT,
)
from nxp.mcp.s32debugger.metadata.server import MCP_SERVER_NAME, MCP_SERVER_VERSION
from nxp.mcp.s32debugger.server import error_taxonomy
from nxp.mcp.shared.action import ActionExecutionError, errors

_HANDLER_ERROR_CODE = errors.FORWARD_ERROR


def _hinted(details: dict[str, Any], label: str, action_name: str | None = None) -> dict[str, Any]:
    """Return error details with an optional error-taxonomy hint (never raises).

    The hint is additive: existing keys are kept unchanged, an existing
    'taxonomy_hint' is never overwritten, and nothing is added when no taxonomy
    entry matches the error message. The input dict is never mutated; a new
    dict is returned when a hint is added.
    """
    if "taxonomy_hint" in details:
        return details
    hint = error_taxonomy.safe_hint(
        error_text=details.get("message"),
        error_label=label,
        action_name=action_name,
    )
    if hint is None:
        return details
    return {**details, "taxonomy_hint": hint}


# Minimum S32Debugger / S32 Debug Probe release this MCP server instance is
# validated against. Bump this constant when the server is re-validated against
# a newer debugger release.
_MIN_COMPATIBLE_DEBUGGER_VERSION = "3.6.11"


# Validate the port at the handler boundary so the caller gets a specific
# INVALID_PORT error instead of a generic BRIDGE_REQUEST_FAILED. The range is
# imported from jsonrpc_socket (single source of truth).
_MIN_BRIDGE_PORT = MIN_BRIDGE_PORT
_MAX_BRIDGE_PORT = MAX_BRIDGE_PORT


def _validate_port(port: int, context: str = "") -> None:
    if not _MIN_BRIDGE_PORT <= port <= _MAX_BRIDGE_PORT:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "INVALID_PORT",
            error_details=_hinted(
                {
                    "message": (
                        f"Bridge port {port} is out of valid range "
                        f"[{_MIN_BRIDGE_PORT}, {_MAX_BRIDGE_PORT}]"
                        f"{f': {context}' if context else ''}"
                    ),
                    "port": port,
                },
                "INVALID_PORT",
            ),
        )


def _require_session_manager(session_manager: S32DebuggerSessionManager | None) -> S32DebuggerSessionManager:
    if session_manager is None:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "MISSING_CONTEXT",
            error_details={"message": "Missing session manager."},
        )
    return session_manager


def _bridge_request_failed(
    message: str,
    method: str,
    port: int,
    action_name: str | None,
    *,
    extra: dict[str, Any] | None = None,
) -> ActionExecutionError:
    """Build the BRIDGE_REQUEST_FAILED error used by _jsonrpc_call.

    The details keep their established shape (message, method, port, then any
    extra keys) plus the optional taxonomy hint. The caller raises the result,
    so 'raise ... from exc' still records the original cause.
    """
    return ActionExecutionError(
        _HANDLER_ERROR_CODE,
        "BRIDGE_REQUEST_FAILED",
        error_details=_hinted(
            {"message": message, "method": method, "port": port, **(extra or {})},
            "BRIDGE_REQUEST_FAILED",
            action_name,
        ),
    )


def _jsonrpc_call(
    port: int,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 10.0,
    action_name: str | None = None,
) -> Any:
    """Send a JSON-RPC request to the bridge and apply the handler error policy.

    Blocking; in async contexts wrap with asyncio.to_thread. Returns the
    JSON-RPC 'result' on success, raises ActionExecutionError
    (BRIDGE_REQUEST_FAILED) on transport failures or JSON-RPC errors.
    action_name is only used to sharpen the optional taxonomy hint.
    """
    try:
        response = send_jsonrpc("127.0.0.1", port, method, params, timeout=timeout)
    except Exception as exc:
        raise _bridge_request_failed(
            f"JSON-RPC bridge request failed: {exc}", method, port, action_name
        ) from exc

    if not isinstance(response, dict):
        raise _bridge_request_failed(
            f"Unexpected JSON-RPC response type {type(response).__name__}", method, port, action_name
        )

    if "error" in response:
        error = response["error"]
        raise _bridge_request_failed(
            f"JSON-RPC error: {error}", method, port, action_name, extra={"jsonrpc_error": error}
        )

    # A legitimate 'result': null differs from a response missing the key.
    if "result" not in response:
        raise _bridge_request_failed(
            "JSON-RPC response missing 'result' field", method, port, action_name
        )

    result = response["result"]

    # The bridge returns a success envelope with ok=False when GDB could not run
    # the command (busy or target running). Surface it as a GDB_BUSY error.
    if isinstance(result, dict) and result.get("ok") is False:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "GDB_BUSY",
            error_details=_hinted(
                {
                    "message": result.get("error") or "GDB did not execute the command (busy or target running)",
                    "method": method,
                    "port": port,
                    "gdb_state": result.get("gdb_state"),
                },
                "GDB_BUSY",
                action_name,
            ),
        )

    return result


async def _resolve_bridge_port(
    session_manager: S32DebuggerSessionManager,
    gdb_client_id: str | None,
    port: int | None,
) -> int:
    if not gdb_client_id:
        if port is None:
            raise ActionExecutionError(
                _HANDLER_ERROR_CODE,
                "MISSING_REQUIRED_PARAM",
                error_details={
                    "message": "'gdb_client_id' is required for bridge interaction actions unless 'port' is provided explicitly",
                    "required_one_of": ["gdb_client_id", "port"],
                },
            )
        _validate_port(port, context="provided port")
        return port

    s32debugger = session_manager

    try:
        client = s32debugger._get_gdb_client(gdb_client_id)
    except ValueError as exc:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details=_hinted(
                {
                    "message": str(exc),
                    "gdb_client_id": gdb_client_id,
                },
                "NOT_FOUND",
            ),
        ) from exc

    s32debugger.active_gdb_client_id = client.session_id
    if not client.bridge_port:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "PRECONDITION_FAILED",
            error_details=_hinted(
                {
                    "message": f"No JSON-RPC bridge port is configured for GDB client {client.session_id}; no bridge server was started for this client",
                    "gdb_client_id": client.session_id,
                },
                "PRECONDITION_FAILED",
            ),
        )

    if port is not None and client.bridge_port != port:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "PORT_MISMATCH",
            error_details={
                "message": f"Bridge port mismatch for GDB client {client.session_id}: expected {client.bridge_port}, received {port}",
                "expected_port": client.bridge_port,
                "received_port": port,
                "gdb_client_id": client.session_id,
            },
        )

    _validate_port(client.bridge_port, context="bridge port from config")
    return client.bridge_port


def _require_ready_session_manager(session_manager: S32DebuggerSessionManager | None) -> S32DebuggerSessionManager:
    session_manager = _require_session_manager(session_manager)
    missing_path_message = session_manager.require_installation_path()
    if missing_path_message:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "PRECONDITION_FAILED",
            error_details=_hinted({"message": missing_path_message}, "PRECONDITION_FAILED"),
        )
    return session_manager


async def _bridge_call(
    session_manager: S32DebuggerSessionManager | None,
    gdb_client_id: str,
    method: str,
    params: dict[str, Any] | None = None,
    *,
    timeout: float = 30.0,
    action_name: str | None = None,
) -> dict[str, Any]:
    """Resolve the bridge port and dispatch a JSON-RPC call, returning the response envelope.

    Shared by the bridge-interaction control handlers so port resolution and
    the off-thread blocking call live in one place.
    """
    sm = _require_ready_session_manager(session_manager)
    port = await _resolve_bridge_port(sm, gdb_client_id, None)
    response = await asyncio.to_thread(
        _jsonrpc_call, port, method, params, timeout=timeout, action_name=action_name,
    )
    return {"port": port, "response": response}


_NO_CCS_BRIDGE_MESSAGE = "No resident CCS bridge is running; call control.start_ccs first"


def _raise_no_ccs_bridge(action_name: str) -> NoReturn:
    raise ActionExecutionError(
        _HANDLER_ERROR_CODE,
        "PRECONDITION_FAILED",
        error_details=_hinted({"message": _NO_CCS_BRIDGE_MESSAGE}, "PRECONDITION_FAILED", action_name),
    )


# ==========================================================================
# Active handlers (control)
# ==========================================================================

async def control_set_installation_path(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    session_manager = _require_session_manager(session_manager)
    return session_manager.set_installation_path(params["installation_path"])


async def control_start_gdb(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    return await s32debugger.start_gdb_client(
        gdb_client_id=params["gdb_client_id"],
        gdb_path=params["gdb_path"],
        config_file=params["config_file"],
    )


async def control_stop_gdb(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    return await s32debugger.stop_gdb(params.get("gdb_client_id"))


async def control_command(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    # Terminating commands must not go over the bridge: GDB would exit
    # mid-response and drop the socket (WinError 10054), surfacing as a spurious
    # BRIDGE_REQUEST_FAILED. Stop the process directly instead.
    exit_aliases = frozenset({"exit", "quit", "q"})
    if params["command"].strip().lower() in exit_aliases:
        sm = _require_ready_session_manager(session_manager)
        gdb_client_id = params["gdb_client_id"]
        message = await sm.stop_gdb(gdb_client_id)
        return {
            "stopped": True,
            "gdb_client_id": gdb_client_id,
            "message": message,
        }

    return await _bridge_call(
        session_manager,
        params["gdb_client_id"],
        "execute",
        {"command": params["command"]},
        action_name="control.command",
    )


async def control_interrupt(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    return await _bridge_call(
        session_manager, params["gdb_client_id"], "interrupt", action_name="control.interrupt",
    )


async def control_transcript(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    return await _bridge_call(
        session_manager, params["gdb_client_id"], "transcript", action_name="control.transcript",
    )


async def control_run_ccs_tcl(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    return await s32debugger.run_ccs_tcl_script(params["tcl_script_path"])


# --- Interactive CCS JSON-RPC bridge --------------------------------------

# Default bridge port for the resident CCS session. Chosen to avoid the GDB
# bridge default (8766) and CCS's own connection-server port (41475).
_DEFAULT_CCS_BRIDGE_PORT = 8768


async def control_start_ccs(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    port = params.get("port", _DEFAULT_CCS_BRIDGE_PORT)
    _validate_port(port, context="CCS bridge port")
    message = await s32debugger.start_ccs_bridge(port)
    status = s32debugger.get_ccs_bridge_status()
    if message.startswith("Error:") or not status.get("running"):
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "CCS_BRIDGE_START_FAILED",
            error_details=_hinted(
                {
                    "message": message,
                    "port": port,
                    **status,
                },
                "CCS_BRIDGE_START_FAILED",
                "control.start_ccs",
            ),
        )
    return {"message": message, **status}


async def control_ccs_command(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    command = params["command"]

    # Terminating commands must not go over the bridge: CCS would exit
    # mid-response and drop the socket. Stop the process directly instead.
    if command.strip().lower() in frozenset({"exit", "quit", "q"}):
        message = await s32debugger.stop_ccs_bridge()
        return {"stopped": True, "message": message}

    if not s32debugger.is_ccs_bridge_running():
        _raise_no_ccs_bridge("control.ccs_command")
    port = s32debugger.ccs_bridge_port
    _validate_port(port, context="CCS bridge port")
    response = await asyncio.to_thread(
        _jsonrpc_call, port, "execute", {"command": command}, timeout=30.0, action_name="control.ccs_command",
    )
    return {"port": port, "response": response}


async def control_ccs_transcript(_params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    if not s32debugger.is_ccs_bridge_running():
        _raise_no_ccs_bridge("control.ccs_transcript")
    port = s32debugger.ccs_bridge_port
    _validate_port(port, context="CCS bridge port")
    response = await asyncio.to_thread(
        _jsonrpc_call, port, "transcript", {}, timeout=10.0, action_name="control.ccs_transcript",
    )
    return {"port": port, "response": response}


async def control_stop_ccs(_params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    message = await s32debugger.stop_ccs_bridge()
    return {"message": message}


async def inspect_ccs_bridge(_params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    return s32debugger.get_ccs_bridge_status()


# ==========================================================================
# Active handlers (inspect)
# ==========================================================================

async def inspect_installation_path(_params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    session_manager = _require_session_manager(session_manager)
    return session_manager.describe_installation_state()


async def inspect_debug_processes(_params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    discovered = await s32debugger.discover_debug_processes()

    # Flag orphaned processes: found on the host but not tracked by any active
    # managed session, so the agent can adopt or stop them before starting one.
    has_running_processes = bool(
        (discovered.get("gdb_processes") or [])
        or discovered.get("gta_pid") is not None
        or discovered.get("ccs_pid") is not None
    )
    if has_running_processes and not s32debugger.is_active_session:
        gdb_count = len(discovered.get("gdb_processes") or [])
        discovered["orphaned_processes"] = True
        discovered["warning"] = (
            "Debug processes are already running on this host "
            f"(gdb_clients={gdb_count}, "
            f"gta_pid={discovered.get('gta_pid')}, "
            f"ccs_pid={discovered.get('ccs_pid')}), "
            "but this MCP server has no active managed debug session tracking them. "
            "These processes were likely started outside this session (e.g. a previous "
            "run or another agent). Review them and stop the stale processes before "
            "starting a new debug session to avoid conflicts."
        )
    else:
        discovered["orphaned_processes"] = False

    return discovered


async def inspect_gdb_client_status(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    return await s32debugger.get_gdb_client_status(params["gdb_client_id"])


async def inspect_gdb_server(_params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    return await s32debugger.get_gdb_server_status()


async def inspect_installed_gdbs(_params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    return s32debugger.list_installed_gdbs()


# Upper bound on the validation problems returned in a TAXONOMY_UNAVAILABLE
# error, so a badly broken taxonomy file cannot flood the response.
_MAX_TAXONOMY_PROBLEMS = 20


async def inspect_diagnose_error(
    params: dict[str, Any] | None,
    session_manager: S32DebuggerSessionManager | None = None,
) -> Any:
    """Classify an error against the packaged taxonomy and suggest recovery steps.

    Read-only and advisory. It needs neither a session manager nor an
    installation path, so it also works when the server is not configured
    (ENV-01). The active GDB client, when one exists, fills the
    {gdb_client_id} placeholder in the suggested steps.
    """
    # Dispatch always passes a dict; None is accepted for direct calls.
    effective_params: dict[str, Any] = params or {}
    default_client = getattr(session_manager, "active_gdb_client_id", None) if session_manager else None
    try:
        taxonomy = error_taxonomy.load_taxonomy()
    except error_taxonomy.TaxonomyError as exc:
        problems = list(exc.problems)
        details: dict[str, Any] = {
            "message": "The packaged S32Debugger error taxonomy failed validation.",
            "problems": problems[:_MAX_TAXONOMY_PROBLEMS],
        }
        if len(problems) > _MAX_TAXONOMY_PROBLEMS:
            details["problems_truncated"] = True
            details["total_problems"] = len(problems)
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "TAXONOMY_UNAVAILABLE",
            error_details=details,
        ) from exc
    try:
        return taxonomy.diagnose(effective_params, default_gdb_client_id=default_client)
    except error_taxonomy.UnknownTaxonomyKeyError as exc:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details={
                "message": str(exc),
                "error_id": exc.key,
                "close_matches": exc.close_matches,
            },
        ) from exc
    except error_taxonomy.TaxonomyQueryError as exc:
        raise ActionExecutionError(
            errors.INVALID_PARAMS,
            errors.ErrorLabel.INVALID_PARAMS,
            error_details={"message": str(exc)},
        ) from exc


async def inspect_compatible_version(_params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    """Return static version/compatibility information for this MCP server.

    This handler intentionally performs no I/O and never fails: it reports the
    current MCP server identity/version together with the minimum S32Debugger
    release this MCP instance is validated against. The ``compatibility`` string
    is composed from the live constants so the machine-readable fields and the
    human-readable message can never drift apart.
    """
    return {
        "mcp_server_name": MCP_SERVER_NAME,
        "mcp_server_version": MCP_SERVER_VERSION,
        "min_compatible_debugger_version": _MIN_COMPATIBLE_DEBUGGER_VERSION,
        "compatibility": (
            f"This instance of the S32Debugger MCP server (version "
            f"{MCP_SERVER_VERSION}) is only guaranteed to work correctly with "
            f"S32Debugger "
            f"{_MIN_COMPATIBLE_DEBUGGER_VERSION} version or higher. Debugger releases "
            f"older than {_MIN_COMPATIBLE_DEBUGGER_VERSION} are not supported "
            f"and may fail or behave unexpectedly."
        ),
    }


# ==========================================================================
# Active handlers (generate)
# ==========================================================================

async def generate_gdb_config_file(params: dict[str, Any], session_manager: S32DebuggerSessionManager | None = None) -> Any:
    s32debugger = _require_ready_session_manager(session_manager)
    return await s32debugger.generate_config_from_template(
        soc_family=params["soc_family"],
        script_type=params["script_type"],
        template_name=params["template_name"],
        output_name=params.get("output_name"),
        bridge_port=params["port"],
        overwrite=params.get("overwrite", False),
        PROBE_IP=params.get("probe_ip"),
        SOC_NAME=params.get("soc_name"),
        CORE_NAME=params.get("core_name"),
        CORE_ID=params.get("core_id"),
        CLUSTER_ID=params.get("cluster_id"),
        LOCKSTEP=params.get("lockstep"),
        JTAG_SPEED=params.get("jtag_speed"),
        GDB_SERVER_PORT=params.get("gdb_server_port"),
        CCS_IP=params.get("ccs_ip"),
        CCS_PORT=params.get("ccs_port"),
        IS_LOGGING_ENABLED=params.get("is_logging_enabled"),
        FILE_DEBUG=params.get("file_debug"),
        INIT_SCRIPT=params.get("init_script"),
        SECURE_TYPE=params.get("secure_type"),
        SECURE_KEY=params.get("secure_key"),
        LIFECYCLE=params.get("lifecycle"),
        RESET_TYPE=params.get("reset_type"),
        RESET_DELAY=params.get("reset_delay"),
        REMOTE_TIMEOUT=params.get("remote_timeout"),
        GDB_TIMEOUT=params.get("gdb_timeout"),
        RESULTEXCEPTION=params.get("resultexception"),
        NON_STOP_MODE=params.get("non_stop_mode"),
    )
