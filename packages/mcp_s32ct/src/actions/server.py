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

"""``s32ct.server_*`` - headless ``-serverMode`` session lifecycle control.

These three actions let a user explicitly manage one long-lived headless S32CT
instance that the MCP owns and reuses for every live JSON-RPC call. They are the
consent mechanism for the default ``ask`` policy: the MCP never launches S32CT
on its own, so ``s32ct.server_start`` is how a user says "yes, start it".

* ``s32ct.server_start``  - launch (or attach to) the instance and wait for
  readiness before returning.
* ``s32ct.server_status`` - report liveness: state, pid, port, and whether the
  session is MCP-managed or an externally started one we attached to.
* ``s32ct.server_stop``   - graceful ``framework.exit`` of a managed instance,
  with port-release and orphan-reaping guarantees.
"""

from nxp.mcp.shared import ActionContract, ActionExecutable, ActionParameter

from nxp.mcp.s32ct.handlers import action_handlers


SERVER_START_ACTION = ActionExecutable(
    contract=ActionContract(
        name="s32ct.server_start",
        description=(
            "Start a headless S32 Configuration Tools instance in server mode "
            "(the documented '-serverMode') and keep it alive for reuse by all "
            "later live JSON-RPC actions, or attach to one already listening on "
            "the port. Use this when no live session is active and you want the "
            "fast live surface instead of the per-call headless CLI launcher. "
            "The call blocks until the instance answers rpc.discover (a "
            "readiness check) or the configured startup timeout elapses. In the "
            "default server_mode='ask' policy the MCP will not launch S32CT "
            "unless you call this action (or start the tool manually)."
        ),
        params=(
            ActionParameter(
                name="port",
                required=False,
                schema={
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 65535,
                    "description": (
                        "TCP port for the embedded JSON-RPC server "
                        "(-serverPort). Defaults to the server-configured "
                        "jsonrpc_port (built-in default 11001). The port is "
                        "the identity of a session: if one is already running "
                        "(or externally listening) there it is reused/attached, "
                        "otherwise a new session is started on it. Use distinct "
                        "ports to run several S32CT installations at once."
                    ),
                },
            ),
            ActionParameter(
                name="preload_mex",
                required=False,
                schema={
                    "type": "string",
                    "description": (
                        "Optional absolute path to a .mex configuration loaded "
                        "at launch (-Load). Only applies when the MCP launches "
                        "the instance, not when attaching to an existing one."
                    ),
                },
            ),
            ActionParameter(
                name="installation_path",
                required=False,
                schema={
                    "type": "string",
                    "description": (
                        "Optional absolute path to a specific S32 Configuration "
                        "Tools installation to launch, overriding the one "
                        "selected at server startup. Use this when multiple "
                        "installs were discovered on the host (see "
                        "s32ct.env_installs) and you want to start a session "
                        "against a particular one. Accepts a desktop install "
                        "root (e.g. C:/NXP/S32ConfigTools.2026.R1.9), an S32DS "
                        "install root (e.g. C:/NXP/S32DS.3.6.5), or an S32DS "
                        "eclipse subfolder. Only applies when the MCP launches "
                        "the instance, not when attaching to one already "
                        "listening on the port. To run two installations side "
                        "by side, call this action once per installation with a "
                        "different 'port' for each; a port whose session is "
                        "already running under another install is refused "
                        "(stop it first, or pick another port)."
                    ),
                },
            ),
        ),

        workflow_hints=(
            "If 'jsonrpc_available' was false in search_actions, call this to "
            "bring up the live surface, then re-run search_actions to pick up "
            "the live methods.",
            "Attaching: if an instance is already listening on the port this "
            "attaches to it (state='attached') rather than launching a second.",
            "Once ready, every live JSON-RPC action targeting this port is "
            "forwarded through this session, so it inherits the session's "
            "shared connection, per-call timeout and automatic reconnect. Pass "
            "the same 'port' to search_actions / execute_action to address it.",
            "Multiple installations: run s32ct.env_installs to list them, then "
            "start one session per installation on its own port.",
            "server_mode='attach' never launches: it only connects to an "
            "instance you started yourself.",
        ),
        related_actions=("s32ct.server_status", "s32ct.server_stop"),
        category="server",
    ),
    handler=action_handlers.server_start,
)


