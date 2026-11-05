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

"""set_values / get_values for the s32ct.configure_* actions.

The headless launcher honours -SetValue / -GetValue only together with
-HeadlessTool GTM. For every other tool it ignores them and still exits 0,
so a write is silently dropped and a read returns nothing. This module:

* runs the values of a Clocks call on the live session (clocks.setSetting /
  clocks.getSetting) when a session is reachable and the call asks for
  nothing else the session cannot do;
* refuses a values-only call that would reach the CLI for a non-GTM tool,
  naming the live methods to use instead;
* flags a CLI result whose values were ignored, so it no longer reads as a
  successful read or write.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

from nxp.mcp.shared.action import ActionExecutionError, errors

from nxp.mcp.s32ct.client.rpc_client import RpcError
from nxp.mcp.s32ct.handlers import live_routing
from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME
from nxp.mcp.s32ct.session import SessionError

logger = logging.getLogger(MCP_SERVER_NAME)

# The only tool for which the CLI applies -SetValue / -GetValue.
CLI_VALUES_TOOL = "GTM"

# Parameters a live Clocks values call can honour. Anything else goes to the CLI.
_LIVE_KEYS = frozenset({
    "project_path", "tool_name", "set_values", "get_values",
    "on_open_config", "timeout_s",
})

# Parameters that do no work by themselves. A non-GTM CLI call made only of
# these plus values would do nothing, so it is refused instead.
_PASSIVE_KEYS = frozenset({
    "project_path", "empty_config", "mcu", "sdk_version", "config_name",
    "tool_name", "enable_tool", "set_values", "get_values", "on_open_config",
    "data_dir", "s32ct_launcher", "launcher_ini", "timeout_s",
})

# Live methods that read / write values for each tool.
_LIVE_ALTERNATIVES = {
    "Pins": "pins.getPinProperties / pins.setPinProperty",
    "Clocks": "clocks.getSetting / clocks.setSetting",
    "Peripherals": "periph.getSetting / periph.setSetting",
}

_ABSENT = (None, False, "", [], {})


def _supplied(params: dict[str, Any]) -> set[str]:
    """Keys the caller actually set (schema defaults like False do not count)."""

    return {key for key, value in params.items() if value not in _ABSENT}


def _has_values(params: dict[str, Any]) -> bool:
    return bool(params.get("set_values")) or bool(params.get("get_values"))


def _parse_assignments(items: list[Any]) -> list[tuple[str, str]]:
    pairs = []
    for item in items:
        key, sep, value = str(item).partition("=")
        if not sep or not key.strip():
            raise ActionExecutionError(
                errors.INVALID_PARAMS,
                "INVALID_PARAMS",
                error_details={
                    "message": (
                        "set_values entries must look like "
                        f"'<setting-id>=<value>', got '{item}'."
                    ),
                },
            )
        pairs.append((key.strip(), value.strip()))
    return pairs


def _session_lost(exc: Exception, applied: list[dict]) -> ActionExecutionError:
    return ActionExecutionError(
        errors.FORWARD_ERROR,
        "EXECUTION_FAILED",
        error_details={
            "message": f"The live S32CT session was lost: {exc}",
            "applied": applied,
        },
        error_type=str(errors.ErrorType.DEPENDENCY_ERROR),
        retryable=True,
    )


def try_live_values(
    params: dict[str, Any], tool: Optional[str], session_manager: Any
) -> Optional[dict[str, Any]]:
    """Run a Clocks values call on the live session, or return None.

    None means the call is not eligible (another tool, another option, no
    reachable session) and must go to the CLI path.
    """

    if tool != "Clocks" or not _has_values(params):
        return None
    if _supplied(params) - _LIVE_KEYS:
        return None
    proj = params.get("project_path")
    if not proj or not Path(proj).is_file() or Path(proj).suffix.lower() != ".mex":
        return None
    session = live_routing.reachable_session(session_manager)
    if session is None:
        return None

    # Validate everything before the session is touched.
    sets = _parse_assignments(list(params.get("set_values") or []))
    gets = [str(item) for item in (params.get("get_values") or [])]

    live_routing.record_execution_mode(live_routing.EXECUTION_MODE_JSONRPC)
    try:
        live_routing.open_project(session, str(proj), params.get("on_open_config", "ask"))
    except RpcError as exc:
        raise live_routing.map_rpc_error(exc) from exc
    except (SessionError, ConnectionError, OSError) as exc:
        logger.info("configure values: session unavailable (%s); using the CLI path.", exc)
        return None

    applied: list[dict[str, str]] = []
    for key, value in sets:
        try:
            result = session.call("clocks.setSetting", id=key, value=value)
        except RpcError as exc:
            err = live_routing.map_rpc_error(exc)
            err.error_details.update({
                "failed_setting": key,
                "applied": applied,
                "note": (
                    "Settings listed under 'applied' were written before the "
                    "failure and remain unsaved in the live session."
                ),
            })
            raise err from exc
        except (SessionError, ConnectionError, OSError) as exc:
            raise _session_lost(exc, applied) from exc
        new_value = result.get("value", value) if isinstance(result, dict) else value
        applied.append({"id": key, "value": str(new_value)})

    values: dict[str, str] = {}
    unread: dict[str, str] = {}
    for key in gets:
        try:
            result = session.call("clocks.getSetting", id=key)
        except RpcError as exc:
            unread[key] = exc.message
            continue
        except (SessionError, ConnectionError, OSError) as exc:
            raise _session_lost(exc, applied) from exc
        value = result.get("value") if isinstance(result, dict) else result
        if value is None:
            unread[key] = "S32CT returned no value"
        else:
            values[key] = str(value)

    summary = f"Live session: {len(applied)} value(s) set, {len(values)}/{len(gets)} read"
    if unread:
        summary += f"; not read: {', '.join(unread)}"
    if applied:
        summary += (
            ". Changes are unsaved in the session; call framework.saveMex to "
            "write them to the .mex"
        )
    return {
        "values": values,
        "unread": unread,
        "applied": applied,
        "saved": False,
        "summary": summary + ".",
    }


def reject_cli_values_only(params: dict[str, Any], tool: Optional[str]) -> None:
    """Refuse a values-only Pins / Clocks / Peripherals call on the CLI.

    Limited to the tools that have live alternatives. For the other non-GTM
    tools the documentation says -SetValue is GTM-only, but the IVT skill
    relies on it for IVT, so those calls still run and only get a warning.
    """

    if tool not in _LIVE_ALTERNATIVES or not _has_values(params):
        return
    if _supplied(params) - _PASSIVE_KEYS:
        return  # other work for the CLI; mark_ignored_values flags the values
    name = tool or "this tool"
    message = (
        "The headless CLI applies set_values / get_values only for the GTM "
        f"tool. For {name} it ignores them, so this call would do nothing."
    )
    if tool == "Clocks":
        message += (
            " Start a live session (s32ct.server_start) and retry: Clocks "
            "values then run over JSON-RPC."
        )
    elif tool in _LIVE_ALTERNATIVES:
        message += f" Use {_LIVE_ALTERNATIVES[tool]} on a live session instead."
    raise ActionExecutionError(
        errors.FORWARD_ERROR,
        "PRECONDITION_FAILED",
        error_details={"message": message, "tool_name": tool},
    )


def mark_ignored_values(result: Any, params: dict[str, Any], tool: Optional[str]) -> Any:
    """Flag a CLI result whose set_values / get_values were ignored."""

    if tool == CLI_VALUES_TOOL or not _has_values(params):
        return result
    if tool in _LIVE_ALTERNATIVES:
        warning = (
            "set_values / get_values were ignored: the headless CLI applies "
            f"them only for the GTM tool, not {tool}. Use "
            f"{_LIVE_ALTERNATIVES[tool]} on a live session."
        )
    else:
        warning = (
            "set_values / get_values are documented for the GTM tool only; "
            f"check that they took effect for {tool or 'this tool'} (inspect "
            "the exported .mex)."
        )
    if isinstance(result, dict):
        result = dict(result)
        result["warnings"] = [*result.get("warnings", []), warning]
        if tool in _LIVE_ALTERNATIVES:
            result["values_ignored"] = True
            if isinstance(result.get("summary"), str):
                result["summary"] += " (values ignored: GTM only)"
        return result
    if isinstance(result, str):
        return f"{result}\nWarning: {warning}"
    return result


__all__ = [
    "CLI_VALUES_TOOL",
    "mark_ignored_values",
    "reject_cli_values_only",
    "try_live_values",
]
