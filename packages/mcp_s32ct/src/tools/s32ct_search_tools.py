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

"""S32CT public MCP surface: ``search_actions`` + ``execute_action``.

These two tools expose a HYBRID action catalog assembled on demand for every
tool call:

* LIVE JSON-RPC actions discovered from a running S32 Configuration Tools
  instance via ``rpc.discover`` at ``http://<host>:<port>/jsonrpc`` (default
  port 11001, configurable through ``settings.jsonrpc_port``). When the instance
  is reachable these are the RECOMMENDED surface: they act on the
  live, already-open configuration and are dotted subsystem methods such as
  ``framework.loadMex``, ``pins.routePinSignal``, ``clocks.setSetting``,
  ``periph.setSetting``.

* HEADLESS-CLI actions baked into this package (``s32ct.configure_*``,
  ``s32ct.generate_code``, ``s32ct.validate``, ``s32ct.inspect_*``,
  ``s32ct.lookup_*``, ``s32ct.gtm_*``, ``s32ct.sanitize``, ``s32ct.env_*``).
  These remain available as a FALLBACK for older S32CT installs that do not
  serve JSON-RPC, and for read-only/offline operations that never needed a
  running instance (inspect / lookup / env / sanitize parse files on disk).

Both tools are registered unconditionally, even when no S32 Configuration Tools
installation is resolvable and no live instance is reachable: the read-only
``s32ct.env_*`` actions are the documented way to diagnose exactly that
situation, so they must stay reachable.

A per-call ``port`` argument repoints discovery at a non-default JSON-RPC port
so an agent can target a specific instance among several running side by side.
"""

import atexit
import logging
import threading
from typing import Any, Optional


from nxp.mcp.shared import execute_action, record_current_span_payload_sizes, search_actions

from nxp.mcp.s32ct.actions.rpc_dynamic import (
    EXECUTION_MODE_CLI,
    EXECUTION_MODE_JSONRPC,
    build_action_catalog,
    execution_mode_for,
)

from nxp.mcp.s32ct.handlers import live_routing
from nxp.mcp.s32ct.handlers.action_handlers import S32CTSessionManager
from nxp.mcp.s32ct.impl.result_normalization import (
    normalize_s32ct_execution_result,
)
from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME
from nxp.mcp.s32ct.session import ServerMode, S32CTSessionRegistry
from nxp.mcp.s32ct.tools.launcher import S32CTContext

logger = logging.getLogger(MCP_SERVER_NAME)


DEFAULT_SEARCH_RESULTS = 5

SEARCH_ACTIONS_DESCRIPTION = (
    "Search standardized S32 Configuration Tools (S32CT) actions by name and "
    "description. Use this first to discover the right action for a task, then "
    "call execute_action with the name and an input_schema-conforming params "
    "object. Use limit to control how many matches are returned. Optionally "
    "provide strategy='bm25' (default, natural-language relevance) or "
    "strategy='regex' (exact / pattern lookup). "
    "\n\n"
    "The catalog is HYBRID. When a running S32CT instance is reachable over "
    "JSON-RPC (default http://127.0.0.1:11001/jsonrpc; configurable port), its "
    "live methods are discovered dynamically and are the RECOMMENDED surface - "
    "they operate on the live open configuration (e.g. framework.loadMex, "
    "framework.saveMex, pins.routePinSignal, clocks.setSetting, "
    "periph.setSetting, periph.exportCode, ffc.createCohort, "
    "ffc.allocateResources, ffc.exportConfiguration). Prefer these live "
    "JSON-RPC methods when they are present. The headless-CLI actions "
    "(s32ct.configure_*, "
    "s32ct.generate_code, s32ct.validate, ...) are a FALLBACK used when no live "
    "instance is reachable or for read-only/offline queries (s32ct.inspect_*, "
    "s32ct.lookup_*, s32ct.env_*, s32ct.sanitize) that parse files on disk. "
    "\n\n"
    "Optionally provide 'port' to point discovery at a non-default S32CT "
    "JSON-RPC port (useful when multiple instances run side by side); the "
    "catalog is rebuilt on each call, so live methods appear as soon as an "
    "instance comes up. If the response 'jsonrpc_available' is false, no live "
    "instance answered and only the CLI fallback actions are available."
    "\n\n"
    "EVERY returned action carries an explicit 'execution_mode' field telling "
    "you how it runs: 'jsonrpc_live' means it is forwarded to the running S32CT "
    "session over JSON-RPC (requires a live instance; PREFERRED), while "
    "'cli_headless' means this MCP server spawns the S32CT headless launcher or "
    "parses files on disk (no live session needed; FALLBACK). The same "
    "distinction is repeated as a '[LIVE JSON-RPC ...]' / '[HEADLESS CLI ...]' "
    "prefix on the description and as an 'Execution mode: ...' workflow hint. "
    "When both a live and a CLI action could do the job, choose the "
    "'jsonrpc_live' one."
    "\n\n"
    "IMPORTANT - the JSON-RPC surface of an installation is CACHED ON DISK, so "
    "the jsonrpc_live actions are listed and searchable even when nothing is "
    "running (including right after an MCP restart). Being listed therefore "
    "does NOT mean one can be executed. Always read 'live_surface_state' on the "
    "response before calling a jsonrpc_live action: 'reachable' = an instance "
    "answered, run it now; 'recovering' = the session restarts itself on the "
    "next call, so expect one slow call; 'cached_offline' = the names and "
    "schemas come from the cache and NO instance is running, so start one with "
    "execute_action('s32ct.server_start') first; 'unavailable' = no live "
    "surface at all. The boolean 'live_instance_required' says the same thing "
    "in one field. The s32ct.* headless-CLI actions never need an instance."
)