SERVER_STATUS_ACTION = ActionExecutable(
    contract=ActionContract(
        name="s32ct.server_status",
        description=(
            "Report the health of the headless S32CT server-mode session: its "
            "lifecycle state (stopped/starting/ready/attached/failed/stopping), "
            "the host and port, the process id, whether the process is alive, "
            "whether the port is open, whether the shared JSON-RPC client is "
            "ready, and whether the session is MCP-managed or an externally "
            "started one the MCP attached to. Read-only; never launches or stops "
            "anything. Reports the session on the given 'port' (default: the "
            "configured jsonrpc_port), or every known session with "
            "all_ports=true - which also tells you which installation backs "
            "each one."
        ),
        params=(
            ActionParameter(
                name="port",
                required=False,
                schema={
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 65535,
                    "description": (
                        "Report the session on this JSON-RPC port. Defaults to "
                        "the configured jsonrpc_port. A port no session has "
                        "used yet is reported as state='stopped' rather than "
                        "an error."
                    ),
                },
            ),
            ActionParameter(
                name="all_ports",
                required=False,
                schema={
                    "type": "boolean",
                    "description": (
                        "Report every session this MCP process knows about "
                        "instead of just one port. Use this to see all "
                        "installations currently driven side by side."
                    ),
                },
            ),
        ),
        workflow_hints=(
            "Use this to decide whether to call s32ct.server_start (nothing "
            "running) or whether live JSON-RPC actions are ready to use.",
            "Each entry reports 'installation_path', 'version' and "
            "'distribution', so you can tell which S32CT install serves which "
            "port when running several at once.",
        ),
        related_actions=("s32ct.server_start", "s32ct.server_stop"),
        category="server",
    ),
    handler=action_handlers.server_status,
)


SERVER_STOP_ACTION = ActionExecutable(
    contract=ActionContract(
        name="s32ct.server_stop",
        description=(
            "Gracefully stop the MCP-managed headless S32CT instance via the "
            "framework.exit JSON-RPC method, then ensure the process has exited "
            "and the port is released (escalating to terminate/kill if needed) "
            "so no orphan process survives. If the session was an externally "
            "started instance the MCP only attached to, it is left running and "
            "only the client reference is dropped. Stops the session on the "
            "given 'port' (default: the configured jsonrpc_port), or every "
            "managed session with all_ports=true."
        ),
        params=(
            ActionParameter(
                name="port",
                required=False,
                schema={
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 65535,
                    "description": (
                        "Stop the session on this JSON-RPC port. Defaults to "
                        "the configured jsonrpc_port. A port with no session is "
                        "a no-op, not an error."
                    ),
                },
            ),
            ActionParameter(
                name="all_ports",
                required=False,
                schema={
                    "type": "boolean",
                    "description": (
                        "Stop every managed session this MCP process owns - the "
                        "clean way to tear down a multi-installation setup in "
                        "one call. Attached instances are still left running."
                    ),
                },
            ),
            ActionParameter(
                name="save",
                required=False,
                schema={
                    "type": "boolean",
                    "description": (
                        "Whether framework.exit should save the current "
                        "configuration before exiting. Defaults to the "
                        "server-configured save_on_exit (default false)."
                    ),
                },
            ),
        ),
        workflow_hints=(
            "Only a managed instance is stopped; an attached (externally "
            "started) one is left running by design.",
            "Stop a session before starting a new one on the same port with a "
            "different installation_path: a running port is never silently "
            "rebound to another install.",
        ),
        related_actions=("s32ct.server_start", "s32ct.server_status"),
        category="server",
    ),
    handler=action_handlers.server_stop,
)


SERVER_ACTIONS: tuple[ActionExecutable, ...] = (
    SERVER_START_ACTION,
    SERVER_STATUS_ACTION,
    SERVER_STOP_ACTION,
)


__all__ = [
    "SERVER_ACTIONS",
    "SERVER_START_ACTION",
    "SERVER_STATUS_ACTION",
    "SERVER_STOP_ACTION",
]
