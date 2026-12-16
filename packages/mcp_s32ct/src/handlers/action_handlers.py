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

"""Component-local action handlers for the S32CT search-first surface.

Each handler corresponds to exactly one ``ActionExecutable`` declared under
``src/actions/``. Handlers are thin adapters: they unpack the validated
``params`` object and delegate to the untouched implementation helpers in
``nxp.mcp.s32ct.tools.launcher`` / ``inspect_mex`` / ``resource_lookup`` /
``validate`` / ``sanitize_mex``. No launcher plumbing lives here.

Handler signatures follow the shared dispatcher convention:

    async def handler(params: dict, session_manager: object | None = None)

The dispatcher inspects the handler arity and supplies ``session_manager``
(here an :class:`S32CTSessionManager`) when the handler accepts it. Parameter
validation against the contract-derived ``input_schema`` has already happened
by the time a handler runs, so handlers only implement the cross-field rules
that JSON Schema cannot express (for example the ``project_path`` /
``empty_config`` mutual exclusion enforced inside ``cli_impl``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from nxp.mcp.shared.action import ActionExecutionError, errors

from nxp.mcp.s32ct.client.rpc_client import RpcError
from nxp.mcp.s32ct.handlers import live_configure, live_routing, live_validate
from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME
from nxp.mcp.s32ct.session import SessionError
from nxp.mcp.s32ct.tools.launcher import (
    S32CTContext,
    _explicit_install_info,
    _resolve_platform_sdk_dir,
    cli_impl,
    discover_installs,
    generate_code_impl,
    get_version_impl,
    gtm_create_from_usecase_impl,
)
from nxp.mcp.s32ct.tools.sanitize_mex import sanitize_mex_impl
from nxp.mcp.s32ct.tools.validate import validate_impl

logger = logging.getLogger(MCP_SERVER_NAME)

# Protocol-facing error code sourced from the shared registry so one numeric
# value keeps exactly one meaning across the whole MCP layer. Required-parameter
# violations never reach a handler - the shared dispatcher rejects them against
# the contract-derived input_schema before dispatching - so handlers only need
# the forward-error code for runtime/precondition failures.
_HANDLER_ERROR_CODE = errors.FORWARD_ERROR



@dataclass(frozen=True)
class S32CTSessionManager:
    """Runtime state shared by every S32CT action handler.

    Wraps the :class:`S32CTContext` built once at server startup, which already
    carries the selected install, launcher binary, launcher ``.ini``, MCU data
    root, distribution label and default timeout. Passing it through the shared
    dispatcher keeps handlers free of module-level globals and makes the
    resolved install trivially substitutable in tests.

    ``session_registry`` is the optional port-keyed pool of headless
    ``-serverMode`` sessions (:class:`S32CTSessionRegistry`). The
    ``s32ct.server_*`` control handlers operate on it: a request naming a
    ``port`` is routed to (or creates) the session for that port, so several
    S32CT installations can be driven side by side. It is ``None`` only when the
    session layer was not constructed, in which case those handlers return a
    structured precondition error.
    """

    ctx: S32CTContext
    session_registry: Any = None

    @property
    def default_timeout_s(self) -> int:
        """Server-configured launcher timeout, in seconds."""

        return self.ctx.timeout_s


def _require_session(session_manager: Optional[S32CTSessionManager]) -> S32CTContext:
    """Return the active context or raise a structured precondition error."""

    if session_manager is None or session_manager.ctx is None:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "PRECONDITION_FAILED",
            error_details={
                "message": (
                    "S32CT runtime is not initialized. The server builds it at "
                    "startup from s32ct.settings; check the YAML configuration."
                ),
            },
        )
    return session_manager.ctx


# ---------------------------------------------------------------------------

# configure family - headless CLI edits / exports
# ---------------------------------------------------------------------------
#
# Every parameter accepted by ``cli_impl`` beyond the leading ``ctx``. The
# per-subsystem configure actions expose subsets of this list, but they all
# funnel through the same call, so forwarding by name keeps the handler free of
# a 50-argument signature that would have to be updated in two places.
_CLI_PARAM_NAMES: tuple[str, ...] = (
    "project_path", "empty_config", "mcu", "sdk_version", "config_name",
    "tool_name", "enable_tool",
    "apply_use_case", "set_values", "get_values",
    "import_c", "import_project", "sdk_path",
    "overwrite_with_sdk_sources",
    "migrate_to_toolchain_version", "migrate_to_highest_version",
    "custom_copyright", "output_path_overrides",
    "import_bin", "import_blob", "import_ab", "import_ddrc",
    "auto_align", "custom_pointers_addrs",
    "start_pointer_addr", "entry_pointer_addr",
    "raw_binary", "clock_config_data", "mini_paco_structure",
    "pre_defined_data", "boot_device_id", "ivt_start_addr",
    "update_filepaths", "ivt_filter", "include_marker",
    "include_serial_boot_header",
    "import_arxml", "import_json", "file_type", "default_containers",
    "validate",
    "export_kind", "output_dir",
    "data_dir", "extra_args",
    "s32ct_launcher", "launcher_ini", "timeout_s",
)


def _cli_kwargs(params: dict[str, Any]) -> dict[str, Any]:
    """Project ``params`` onto the keyword arguments ``cli_impl`` understands.

    Only keys the caller actually supplied are forwarded so ``cli_impl`` keeps
    applying its own defaults for everything else.
    """

    return {name: params[name] for name in _CLI_PARAM_NAMES if name in params}


def _run_configure(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager],
    tool: Optional[str],
) -> Any:
    """Shared body of every configure action.

    Clocks set_values / get_values run on the live session when they can.
    Otherwise the CLI runs, except that a non-GTM call whose only work is
    values is refused (the CLI ignores them), and ignored values are flagged
    on the CLI result.
    """

    ctx = _require_session(session_manager)
    live = live_configure.try_live_values(params, tool, session_manager)
    if live is not None:
        return live
    live_routing.record_execution_mode(live_routing.EXECUTION_MODE_CLI)
    live_configure.reject_cli_values_only(params, tool)
    kwargs = _cli_kwargs(params)
    if tool is not None:
        kwargs["tool_name"] = tool
    return live_configure.mark_ignored_values(cli_impl(ctx, **kwargs), params, tool)


async def configure_cli(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Run the generic headless CLI across any of the 9 S32CT tools."""

    return _run_configure(params, session_manager, params.get("tool_name"))


