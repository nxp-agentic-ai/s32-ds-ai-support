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

"""s32ct.validate for Clocks, Peripherals and FFC over the live session.

clocks.listProblems, periph.listProblems and ffc.validate return the live
problem list in well under a second, against ~40 s for a launcher run. Pins
and the other tools have no live problem check, so they (and the default
all-tools call) stay on the CLI. The result has the same shape as the CLI
validate result: {valid, project_path, summary, tools: [...]}.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Optional

from nxp.mcp.s32ct.client.rpc_client import RpcError
from nxp.mcp.s32ct.handlers import live_routing
from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME
from nxp.mcp.s32ct.session import SessionError

logger = logging.getLogger(MCP_SERVER_NAME)

# The CLI counts SEVERE lines only, so warnings do not fail validation there.
# Ask the live view for the same level.
_MIN_LEVEL = "Error"

# Live problem check per tool: (method, params). ffc.validate has no minLevel
# parameter; it re-runs the FFC validation and reports errors only unless
# includeWarnings is set, which already matches what the CLI counts.
_LIVE_PROBLEM_METHODS: dict[str, tuple[str, dict[str, Any]]] = {
    "Clocks": ("clocks.listProblems", {"minLevel": _MIN_LEVEL}),
    "Peripherals": ("periph.listProblems", {"minLevel": _MIN_LEVEL}),
    "FFC": ("ffc.validate", {}),
}

# Options only the CLI can honour.
_CLI_ONLY = ("diff_against", "sdk_version", "s32ct_launcher", "launcher_ini")


def _render(problem: Any) -> str:
    """One problem as a line, whatever fields this S32CT version returns."""

    if not isinstance(problem, dict):
        return str(problem)
    message = next(
        (str(problem[k]) for k in ("message", "description", "text") if problem.get(k)),
        str(problem),
    )
    level = problem.get("level") or problem.get("severity")
    resource = problem.get("resource")
    line = f"{level}: {message}" if level else message
    return f"{line} [{resource}]" if resource else line


def try_live_validate(params: dict[str, Any], session_manager: Any) -> Optional[dict[str, Any]]:
    """Validate one Clocks / Peripherals / FFC project on the live session, or None."""

    tool = params.get("tool_name")
    live_check = _LIVE_PROBLEM_METHODS.get(tool)
    if live_check is None or any(params.get(key) for key in _CLI_ONLY):
        return None
    method, method_params = live_check
    proj = Path(params["project_path"])
    if not proj.is_file() or proj.suffix.lower() != ".mex":
        return None  # the CLI path reports a bad path in its usual shape
    session = live_routing.reachable_session(session_manager)
    if session is None:
        return None

    live_routing.record_execution_mode(live_routing.EXECUTION_MODE_JSONRPC)
    started = time.monotonic()
    try:
        live_routing.open_project(session, str(proj), params.get("on_open_config", "ask"))
        raw = live_routing.call_live(session, method, **method_params)
    except live_routing.LiveUnavailable as exc:
        logger.info("validate: server mode unavailable (%s); using the CLI.", exc)
        return None
    except RpcError as exc:
        raise live_routing.map_rpc_error(exc) from exc
    except (SessionError, ConnectionError, OSError) as exc:
        logger.info("validate: session failed (%s); using the CLI.", exc)
        return None

    problems = raw.get("problems", []) if isinstance(raw, dict) else list(raw or [])
    rendered = [_render(p) for p in problems]
    # ffc.validate also returns an explicit verdict; never report PASS when
    # the tool itself says the configuration is invalid.
    reported_invalid = isinstance(raw, dict) and raw.get("valid") is False
    valid = not rendered and not reported_invalid
    entry: dict[str, Any] = {
        "tool": tool,
        "valid": valid,
        "exit_code": 0,
        "timed_out": False,
        "real_problems_count": len(rendered),
        "real_problems": rendered,
        "duration_s": round(time.monotonic() - started, 3),
        "source": "live",
        "min_level": _MIN_LEVEL,
    }
    if params.get("explain"):
        from nxp.mcp.s32ct.tools.validate import _explain_problem

        entry["hints"] = [{"problem": p, "hints": _explain_problem(p)} for p in rendered]
    return {
        "valid": valid,
        "project_path": str(proj),
        "summary": f"{tool}=PASS" if valid else f"{tool}=FAIL({len(rendered)})",
        "tools": [entry],
    }


__all__ = ["try_live_validate"]