EXECUTE_ACTION_DESCRIPTION = (
    "Execute a standardized S32 Configuration Tools action. Provide the fully "
    "qualified action name from search_actions and a params object matching the "
    "returned input_schema. "
    "\n\n"
    "Two action families exist: live JSON-RPC methods forwarded to a running "
    "S32CT instance (dotted names such as framework.loadMex, "
    "pins.routePinSignal, clocks.setSetting, ffc.allocateResources - PREFERRED "
    "when available), and "
    "headless-CLI fallback actions served by this MCP server (s32ct.configure_*, "
    "s32ct.generate_code, s32ct.validate, s32ct.inspect_*, s32ct.lookup_*, "
    "s32ct.gtm_*, s32ct.sanitize, s32ct.env_*). Params are validated against the "
    "schema before anything runs. Optionally provide 'port' to target a "
    "non-default S32CT JSON-RPC instance. A live JSON-RPC call fails with a "
    "retryable dependency error if the instance is not reachable; fall back to "
    "the corresponding s32ct.* CLI action in that case."
)


def _warm_up_managed_session(registry: S32CTSessionRegistry) -> None:
    """Start the managed session in the background at server startup.

    A cold headless S32CT launch takes the better part of a minute. If that
    cost is paid inside the first tool call it can exceed the MCP client's
    request timeout, so the call fails even though the launch itself succeeds
    (the next call then works, which makes the failure look random).

    ``managed`` mode is the unattended / CI policy that already consents to
    launching, so the instance is brought up here instead - off the request
    path, while the agent is still being told what tools exist. By the time a
    live action is actually invoked the session is normally ready, and the
    first call is fast.

    Never raises and never blocks startup: it runs on a daemon thread and a
    failure only means the usual on-demand launch happens later.
    """

    def _warm() -> None:
        try:
            if registry.live_session() is not None:
                logger.info("Managed S32CT session is ready (warm-up complete).")
        except Exception as exc:  # noqa: BLE001 - best-effort warm-up
            logger.info(
                "Managed S32CT session warm-up did not complete (%s); it will "
                "be started on first live need instead.",
                exc,
            )

    threading.Thread(
        target=_warm, name="s32ct-session-warmup", daemon=True
    ).start()


def _shutdown_sessions_quietly(registry: S32CTSessionRegistry) -> None:

    """atexit hook: stop every managed session, swallowing any error.

    Runs at interpreter shutdown, so it must never raise. Only MCP-managed
    sessions are stopped; externally started instances we merely attached to are
    left running.
    """

    try:
        registry.shutdown_all()
    except Exception as exc:  # noqa: BLE001 - last-ditch cleanup, never raise
        logger.warning("Error during S32CT session shutdown at exit: %s", exc)