def _make_tool_scoped_cli_handler(tool_name: str):
    """Build a handler that pre-fills ``tool_name`` for one S32CT subsystem.

    The per-subsystem configure actions (pins, clocks, peripherals, dcd, ivt,
    efuse, quadspi, ffc) are identical to the generic cli action except that
    the tool is implied by the action name. An explicit ``tool_name`` in params
    still wins so an agent can deliberately cross-target if it needs to.
    """

    async def handler(
        params: dict[str, Any],
        session_manager: Optional[S32CTSessionManager] = None,
    ) -> Any:
        return _run_configure(
            params, session_manager, params.get("tool_name") or tool_name
        )

    handler.__name__ = f"configure_{tool_name.lower()}"
    handler.__doc__ = (
        f"Run the headless CLI scoped to the S32CT {tool_name} tool."
    )
    return handler


configure_pins = _make_tool_scoped_cli_handler("Pins")
configure_clocks = _make_tool_scoped_cli_handler("Clocks")
configure_peripherals = _make_tool_scoped_cli_handler("Peripherals")
configure_dcd = _make_tool_scoped_cli_handler("DCD")
configure_ivt = _make_tool_scoped_cli_handler("IVT")
configure_efuse = _make_tool_scoped_cli_handler("eFUSE")
configure_quadspi = _make_tool_scoped_cli_handler("QuadSPI")
configure_ffc = _make_tool_scoped_cli_handler("FFC")


# Tools whose sources the live session can export, and the method for each.
_LIVE_EXPORT_METHODS = {
    "Pins": "pins.exportCode",
    "Clocks": "clocks.exportCode",
    "Peripherals": "periph.exportCode",
}


