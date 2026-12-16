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

import logging

from nxp.mcp.s32debugger.metadata.server import MCP_SERVER_NAME

_logger = logging.getLogger(MCP_SERVER_NAME)


def _s32debugger_prompts_index() -> str:
    return """# S32Debugger MCP Prompts Index

This server exposes MCP resources, reusable prompts, and skill documentation for standalone S32Debugger orchestration.
Use this index as a quick-reference entry point for the current prompt set, the current skill set, and the standardized MCP action protocol.

## Canonical MCP tools
The S32Debugger component exposes one standardized protocol through two tools only:

### 1. `search_actions(...)`
Use this first to discover the most relevant callable actions.
The response includes action descriptions and input schemas so the selected action can be called directly.

### 2. `execute_action(action_name=..., params={...})`
Use this to execute one standardized action.
Examples:
- `execute_action(action_name="control.set_installation_path", params={"installation_path": "C:/NXP/S32DBG.3.6.8_b2605041"})`
- `execute_action(action_name="inspect.debug_processes")`
- `execute_action(action_name="generate.gdb_config_file", params={...})`
- `execute_action(action_name="control.start_gdb", params={...})` (starts GTA automatically)
- `execute_action(action_name="control.command", params={"gdb_client_id": "m7_0", "command": "info registers"})`
- `execute_action(action_name="inspect.diagnose_error", params={"error_text": "...", "error_label": "...", "action_name": "..."})`

## Current actions
- control: set_installation_path, start_gdb, stop_gdb, command, interrupt, transcript,
  run_ccs_tcl, start_ccs, ccs_command, ccs_transcript, stop_ccs
- inspect: installation_path, debug_processes, gdb_client_status, gdb_server,
  installed_gdbs, compatible_version, ccs_bridge, diagnose_error
- generate: gdb_config_file
- install_tool: tool.install_offers, tool.install_status, tool.install

## Error recovery
When an action fails, call `inspect.diagnose_error` with the error message, the error
label and the failed action name (or with `error_id` from `error.details.taxonomy_hint`).
It is read-only, needs no installation path, and returns the matching taxonomy entry
(NET / INIT / ORD / ENV / SES) with its feasibility, read-only checks, ordered next
actions and an attempt limit. Follow the `s32debugger-error-resolution` skill.

## MCP resources
- `s32debugger://info`
- `s32debugger://prompts/index`

## Recommended agent usage order
1. `search_actions`
2. `execute_action`
3. on failure: `execute_action(action_name="inspect.diagnose_error", ...)`

Never guess parameter names or action semantics when `search_actions` has already returned the machine-readable input schema.

## Available prompt resources
- `analyze_s32debugger_request`
- `choose_s32debugger_solution_path`
- `resolve_s32debugger_gdb_variant`

## Available skills (current set)
- `s32debugger-adapt-existing-script`
- `s32debugger-ccs-execution-router`
- `s32debugger-ccs-generate-self-contained-tcl`
- `s32debugger-ccs-interactive-session`
- `s32debugger-ccs-run-tcl-script`
- `s32debugger-connect-gdb-to-s32-debug-probe`
- `s32debugger-debug-from-flash`
- `s32debugger-discover-installation`
- `s32debugger-error-resolution`
- `s32debugger-flash-only-operations`
- `s32debugger-flash-programming`
- `s32debugger-generate-automation-script`
- `s32debugger-generate-gdb-config-file`
- `s32debugger-lookup-for-soc-init-sequence`
- `s32debugger-navigate-installation`
- `s32debugger-resolve-core-name-from-context`
- `s32debugger-resolve-gdb-variant`
- `s32debugger-start-multicore-standalone-live-debug-session`
- `s32debugger-start-singlecore-standalone-live-debug-session`
- `s32debugger-start-standalone-live-session`
"""



def register_info_resource(server, config) -> None:
    installation_path = (config.settings.installation_path or "").strip()
    default_gdb_variant = config.settings.default_gdb_variant

    @server.resource(uri="s32debugger://info")
    def info() -> str:
        _logger.debug("info resource requested")
        installation_path_configured = bool(installation_path)
        warning_text = ""
        if not installation_path_configured:
            warning_text = (
                "warning: In the config YAML used for this MCP server, `settings.installation_path` is not set.\n"
            )
        return (
            f"mcp_server: s32debugger\n"
            f"configured_installation_path: {installation_path or None}\n"
            f"installation_path_configured: {installation_path_configured}\n"
            f"{warning_text}"
            f"default_gdb_variant: {default_gdb_variant}\n"
            f"standard_tools: search_actions, execute_action"
        )

    @server.resource(uri="s32debugger://prompts/index")
    def prompts_index() -> str:
        _logger.debug("prompts index resource requested")
        return _s32debugger_prompts_index()
