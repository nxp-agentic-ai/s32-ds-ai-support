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

from dataclasses import dataclass, field

from nxp.mcp.shared.config.models import BaseMcpServerConfig
from nxp.mcp.s32ct.client.rpc_client import DEFAULT_JSONRPC_PORT, DEFAULT_JSONRPC_HOST


@dataclass(slots=True)
class S32CTSettings:
    """Settings consumed by the S32 Configuration Tools MCP server.

    Field conventions match the sibling servers ``mcp_s32debugger`` and
    ``mcp_s32ds`` (single flat ``installation_path``, no nested groups).

    Notes:
        - ``installation_path`` should point at the root of an installed
          S32 Configuration Tools instance,
          e.g. ``C:\\NXP\\S32ConfigTools.2026.R1.9``.

          The launcher (``toolsc.exe``) and ``tools.ini`` are derived from
          this path at call time. Use the per-call ``s32ct_launcher`` /
          ``launcher_ini`` tool arguments for one-off overrides.

        - ``mcu_data_root`` is the per-machine MCU data package, e.g.
          ``C:\\ProgramData\\NXP\\mcu_data_25.12``. Used to resolve the GTM
          use-case catalogue under
          ``<mcu_data_root>/processors/<MCU>/<PlatformSDK_*>/gtm/use_cases/use_cases_mexes/``.

        - ``documentation_path`` is the path to the S32 CT HTML help tree
          (typically ``<installation_path>/configuration/org.eclipse.osgi/<bundle_id>/0/.cp/resources/support/help/en``).
          This server does **not** itself ingest documentation. The path is
          surfaced through the ``status`` tool and the ``s32ct://info``
          resource so an integrator can wire the same value into
          one of ``mcp_knowledge``'s ``corpora[].dirs`` lists - see
          ``configs/knowledge.standalone.yaml``.

        - ``timeout_s`` is the default subprocess timeout in seconds applied
          when a per-call ``timeout_s`` argument is not provided.

        - ``jsonrpc_port`` is the TCP port of the S32CT REST / JSON-RPC server
          (the ``rpc.discover`` endpoint served by a running S32 Configuration
          Tools instance at ``http://<jsonrpc_host>:<jsonrpc_port>/jsonrpc``).
          It is configurable on the S32CT side; the built-in default is 11001.
          When an instance is reachable the live JSON-RPC methods are the
          preferred (recommended) surface and the headless CLI actions become a
          fallback for older installs that do not serve JSON-RPC.

        - ``jsonrpc_host`` is the host the JSON-RPC server binds to; it is
          normally the loopback interface (``127.0.0.1``).

    Server-mode session lifecycle (headless ``-serverMode``):

        - ``server_mode`` selects what happens when a live JSON-RPC session is
          needed but none is reachable on ``jsonrpc_host:jsonrpc_port``:

          * ``"ask"`` (default) - the MCP never launches S32CT on its own. It
            reports that no session is active and offers the explicit choices:
            call ``s32ct.server_start`` to have the MCP launch and own a
            headless instance, start S32CT in server mode manually, or continue
            with the headless-CLI fallback actions.
          * ``"managed"`` - unattended / CI: the MCP is allowed to auto-launch a
            headless instance on first live need without prompting. It owns the
            process lifecycle (health, reconnect, graceful shutdown).
          * ``"attach"`` - only ever connect to an externally started instance;
            never launch one. (The pre-lifecycle behaviour.)
          * ``"off"`` - headless-CLI only; the live JSON-RPC surface is not used.

        - ``startup_timeout_s`` - how long to wait for a freshly launched
          instance to answer ``rpc.discover`` before declaring the launch failed.
        - ``call_timeout_s`` - per JSON-RPC call socket timeout for the shared
          session (distinct from the long ``timeout_s`` used for CLI launcher
          runs).
        - ``reconnect_attempts`` - bounded relaunch attempts for an
          MCP-managed session that has died. An externally attached session is
          never relaunched; its loss is reported instead.
        - ``shutdown_timeout_s`` - grace period for ``framework.exit`` to let the
          process exit and release the port before escalating to terminate/kill.
        - ``preload_mex`` - optional ``.mex`` appended as ``-Load <path>`` when
          the MCP launches a managed instance.
        - ``save_on_exit`` - default ``save`` flag passed to ``framework.exit``
          on graceful shutdown of a managed session.
    """

    installation_path: str = ""
    mcu_data_root: str = ""
    documentation_path: str = ""
    timeout_s: int = 600
    jsonrpc_port: int = DEFAULT_JSONRPC_PORT
    jsonrpc_host: str = DEFAULT_JSONRPC_HOST

    # Server-mode session lifecycle.
    server_mode: str = "ask"
    startup_timeout_s: int = 60
    call_timeout_s: int = 30
    reconnect_attempts: int = 1
    shutdown_timeout_s: int = 20
    preload_mex: str = ""
    save_on_exit: bool = False

@dataclass(slots=True)
class S32CTMcpServerConfig(BaseMcpServerConfig):
    """Full configuration for the S32 Configuration Tools MCP server."""

    settings: S32CTSettings = field(default_factory=S32CTSettings)
