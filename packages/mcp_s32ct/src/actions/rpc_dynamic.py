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

"""Dynamic action synthesis from a running S32 Configuration Tools instance.

A running S32CT instance exposes its live JSON-RPC surface (``framework.*``,
``pins.*``, ``clocks.*``, ``periph.*``, ``ivt.*``, ``asr.*``, ...) through the
reserved ``rpc.discover`` method served at ``http://<host>:<port>/jsonrpc``.
The generic conversion of an OpenRPC Method Object into a forwarding
:class:`ActionExecutable` lives in :mod:`nxp.mcp.shared.action.synthesis`; this
module only wires the S32CT-specific client lifecycle (a fresh client for a
given host/port) around it and assembles the hybrid catalog.

Policy: when an instance is reachable the discovered JSON-RPC
methods are the RECOMMENDED action surface. The package-local headless-CLI
actions (``s32ct.configure_*``, ``s32ct.generate_code``, ``s32ct.validate``,
...) stay in the catalog as a FALLBACK for older installs that do not serve
JSON-RPC. The two sets use different naming schemes (``s32ct.*`` for the CLI
actions, dotted subsystem names such as ``pins.routePinSignal`` for the live
methods), so both surface side by side; where a discovered method ever shares a
name with a local action the discovered one REPLACES it.
"""

from __future__ import annotations

import dataclasses
import logging
from typing import Any

from nxp.mcp.shared import (
    ActionCatalog,
    ActionExecutable,
    openrpc_method_to_executable_action,
)

from nxp.mcp.s32ct.actions import ACTIONS as CLI_FALLBACK_ACTIONS
from nxp.mcp.s32ct.client.rpc_client import (
    DEFAULT_JSONRPC_HOST,
    DEFAULT_JSONRPC_PORT,
    RpcClient,
    RpcError,
)
from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME
from nxp.mcp.s32ct.session.server_session import SessionError

__all__ = [
    "EXECUTION_MODE_CLI",
    "EXECUTION_MODE_JSONRPC",
    "execution_mode_for",
    "rpc_discover_executables",
    "build_action_catalog",
]


logger = logging.getLogger(MCP_SERVER_NAME)

# Human-readable label used in the fallback description of discovered methods.
_SOURCE_LABEL = "the running S32 Configuration Tools instance"

# Per-action execution-mode markers. These are surfaced to the agent (in the
# action description, the workflow hints and an explicit ``execution_mode`` field
# on every search result) so it can tell at a glance whether an action drives a
# LIVE session over JSON-RPC or spawns the headless CLI.
EXECUTION_MODE_JSONRPC = "jsonrpc_live"
EXECUTION_MODE_CLI = "cli_headless"

# Prefix prepended to the description of each live JSON-RPC action.
_JSONRPC_DESCRIPTION_PREFIX = (
    "[LIVE JSON-RPC - acts on the running S32CT session; PREFERRED] "
)

# Prefix prepended to the description of each headless-CLI fallback action.
_CLI_DESCRIPTION_PREFIX = (
    "[HEADLESS CLI - spawns the S32CT launcher; FALLBACK] "
)

# Workflow hints appended per mode so the guidance travels with the action even
# when a client only renders hints.
_JSONRPC_HINT = (
    "Execution mode: jsonrpc_live. Forwarded to the running S32 Configuration "
    "Tools instance over JSON-RPC; it operates on the currently open "
    "configuration and requires that instance to be reachable. Prefer these "
    "actions over the s32ct.* headless-CLI equivalents."
)
_CLI_HINT = (
    "Execution mode: cli_headless. Served by this MCP server: it spawns the "
    "S32CT headless launcher (or parses files on disk) and does NOT need a "
    "running S32CT session. Use it as the fallback when no live JSON-RPC "
    "instance is reachable."
)


def execution_mode_for(action_name: str, live_method_names: set[str]) -> str:
    """Return the execution mode of one action given the live-method name set."""

    return (
        EXECUTION_MODE_JSONRPC
        if action_name in live_method_names
        else EXECUTION_MODE_CLI
    )