def _generate_code_live(session: Any, params: dict[str, Any]) -> Optional[str]:
    """Try generate_code on the live session.

    Returns the result text, or None when this call must run on the CLI
    instead (unsupported option, missing .mex, or server mode unavailable).
    """

    tool = params.get("tool_name")
    method = _LIVE_EXPORT_METHODS.get(tool)
    # Only ExportSrc maps onto <tool>.exportCode. ExportAll / reports / MEX,
    # an SDK override or another launcher keep using the CLI.
    if (
        method is None
        or params.get("export_kind", "ExportAll") != "ExportSrc"
        or params.get("sdk_version")
        or params.get("s32ct_launcher")
        or params.get("launcher_ini")
    ):
        return None
    proj = Path(params["project_path"])
    if not proj.exists() or proj.suffix.lower() != ".mex":
        return None  # let the CLI path report the error in its usual words

    out = Path(params["output_dir"])
    # Recorded before the attempt so an error raised on this path (for example
    # CONFIRMATION_REQUIRED) is reported as jsonrpc_live. A fallback below
    # overwrites it with cli_headless.
    live_routing.record_execution_mode(live_routing.EXECUTION_MODE_JSONRPC)
    try:
        live_routing.open_project(
            session, str(proj), params.get("on_open_config", "ask")
        )
        # Created only once the project is open, so a call stopped for
        # confirmation leaves nothing behind on disk.
        out.mkdir(parents=True, exist_ok=True)
        live_routing.call_live(session, method, path=str(out))
    except live_routing.LiveUnavailable as exc:
        logger.info("generate_code: server mode unavailable (%s); using the CLI.", exc)
        return None
    except RpcError as exc:
        raise live_routing.map_rpc_error(exc) from exc
    except (SessionError, ConnectionError, OSError) as exc:
        logger.info("generate_code: session failed (%s); using the CLI.", exc)
        return None
    return f"Code generation succeeded for tool '{tool}' (ExportSrc -> {out})."