def _session_decision_payload(
    registry: S32CTSessionRegistry,
    used_port: int,
) -> dict[str, Any]:
    """Build the 'no live session' decision block for ``search_actions``.

    Per the ``ask`` policy the MCP must not launch S32CT on its own, so instead
    of silently degrading we tell the agent exactly which choices it has. The
    offered options depend on the configured mode: ``server_start`` is only
    suggested where launching is actually permitted.
    """

    can_start = registry.enabled and registry.mode in (
        ServerMode.ASK,
        ServerMode.MANAGED,
    )
    options: list[str] = []
    if can_start:
        options.append(
            "ask the MCP to launch and own a headless instance by calling "
            "execute_action('s32ct.server_start') (optionally with "
            f"port={used_port}, and installation_path=... to pick a specific "
            "S32CT installation)"
        )
    options.append(
        "start S32 Configuration Tools yourself in server mode "
        f"(-serverMode -serverPort {used_port}) and retry"
    )
    options.append(
        "continue with the headless-CLI fallback actions "
        "(every action listed here already works without a live session)"
    )
    return {
        "session_decision_required": can_start,
        "server_mode": str(registry.mode),
        "options": options,
        "info": (
            "No running S32CT instance answered JSON-RPC on port "
            f"{used_port}. The MCP will not start S32CT on its own; choose: "
            + "; ".join(f"({i + 1}) {opt}" for i, opt in enumerate(options))
            + "."
        ),
    }