def _annotate(executable: ActionExecutable, *, mode: str) -> ActionExecutable:
    """Return a copy of *executable* whose contract advertises its execution mode.

    The handler is untouched; only the agent-facing metadata is enriched. Both
    contract and executable are frozen dataclasses, so the annotation is done
    with :func:`dataclasses.replace` rather than in-place mutation - the shared
    static ``ACTIONS`` tuple is never modified.
    """

    contract = executable.contract
    if mode == EXECUTION_MODE_JSONRPC:
        prefix, hint = _JSONRPC_DESCRIPTION_PREFIX, _JSONRPC_HINT
    else:
        prefix, hint = _CLI_DESCRIPTION_PREFIX, _CLI_HINT

    # Idempotent: never stack the same prefix twice if a catalog is re-annotated.
    description = (
        contract.description
        if contract.description.startswith(prefix)
        else prefix + contract.description
    )
    hints = (
        contract.workflow_hints
        if hint in contract.workflow_hints
        else contract.workflow_hints + (hint,)
    )

    return dataclasses.replace(
        executable,
        contract=dataclasses.replace(
            contract, description=description, workflow_hints=hints
        ),
    )


def _recoverable_surface(session: Any) -> list[dict[str, Any]]:
    """Return the session's known live surface when discovery cannot run.

    Used when the instance is unreachable. Two situations qualify, and the
    session itself decides which applies:

    * ``has_recoverable_surface()`` - the session discovered the surface and
      may revive itself (MCP-managed, or explicitly started). Keeping the
      actions listed is what lets the next call reach the session and restart
      it instead of being rejected as UNKNOWN_ACTION.
    * ``surface_is_from_disk()`` - the surface was restored from the on-disk
      cache of a previous MCP run. Nothing is running and nothing will be
      started implicitly, but the actions are real and belong to this install,
      so listing them lets an agent discover and plan the live workflow -
      including the exact parameter schemas - without first paying for a
      session start. Executing one still requires a live instance, which the
      ``live_surface_state`` on the search response spells out.

    A session that is neither (for example an externally attached instance we
    never owned, now gone) yields nothing: advertising actions whose recovery
    we cannot deliver would only replace one confusing failure with another, so
    the catalog correctly degrades to the headless-CLI surface.

    Defensive about the session's shape: the parameter is typed ``Any`` (the
    standalone-client path passes ``None``, and tests inject fakes), so a
    session without these methods simply yields no fallback rather than raising
    during catalog building.
    """

    if session is None:
        return []
    try:
        usable = session.has_recoverable_surface() or session.surface_is_from_disk()
        if not usable:
            return []
        return list(session.cached_methods())
    except AttributeError:
        # Not a full session object (e.g. a minimal test double): no surface to
        # fall back on, which is a safe answer rather than an error.
        return []