async def generate_code(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Generate driver sources for one tool from an existing ``.mex``.

    Runs on the live JSON-RPC session when one is reachable and the request is
    something the session can do; otherwise runs the CLI as before.
    """

    ctx = _require_session(session_manager)
    session = live_routing.reachable_session(session_manager)
    if session is not None:
        result = _generate_code_live(session, params)
        if result is not None:
            return result
    live_routing.record_execution_mode(live_routing.EXECUTION_MODE_CLI)
    result = generate_code_impl(
        ctx,
        project_path=params["project_path"],
        tool_name=params["tool_name"],
        output_dir=params["output_dir"],
        export_kind=params.get("export_kind", "ExportAll"),
        enable_if_disabled=params.get("enable_if_disabled", True),
        sdk_version=params.get("sdk_version"),
        s32ct_launcher=params.get("s32ct_launcher"),
        launcher_ini=params.get("launcher_ini"),
        timeout_s=params.get("timeout_s"),
    )
    _raise_if_cli_codegen_failed(result, params)
    return result


def _raise_if_cli_codegen_failed(result: Any, params: dict[str, Any]) -> None:
    """Turn a failed CLI code generation into an error, as on the live path.

    generate_code_impl reports failures as text. Returned as-is, that became
    success=true with "Code generation failed" in the result, which an agent
    can easily read as a success.
    """

    if not isinstance(result, str):
        return
    if result.startswith("Code generation timed out"):
        raise ActionExecutionError(
            errors.ACTION_TIMEOUT,
            "ACTION_TIMEOUT",
            error_details={
                "message": result,
                "source": live_routing.EXECUTION_MODE_CLI,
                "tool_name": params.get("tool_name"),
            },
            error_type=str(errors.ErrorType.TIMEOUT_ERROR),
            retryable=True,
        )
    if result.startswith("Code generation failed"):
        exit_code = None
        head = result.split("\n", 1)[0]
        if "(exit code " in head:
            try:
                exit_code = int(head.rsplit("(exit code ", 1)[1].split(")")[0])
            except ValueError:
                exit_code = None
        raise live_routing.execution_failed(
            head,
            source=live_routing.EXECUTION_MODE_CLI,
            tool_name=params.get("tool_name"),
            project_path=params.get("project_path"),
            exit_code=exit_code,
            launcher_output=result,
            hint=(
                "The launcher exited with an error. A common cause is a .mex "
                "this installation cannot open (its MCU / SDK is missing): "
                "check s32ct.env_installs, then run s32ct.validate on the "
                "project to see the problems."
            ),
        )


# ---------------------------------------------------------------------------
# GTM family
# ---------------------------------------------------------------------------


async def gtm_edit(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Edit an existing GTM configuration through the headless CLI."""

    ctx = _require_session(session_manager)
    kwargs = _cli_kwargs(params)
    kwargs["tool_name"] = "GTM"
    return cli_impl(ctx, **kwargs)


async def gtm_list_usecases(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """List the predefined GTM use-case templates available for an MCU.

    Read-only: resolves the MCU data package on disk and returns the bare
    use-case stems, matching the pre-action behavior. An MCU that has no
    use-case folder yields an empty list rather than an error, because "this
    MCU ships no GTM templates" is a valid answer.
    """

    ctx = _require_session(session_manager)
    mcu = params["mcu"]

    root = (
        Path(params["mcu_data_root"])
        if params.get("mcu_data_root")
        else ctx.mcu_data_root
    )
    mcu_dir = root / "processors" / mcu
    if not mcu_dir.exists():
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details={
                "message": f"MCU '{mcu}' not found under {root / 'processors'}.",
                "mcu": mcu,
                "searched": str(root / "processors"),
            },
        )

    sdk_dir = _resolve_platform_sdk_dir(mcu_dir, params.get("platform_sdk_dir"))
    usecase_dir = sdk_dir / "gtm" / "use_cases" / "use_cases_mexes"
    if not usecase_dir.exists():
        return []
    return sorted(p.stem for p in usecase_dir.glob("*.mex"))


async def gtm_create_from_usecase(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Bootstrap a new GTM configuration from a predefined use-case template."""

    ctx = _require_session(session_manager)
    return gtm_create_from_usecase_impl(
        ctx,
        mcu=params["mcu"],
        sdk_version=params["sdk_version"],
        usecase=params["usecase"],
        output_dir=params["output_dir"],
        mcu_data_root=params.get("mcu_data_root"),
        platform_sdk_dir=params.get("platform_sdk_dir"),
        usecase_mex_path=params.get("usecase_mex_path"),
        export_kind=params.get("export_kind", "ExportAll"),
        gtm_codegen=params.get("gtm_codegen", True),
        config_name=params.get("config_name"),
        s32ct_launcher=params.get("s32ct_launcher"),
        launcher_ini=params.get("launcher_ini"),
        timeout_s=params.get("timeout_s"),
    )


# ---------------------------------------------------------------------------
# inspect family - read-only .mex structural queries
# ---------------------------------------------------------------------------
#
# These never invoke the launcher; they parse the .mex in-process. Imported
# lazily inside the handlers so a syntax problem in the parsing helpers cannot
# prevent the action catalog from being built at import time.


def _read_project(project_path: str):
    """Load a ``.mex`` and surface a missing/incorrect path as NOT_FOUND."""

    from nxp.mcp.s32ct.tools.inspect_mex import _read

    try:
        return _read(project_path)
    except FileNotFoundError as exc:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details={
                "message": str(exc),
                "project_path": project_path,
            },
        ) from exc


def _inspect_envelope(kind: str, project_path: Path, result: Any) -> dict:
    """Wrap one inspect result in the historical response shape."""

    return {
        "kind": kind,
        "project_path": str(project_path),
        "result": result,
    }


async def inspect_summary(params: dict[str, Any]) -> Any:
    """Digest of instance / pin / clock counts for a ``.mex``."""

    from nxp.mcp.s32ct.tools.inspect_mex import _summary

    path, text = _read_project(params["project_path"])
    return _inspect_envelope("summary", path, _summary(path, text))


async def inspect_instances(params: dict[str, Any]) -> Any:
    """Every ``<instance>`` block with its name / type_id / mode / size."""

    from nxp.mcp.s32ct.tools.inspect_mex import _instances

    path, text = _read_project(params["project_path"])
    return _inspect_envelope("instances", path, _instances(text))


async def inspect_pins(params: dict[str, Any]) -> Any:
    """Every ``<pin>`` entry configured in the Pins tool."""

    from nxp.mcp.s32ct.tools.inspect_mex import _pins

    path, text = _read_project(params["project_path"])
    return _inspect_envelope("pins", path, _pins(text))


async def inspect_clock_points(params: dict[str, Any]) -> Any:
    """Every ``McuClockReferencePoint_*`` and the clock output it selects."""

    from nxp.mcp.s32ct.tools.inspect_mex import _clock_points

    path, text = _read_project(params["project_path"])
    return _inspect_envelope("clock_points", path, _clock_points(text))


async def inspect_clock_outputs(params: dict[str, Any]) -> Any:
    """Every ``<clock_output>`` with its computed frequency."""

    from nxp.mcp.s32ct.tools.inspect_mex import _clock_outputs, _clocks_block

    path, text = _read_project(params["project_path"])
    clocks = _clocks_block(text)
    result = _clock_outputs(clocks, params.get("name_filter")) if clocks else []
    return _inspect_envelope("clock_outputs", path, result)


async def inspect_clock_settings(params: dict[str, Any]) -> Any:
    """Every ``<setting>`` inside the Clocks tool block."""

    from nxp.mcp.s32ct.tools.inspect_mex import _clock_settings, _clocks_block

    path, text = _read_project(params["project_path"])
    clocks = _clocks_block(text)
    result = _clock_settings(clocks, params.get("name_filter")) if clocks else []
    return _inspect_envelope("clock_settings", path, result)


async def inspect_xrefs(params: dict[str, Any]) -> Any:
    """Cross-references of the form ``value="/Driver/..."`` in a ``.mex``."""

    from nxp.mcp.s32ct.tools.inspect_mex import _xrefs

    path, text = _read_project(params["project_path"])
    result = _xrefs(text, params.get("root_filter"))
    return _inspect_envelope("xrefs", path, result)


# ---------------------------------------------------------------------------
# lookup family - MCU-data-package allowed-value queries
# ---------------------------------------------------------------------------


def _resolve_mcu_data_root(
    ctx: S32CTContext, params: dict[str, Any]
) -> Path:
    """Return the caller-overridden or install-selected MCU data root.

    The two enumeration actions (lookup_mcus / lookup_sdks) work one level
    above a package, so they resolve the root directly instead of going
    through ``_resolve_package_dir`` (which also needs a ``package``).
    """

    override = params.get("mcu_data_root")
    return Path(override) if override else ctx.mcu_data_root


def _resolve_package_dir(
    ctx: S32CTContext, params: dict[str, Any]
) -> Path:
    """Resolve the per-package MCU data directory for a lookup action."""


    from nxp.mcp.s32ct.tools.resource_lookup import _package_dir

    try:
        return _package_dir(
            ctx,
            params["mcu"],
            params["package"],
            params.get("platform_sdk"),
            params.get("mcu_data_root"),
        )
    except Exception as exc:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details={
                "message": f"{type(exc).__name__}: {exc}",
                "mcu": params.get("mcu"),
                "package": params.get("package"),
            },
        ) from exc


def _lookup_envelope(kind: str, params: dict[str, Any], payload: Any, source: str) -> dict:
    """Wrap one lookup result in the historical response shape."""

    return {
        "kind": kind,
        "mcu": params.get("mcu"),
        "package": params.get("package"),
        "result": payload,
        "source": source,
    }


async def lookup_pin_signal(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Legal pins for one peripheral / signal pair on a given package."""

    from nxp.mcp.s32ct.tools.resource_lookup import _pin_signal

    ctx = _require_session(session_manager)
    pkg_dir = _resolve_package_dir(ctx, params)
    payload = _pin_signal(pkg_dir, params["peripheral"], params["signal"])
    return _lookup_envelope(
        "pin_signal", params, payload,
        str(pkg_dir / "signal_configuration.xml"),
    )


async def lookup_enum_values(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Legal values for a driver's dotted array path."""

    from nxp.mcp.s32ct.tools.resource_lookup import _enum_values

    ctx = _require_session(session_manager)
    pkg_dir = _resolve_package_dir(ctx, params)
    payload = _enum_values(pkg_dir, params["driver"], params["array_path"])
    return _lookup_envelope(
        "enum_values", params, payload, "; ".join(payload["sources"]),
    )


async def lookup_arrays(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Every dotted array path a driver exposes (discovery)."""

    from nxp.mcp.s32ct.tools.resource_lookup import _list_arrays

    ctx = _require_session(session_manager)
    pkg_dir = _resolve_package_dir(ctx, params)
    payload = _list_arrays(pkg_dir, params["driver"])
    source = "; ".join(
        {s for a in payload["detail"].values() for s in a["sources"]}
    )
    return _lookup_envelope("list_arrays", params, payload, source)


async def lookup_drivers(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Every driver that has a resource table on this package."""

    from nxp.mcp.s32ct.tools.resource_lookup import _list_drivers

    ctx = _require_session(session_manager)
    pkg_dir = _resolve_package_dir(ctx, params)
    payload = _list_drivers(pkg_dir)
    return _lookup_envelope(
        "list_drivers", params, payload, str(pkg_dir / "resource_tables"),
    )


async def lookup_mcus(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Every MCU that has a folder in the installed MCU data package.

    Discovery entry point above lookup_sdks / lookup_drivers: answers "which
    mcu values does this install support?" so the mcu argument required by the
    configure / gtm / lookup actions is discoverable rather than guessed.
    """

    from nxp.mcp.s32ct.tools.resource_lookup import _list_mcus

    ctx = _require_session(session_manager)
    root = _resolve_mcu_data_root(ctx, params)
    try:
        payload = _list_mcus(root)
    except Exception as exc:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details={
                "message": f"{type(exc).__name__}: {exc}",
                "mcu_data_root": str(root),
            },
        ) from exc
    return {
        "kind": "list_mcus",
        "result": payload,
        "source": str(root / "processors"),
    }


async def lookup_sdks(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Every ``PlatformSDK_*`` folder installed for one MCU.

    Follows lookup_mcus in the discovery chain: given an mcu, lists the
    platform SDK folders present so a caller can pick the platform_sdk /
    sdk_version to bind a new configuration to.
    """

    from nxp.mcp.s32ct.tools.resource_lookup import _list_sdks

    ctx = _require_session(session_manager)
    root = _resolve_mcu_data_root(ctx, params)
    mcu = params["mcu"]
    try:
        payload = _list_sdks(root, mcu)
    except Exception as exc:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details={
                "message": f"{type(exc).__name__}: {exc}",
                "mcu": mcu,
                "mcu_data_root": str(root),
            },
        ) from exc
    return {
        "kind": "list_sdks",
        "mcu": mcu,
        "result": payload,
        "source": str(root / "processors" / mcu),
    }


# ---------------------------------------------------------------------------
# validate / sanitize
# ---------------------------------------------------------------------------



async def validate(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Validate a ``.mex`` against the S32CT Problems View.

    Clocks, Peripherals or FFC alone run on the live session when one is
    reachable; everything else (Pins, the other tools, all tools at once,
    diff_against) runs on the CLI.
    """

    ctx = _require_session(session_manager)
    live = live_validate.try_live_validate(params, session_manager)
    if live is not None:
        return live
    live_routing.record_execution_mode(live_routing.EXECUTION_MODE_CLI)
    return validate_impl(
        ctx,
        project_path=params["project_path"],
        tool_name=params.get("tool_name"),
        sdk_version=params.get("sdk_version"),
        s32ct_launcher=params.get("s32ct_launcher"),
        launcher_ini=params.get("launcher_ini"),
        timeout_s=params.get("timeout_s"),
        stop_on_first_failure=params.get("stop_on_first_failure", False),
        explain=params.get("explain", False),
        diff_against=params.get("diff_against"),
        chain=params.get("chain", True),
        include_unsupported_tool_problems=params.get(
            "include_unsupported_tool_problems", False
        ),
    )


async def sanitize(params: dict[str, Any]) -> Any:
    """Sanitize dangling cross-references in a freshly-spliced ``.mex``."""

    return sanitize_mex_impl(
        project_path=params["project_path"],
        output_path=params.get("output_path"),
        canonical_clockref=params.get("canonical_clockref"),
        overwrite=params.get("overwrite", False),
    )


# ---------------------------------------------------------------------------
# env family - read-only environment / installation probes
# ---------------------------------------------------------------------------


async def env_status(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Snapshot of the active S32CT configuration, with existence flags."""

    ctx = _require_session(session_manager)
    return {
        "mcp_server": "s32ct",
        "distribution": ctx.distribution,
        "version": ctx.version_label,
        "selection_reason": ctx.selection_reason,
        "discovered_install_count": len(ctx.discovered_installs),
        "installation_path": str(ctx.install) if ctx.is_selected else "",
        "installation_path_exists": ctx.is_selected and ctx.install.exists(),
        "launcher": str(ctx.launcher) if ctx.is_selected else "",
        "launcher_exists": ctx.is_selected and ctx.launcher.exists(),
        "tools_ini": str(ctx.tools_ini) if ctx.is_selected else "",
        "tools_ini_exists": ctx.is_selected and ctx.tools_ini.exists(),
        "mcu_data_root": (
            str(ctx.mcu_data_root) if ctx.mcu_data_root.parts else ""
        ),
        "mcu_data_root_exists": (
            bool(ctx.mcu_data_root.parts) and ctx.mcu_data_root.exists()
        ),
        "documentation_path": (
            str(ctx.documentation_path) if str(ctx.documentation_path) else ""
        ),
        "documentation_path_exists": (
            ctx.documentation_path.exists()
            if str(ctx.documentation_path)
            else False
        ),
        "timeout_s": ctx.timeout_s,
    }


async def env_version(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Installed S32CT product name and version string."""

    ctx = _require_session(session_manager)
    return get_version_impl(
        ctx,
        params.get("installation_path"),
        params.get("s32ct_launcher"),
    )


async def env_installs(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Every S32CT install discovered on this host, plus the selected one.

    Rescans the filesystem on every call so the answer reflects what is
    installed *now*. The selected install still comes from startup state -
    changing it requires a server restart.
    """

    ctx = _require_session(session_manager)
    discovered = discover_installs()
    return {
        "selected": {
            "distribution": ctx.distribution,
            "version": ctx.version_label,
            "path": str(ctx.install),
            "launcher": str(ctx.launcher),
            "reason": ctx.selection_reason,
        },
        "discovered": [
            {
                "distribution": i.distribution,
                "version": i.version_label,
                "path": str(i.path),
                "launcher": str(i.launcher),
                "launcher_ini": str(i.launcher_ini),
                "mcu_data_root": str(i.mcu_data_root),
                "mcu_data_root_exists": i.mcu_data_root.exists(),
            }
            for i in discovered
        ],
    }


# ---------------------------------------------------------------------------
# server family - headless -serverMode session lifecycle
# ---------------------------------------------------------------------------
#
# These operate on the port-keyed session registry carried on the session
# manager. They are the explicit consent mechanism for the "ask" policy: the
# MCP never launches S32CT on its own, so server_start is how a user opts in.
#
# Routing is always by port, because the port is what a JSON-RPC caller
# addresses. Omit it to act on the configured default; name one to act on (or
# create) a session dedicated to that port. That is what lets several S32CT
# installations be driven at the same time.


def _require_registry(session_manager: Optional[S32CTSessionManager]):
    """Return the live-session registry, or raise a precondition error.

    The registry is absent only when the live-session layer was never
    constructed; surfacing that as PRECONDITION_FAILED tells the agent to fix
    configuration rather than retry.
    """

    _require_session(session_manager)
    assert session_manager is not None  # narrowed by _require_session
    registry = session_manager.session_registry
    if registry is None:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "PRECONDITION_FAILED",
            error_details={
                "message": (
                    "The S32CT live-session layer is not available. Check "
                    "s32ct.settings in the YAML, or use the headless-CLI "
                    "s32ct.* actions instead."
                ),
            },
        )
    if not registry.enabled:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "PRECONDITION_FAILED",
            error_details={
                "message": (
                    "server_mode is 'off': the live JSON-RPC surface is "
                    "disabled. Set s32ct.settings.server_mode to "
                    "'ask'/'managed'/'attach', or use the headless-CLI "
                    "s32ct.* actions instead."
                ),
                "server_mode": str(registry.mode),
            },
        )
    return registry


def _resolve_install_override(installation_path: str):
    """Resolve an ``installation_path`` to an install descriptor.

    Uses the same logic as the startup selection
    (:func:`_explicit_install_info`), so a desktop install root, an S32DS
    install root, and an S32DS ``eclipse`` subfolder are all accepted. A path
    that does not resolve raises a structured NOT_FOUND, because launching the
    wrong binary is far worse than refusing a typo.
    """

    info = _explicit_install_info(Path(installation_path))
    if info is None:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details={
                "message": (
                    "installation_path does not point at a usable S32 "
                    "Configuration Tools install. Expected a desktop install "
                    "root (e.g. C:/NXP/S32ConfigTools.2026.R1.9), an S32DS "
                    "install root (e.g. C:/NXP/S32DS.3.6.5), or an S32DS "
                    "eclipse subfolder. Use s32ct.env_installs to list the "
                    "installs discovered on this host."
                ),
                "installation_path": installation_path,
            },
        )
    return info


def _validate_preload_mex(preload_mex: str) -> Path:
    """Validate a ``-Load`` target before it reaches the launcher.

    An unreadable or non-``.mex`` path would otherwise only manifest as a
    readiness timeout minutes later, so check it here and fail fast with an
    actionable message - consistent with how every other file input in this
    package is handled.
    """

    path = Path(preload_mex)
    if not path.is_file() or path.suffix.lower() != ".mex":
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "NOT_FOUND",
            error_details={
                "message": (
                    "preload_mex must be an existing .mex configuration file."
                ),
                "preload_mex": str(path),
            },
        )
    return path


async def server_start(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Launch (or attach to) a headless S32CT ``-serverMode`` instance.

    This is the user's explicit "yes, start it" in the default ``ask`` policy:
    the MCP otherwise never spawns S32CT. Resolution for the requested port:

    * something already serving there -> attach to it (never launch a second);
    * a session of ours already ready  -> reuse it;
    * nothing there                    -> launch, bound to ``installation_path``
      when given, otherwise to the install selected at startup.

    On success every later live JSON-RPC action on that port is forwarded
    through this session.
    """

    from nxp.mcp.s32ct.session import ServerModeUnsupportedError, SessionError

    registry = _require_registry(session_manager)

    install = (
        _resolve_install_override(str(params["installation_path"]))
        if params.get("installation_path")
        else None
    )

    try:
        session = registry.get_or_create(params.get("port"), install=install)
    except ValueError as exc:
        # A live instance already owns this port under a different install.
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "PRECONDITION_FAILED",
            error_details={"message": str(exc)},
        ) from exc

    if params.get("preload_mex"):
        session.preload_mex = _validate_preload_mex(str(params["preload_mex"]))

    try:
        state = session.ensure_ready(allow_launch=True)
    except ServerModeUnsupportedError as exc:
        # The install launched but never served JSON-RPC: it does not support
        # -serverMode. Reported separately from a generic failure because the
        # remedy differs - pick another install, or use the headless CLI - and
        # retrying this one will never help. The process is already reaped.
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "SERVER_MODE_UNSUPPORTED",
            error_details={
                "message": str(exc),
                "server_mode_supported": False,
                "remediation": (
                    "Try another installation (s32ct.env_installs lists them) "
                    "or use the headless-CLI s32ct.* actions, which need no "
                    "live session."
                ),
                **session.status(),
            },
        ) from exc
    except SessionError as exc:
        raise ActionExecutionError(
            _HANDLER_ERROR_CODE,
            "EXECUTION_FAILED",
            error_details={"message": str(exc), **session.status()},
        ) from exc
    return {"started": True, "state": str(state), **session.status()}


async def server_status(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Report live-session health for one port, or for every known session.

    With ``port`` (or by default) it reports that single session. With
    ``all_ports=true`` it reports every session the MCP knows about, which is
    how an agent juggling several installs sees the whole picture in one call.
    Read-only: never launches and never stops anything.
    """

    registry = _require_registry(session_manager)

    if params.get("all_ports"):
        sessions = registry.sessions()
        return {
            "default_port": registry.default_port,
            "server_mode": str(registry.mode),
            "session_count": len(sessions),
            "sessions": [s.status() for s in sessions],
        }

    port = registry.resolve_port(params.get("port"))
    session = registry.existing(port)
    if session is None:
        # Nothing has used this port yet. That is a legitimate answer, not an
        # error - report it in the same shape so callers need no special case.
        return {
            "state": "stopped",
            "mode": str(registry.mode),
            "managed": False,
            "host": None,
            "port": port,
            "pid": None,
            "process_alive": False,
            "client_ready": False,
            "info": (
                f"No S32CT session has been created for port {port} in this "
                "MCP process. Call s32ct.server_start to launch or attach one."
            ),
        }
    return session.status()


async def server_stop(
    params: dict[str, Any],
    session_manager: Optional[S32CTSessionManager] = None,
) -> Any:
    """Gracefully stop MCP-managed session(s) via ``framework.exit``.

    Externally attached instances are left running (the MCP did not start
    them); only the client reference is dropped. A managed instance is asked to
    exit, then the port release and process exit are enforced so no orphan
    survives. ``all_ports=true`` stops every managed session - the clean way to
    tear down a multi-install experiment in one call.
    """

    registry = _require_registry(session_manager)

    if params.get("all_ports"):
        reports = registry.shutdown_all()
        return {"stopped_count": len(reports), "sessions": reports}

    port = registry.resolve_port(params.get("port"))
    session = registry.existing(port)
    if session is None:
        return {
            "was_managed": False,
            "method": "noop",
            "port": port,
            "info": f"No S32CT session exists for port {port}; nothing to stop.",
        }
    return {"port": port, **session.shutdown(save=params.get("save"))}
