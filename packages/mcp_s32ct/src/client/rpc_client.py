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

"""
S32 Configuration Tools JSON-RPC 2.0 client.

Thin subclass of :class:`nxp.mcp.shared.rpc.RpcClient` tailored to a running
S32 Configuration Tools instance. Two S32CT-specific behaviours are added:

  * The transport path is ``/jsonrpc`` (the S32CT REST server mounts its
    JSON-RPC endpoint there, e.g. ``http://127.0.0.1:11001/jsonrpc``), not the
    generic ``/rpc`` used by other backends.
  * The client logs through the S32CT MCP server logger so its startup
    ``rpc.discover`` message is grouped with the rest of the S32CT log stream
    and honours the level/handlers configured for that component.

The generic transport, discovery cache, parameter validation, and error types
live in ``nxp.mcp.shared.rpc``. See that module for the full API.
"""

from __future__ import annotations

import logging

from nxp.mcp.shared.rpc import RpcClient as _SharedRpcClient
from nxp.mcp.shared.rpc import RpcError, RpcTimeoutError

from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME

__all__ = [
    "DEFAULT_JSONRPC_PORT",
    "DEFAULT_JSONRPC_HOST",
    "DEFAULT_JSONRPC_PATH",
    "RpcClient",
    "RpcError",
    "RpcTimeoutError",
]

# Built-in default port of the S32CT REST / JSON-RPC server. Configurable on the
# S32CT side (settings.jsonrpc_port); 11001 is the documented default.
DEFAULT_JSONRPC_PORT = 11001
DEFAULT_JSONRPC_HOST = "127.0.0.1"
# The S32CT REST server mounts JSON-RPC at /jsonrpc.
DEFAULT_JSONRPC_PATH = "/jsonrpc"


class RpcClient(_SharedRpcClient):
    """JSON-RPC client tailored to a running S32 Configuration Tools instance."""

    def __init__(
        self,
        port: int = DEFAULT_JSONRPC_PORT,
        host: str = DEFAULT_JSONRPC_HOST,
        timeout: int = 30,
        path: str = DEFAULT_JSONRPC_PATH,
    ):
        super().__init__(
            port=port,
            host=host,
            timeout=timeout,
            path=path,
            logger=logging.getLogger(MCP_SERVER_NAME),
        )