def rpc_discover_executables(
    port: int = DEFAULT_JSONRPC_PORT,
    host: str = DEFAULT_JSONRPC_HOST,
    session: Any = None,
) -> list[ActionExecutable]:
    """Best-effort synthesis of live actions from the S32CT OpenRPC document.


    Returns one :class:`ActionExecutable` per discovered JSON-RPC method. If the
    S32CT instance is unreachable (no server on ``host:port``) the discovery
    attempt is logged and an empty list is returned; the caller then falls back
    to the headless-CLI actions.

    When *session* is a live :class:`S32CTServerSession`, discovery and every
    synthesized handler are routed through it via
    :class:`~nxp.mcp.s32ct.session.SessionClientProxy`. That is what gives the
    live surface the session guarantees: one shared connection across calls,
    the configured ``call_timeout_s``, and bounded automatic reconnect. Without
    a session we fall back to a standalone client so the live surface still
    works for an instance the MCP does not own.

    If live discovery fails but the session still remembers a surface it
    discovered earlier AND may revive itself, the actions are synthesized from
    that remembered surface instead of returning nothing. This is what keeps a
    session recoverable: the catalog is rebuilt on every tool call, so dropping
    the actions the moment the instance stops answering would make the next
    live call fail as UNKNOWN_ACTION - "there is no such action" - rather than
    reaching the session, which is the only place that can restart it. The
    handlers still route through the session, so the first call after a death
    triggers the relaunch and then succeeds.
    """

    if port is None or int(port) < 1:
        return []

    if session is not None:
        # Route through the session: shared client, per-call timeout, reconnect.
        from nxp.mcp.s32ct.session import SessionClientProxy

        client: Any = SessionClientProxy(session)
    else:
        client = RpcClient(port=int(port), host=host)

    try:
        # list_methods() lazily triggers rpc.discover if it has not run yet and
        # returns the full OpenRPC Method Object for each entry, so no per-method
        # detail lookup is needed.
        catalogue = client.list_methods()
    except (ConnectionError, RpcError, SessionError) as exc:
        catalogue = _recoverable_surface(session)
        if not catalogue:
            logger.info(
                "S32CT JSON-RPC not reachable at %s:%s (%s). Falling back to "
                "the headless CLI actions.",
                host, port, exc,
            )
            return []
        logger.info(
            "S32CT JSON-RPC not answering at %s:%s (%s), but the session "
            "remembers %d live method(s) and can be restarted; keeping them in "
            "the catalog so the next live call recovers the session instead of "
            "failing as an unknown action.",
            host, port, exc, len(catalogue),
        )

    executables: list[ActionExecutable] = []

    for detail in catalogue:
        if not isinstance(detail, dict):
            continue
        executable = openrpc_method_to_executable_action(
            client, detail, source_label=_SOURCE_LABEL
        )
        if executable is not None:
            executables.append(executable)
    return executables


def build_action_catalog(
    port: int = DEFAULT_JSONRPC_PORT,
    host: str = DEFAULT_JSONRPC_HOST,
    session: Any = None,
) -> tuple[ActionCatalog, bool, set[str]]:
    """Build the hybrid S32CT action catalog (live JSON-RPC + CLI fallback).

    The catalog is seeded with the package-local headless-CLI actions (the
    fallback surface), then the discovered live JSON-RPC actions are merged with
    ``duplicate_policy="replace"`` so a discovered method wins over a local
    action that shares its name.

    Every action in the returned catalog is annotated with its execution mode:
    its description is prefixed with ``[LIVE JSON-RPC ...]`` or
    ``[HEADLESS CLI ...]`` and a matching ``Execution mode: ...`` workflow hint
    is appended, so an agent can tell from the action itself whether it drives a
    live session or spawns the launcher.

    Returns a 3-tuple ``(catalog, jsonrpc_available, live_method_names)``:

    * ``jsonrpc_available`` - whether any live JSON-RPC actions were discovered;
    * ``live_method_names`` - the names of the live actions, so callers can tag
      individual search results with an explicit ``execution_mode`` field.

    Pass *session* (an already-attached :class:`S32CTServerSession`) to route
    the synthesized live handlers through the shared session rather than through
    a throwaway client; see :func:`rpc_discover_executables`.

    Safe to call repeatedly: the catalog is rebuilt on demand so live methods
    appear as soon as an S32CT instance comes up on the configured port.
    """

    dynamic_actions = rpc_discover_executables(port=port, host=host, session=session)
    jsonrpc_available = bool(dynamic_actions)
    live_method_names = {a.contract.name for a in dynamic_actions}

    # Seed with the CLI fallback actions, annotated as cli_headless. Names that
    # are also served live are skipped here: the live action replaces them below
    # and must not carry the CLI annotation.
    catalog = ActionCatalog(
        actions={
            action.contract.name: _annotate(action, mode=EXECUTION_MODE_CLI)
            for action in CLI_FALLBACK_ACTIONS
            if action.contract.name not in live_method_names
        },
    )

    if dynamic_actions:
        catalog.merge_actions(
            (_annotate(a, mode=EXECUTION_MODE_JSONRPC) for a in dynamic_actions),
            duplicate_policy="replace",
        )

    return catalog, jsonrpc_available, live_method_names