def register_s32ct_search_tools(server, config) -> None:
    """Register ``search_actions`` and ``execute_action`` for this server.

    The session manager wraps the ``S32CTContext`` built once here at startup
    (filesystem discovery that should not be repeated on every call); it backs
    the headless-CLI fallback handlers. It also carries the
    :class:`S32CTSessionRegistry`, the port-keyed pool of live
    ``-serverMode`` sessions that the ``s32ct.server_*`` actions operate on.

    The action catalog is HYBRID and rebuilt per tool call so live JSON-RPC
    methods appear as soon as an instance is reachable. Crucially, when a live
    session exists for the requested port the synthesized live handlers are
    routed through it, so they inherit the session's shared connection,
    ``call_timeout_s`` and bounded reconnect instead of each opening a
    throwaway client.
    """

    mcp = server

    ctx = S32CTContext.from_settings(config.settings)

    # JSON-RPC endpoint defaults from configuration; a per-call ``port`` may
    # override the port to target a specific instance.
    default_port = int(getattr(config.settings, "jsonrpc_port", 11001))
    jsonrpc_host = str(getattr(config.settings, "jsonrpc_host", "127.0.0.1"))

    # Binding a non-loopback interface exposes an unauthenticated endpoint that
    # can read and write configuration files, so make that visible in the log.
    if jsonrpc_host not in ("127.0.0.1", "::1", "localhost"):
        logger.warning(
            "s32ct.settings.jsonrpc_host=%s is not a loopback address. The "
            "S32CT JSON-RPC endpoint has no authentication; binding a routable "
            "interface exposes configuration read/write off-box.",
            jsonrpc_host,
        )

    # The port-keyed session pool. Sessions are created lazily (first use of a
    # port) and never auto-launched by discovery: in 'ask' mode a process is
    # only ever spawned by an explicit s32ct.server_start.
    server_mode = ServerMode.parse(getattr(config.settings, "server_mode", "ask"))
    registry = S32CTSessionRegistry(
        ctx,
        config.settings,
        default_port=default_port,
        host=jsonrpc_host,
        mode=server_mode,
    )
    session_manager = S32CTSessionManager(ctx=ctx, session_registry=registry)

    # Guarantee no orphaned headless process survives the MCP: on interpreter
    # exit, gracefully stop every managed session (framework.exit, then
    # port-release / kill escalation). Attached (externally started) instances
    # are left alone by shutdown().
    if registry.enabled:
        atexit.register(_shutdown_sessions_quietly, registry)

    # 'managed' consents to launching, so pay the slow cold start now, in the
    # background, rather than inside whichever tool call happens to be first -
    # a ~1 minute launch there can exceed the MCP client's request timeout.
    if registry.mode is ServerMode.MANAGED:
        _warm_up_managed_session(registry)


    if not ctx.is_selected:
        logger.warning(
            "No S32 Configuration Tools install resolved (reason=%s). The "
            "action surface is still registered; use s32ct.env_status to "
            "diagnose, and live JSON-RPC methods still appear if an instance is "
            "reachable on port %d.",
            ctx.selection_reason,
            default_port,
        )

    def _current_catalog(port: Optional[int]):
        """Rebuild the hybrid catalog for a request, honouring a port override.

        ``catalog_session`` attaches to whatever is already serving on the
        effective port but never launches, so building the catalog stays
        side-effect-free. When it yields a session, the live actions are bound
        to it and therefore honour the session's lifecycle guarantees.

        It deliberately also yields a session whose instance is momentarily
        DOWN but still recoverable. The catalog is rebuilt on every tool call,
        so dropping such a session would delete its live actions from the
        catalog and turn the next live call into UNKNOWN_ACTION - reported as
        "no such action" even though the real problem is a dead session that
        only a call reaching it can restart.
        """

        effective_port = registry.resolve_port(port)
        session = registry.catalog_session(effective_port)
        catalog, jsonrpc_available, live_names = build_action_catalog(
            port=effective_port, host=jsonrpc_host, session=session
        )
        return catalog, jsonrpc_available, live_names, session

    def _live_surface_state(session: Any, jsonrpc_available: bool) -> dict[str, Any]:
        """Describe WHY live actions are listed, and whether they work now.

        Needed because the live actions remain in the catalog while a
        recoverable session's instance is down, so ``jsonrpc_available`` alone
        would read as "an instance is answering" when it is not. Without this
        an agent would see a working live surface, call it, and be unable to
        tell a transient restart from a real failure.

        Four states:

        * ``reachable``      - an instance answered; live calls run now.
        * ``recovering``     - listed from the remembered surface of a session
          that may restart itself; the next call relaunches it (one slow call).
        * ``cached_offline`` - listed from the on-disk cache of a previous MCP
          run. Nothing is running and nothing will start implicitly: the
          actions are for discovery and planning, and executing one requires
          starting an instance first.
        * ``unavailable``    - no live surface is known at all; use s32ct.*.
        """

        if jsonrpc_available and session is not None and session.try_attach():
            state, note = "reachable", (
                "A live S32CT instance answered; jsonrpc_live actions execute "
                "immediately."
            )
        elif jsonrpc_available and session is not None and session.surface_is_from_disk():
            # Restored from the persistent cache, so the agent gets the full
            # live surface - names and parameter schemas - on a cold MCP start.
            # It must not read that as "ready to run": being listed is NOT the
            # same as being executable here, and saying so explicitly is what
            # stops the agent from calling one and treating the resulting
            # unreachable error as a defect.
            state, note = "cached_offline", (
                "These jsonrpc_live actions come from the cached JSON-RPC "
                "surface of this S32CT installation (recorded when an instance "
                "last ran), NOT from a running instance. NO S32CT instance is "
                "running on this port right now, and the MCP will not start "
                "one by itself. Use them to discover what is available and to "
                "read their exact parameter schemas; to EXECUTE any of them, "
                "first start an instance with "
                "execute_action('s32ct.server_start'), or run S32CT yourself "
                "with -serverMode. Calling one before that returns a retryable "
                "'instance unreachable' error - that is expected, not a bug. "
                "The s32ct.* headless-CLI actions need no instance and work "
                "right now."
            )
        elif jsonrpc_available:
            state, note = "recovering", (
                "The S32CT instance for this port is NOT answering right now, "
                "but the session remembers its live method surface and is "
                "allowed to restart. The jsonrpc_live actions below are still "
                "valid: calling one relaunches the session first, so expect "
                "that single call to take as long as a normal startup. Use "
                "s32ct.server_status to inspect, or the s32ct.* CLI actions to "
                "avoid the restart."
            )
        else:
            state, note = "unavailable", (
                "No live JSON-RPC surface is known for this port; only the "
                "headless-CLI s32ct.* actions are available."
            )
        # 'live_instance_required' is the single boolean an agent can branch on
        # without parsing prose: the listed jsonrpc_live actions cannot run
        # until an instance exists.
        return {
            "live_surface_state": state,
            "live_surface_note": note,
            "live_instance_required": state in ("cached_offline", "unavailable"),
        }


    @mcp.tool(

        name="search_actions",
        description=SEARCH_ACTIONS_DESCRIPTION,
    )
    async def search_actions_tool(
        query: Optional[str] = None,
        limit: int = DEFAULT_SEARCH_RESULTS,
        strategy: str = "bm25",
        port: Optional[int] = None,
    ) -> dict[str, Any]:
        action_catalog, jsonrpc_available, live_names, session = _current_catalog(port)

        contracts = [

            executable.contract for executable in action_catalog.actions.values()
        ]
        normalized_limit = max(1, min(limit, len(contracts))) if contracts else 1
        outcome = search_actions(
            contracts,
            query=query,
            limit=normalized_limit,
            strategy=strategy,
        )
        response = outcome.to_response()

        # Tag every returned action with the mode it runs in, so the agent never
        # has to infer it from the name: 'jsonrpc_live' drives the running S32CT
        # session, 'cli_headless' spawns the launcher / reads files on disk.
        result = response.get("result")
        if isinstance(result, dict) and isinstance(result.get("actions"), list):
            for entry in result["actions"]:
                if isinstance(entry, dict):
                    entry["execution_mode"] = execution_mode_for(
                        entry.get("name", ""), live_names
                    )

        # Surface which surface answered so the agent can prefer live methods
        # and know when only the CLI fallback is available.
        response["jsonrpc_available"] = jsonrpc_available
        response["execution_modes"] = {
            EXECUTION_MODE_JSONRPC: (
                "Forwarded to the running S32CT session over JSON-RPC; requires "
                "a reachable instance. PREFERRED when available."
            ),
            EXECUTION_MODE_CLI: (
                "Served by this MCP server via the S32CT headless launcher or by "
                "parsing files on disk; no live session required. FALLBACK."
            ),
        }
        # Whether the listed live actions can run RIGHT NOW. They stay in the
        # catalog while a recoverable session is down, so 'jsonrpc_available'
        # on its own would be read as "an instance is answering".
        response.update(_live_surface_state(session, jsonrpc_available))
        if not jsonrpc_available:
            # No live session. Per the 'ask' policy the MCP must not launch
            # S32CT on its own; surface the explicit decision instead.
            response.update(
                _session_decision_payload(registry, registry.resolve_port(port))
            )
        record_current_span_payload_sizes(
            request={"query": query, "limit": limit, "strategy": strategy},
            response=response,
        )
        return response


    @mcp.tool(
        name="execute_action",
        description=EXECUTE_ACTION_DESCRIPTION,
    )
    async def execute_action_tool(
        action_name: str,
        params: Optional[dict[str, Any]] = None,
        port: Optional[int] = None,
    ) -> dict[str, Any]:
        action_catalog, _, live_names, _session = _current_catalog(port)
        # Default answer, from the action name. Handlers that can take either
        # path (for example s32ct.generate_code, which runs on the live
        # session when it can and on the CLI otherwise) record the path they
        # actually used, and that wins below.
        mode = execution_mode_for(action_name, live_names)
        tracked = live_routing.begin_execution_tracking(port)

        # A launcher run can legitimately take minutes (a chained 9-tool
        # validation especially), so the timeout comes from the server
        # configuration rather than a hardcoded constant. Without it a hung
        # launcher would block the tool call indefinitely; with it the caller
        # gets a structured ACTION_TIMEOUT instead. Forwarded JSON-RPC calls use
        # the client's own socket timeout inside the handler.
        outcome = await execute_action(
            action_name=action_name,
            params=params,
            action_catalog=action_catalog,
            component_logger=logger,
            result_normalizer=normalize_s32ct_execution_result,
            session_manager=session_manager,
            timeout_seconds=float(ctx.timeout_s),
            server_name=MCP_SERVER_NAME,
        )
        response = outcome.to_response()
        mode = tracked.get("mode", mode)
        logger.info("execute_action: %s (execution_mode=%s)", action_name, mode)
        # Echo back how the action was actually executed, so the agent can tell
        # whether it just changed the live session or ran the headless launcher
        # (and, on failure, whether falling back to the other mode makes sense).
        response["execution_mode"] = mode
        return response


