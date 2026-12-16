## Overview

A suite of enablers (MCP Servers, Tools, Skills, Vectorized Knowledge Base) that give AI agents the capabilities to work efficiently with NXP development tools.

---

## v2.1.0 (16.12.2026)

- S32 Trace MCP Server: headless trace capture without the S32Trace GUI (`capture.start`, `capture.probe`, `capture.stop`, `capture.decode`, `capture.status`), based on the native trace tools shipped with S32 Design Studio, and the new `s32trace-run-capture` skill for the end-to-end flow.
- S32 Trace MCP Server: `configurator.describe_trace_flow` warns when an enabled core's sink is not in the active TraceLocation.
- S32 Configuration Tools MCP Server: live JSON-RPC support for the FFC tool, including live validation, and new live-session skills for FFC, IVT, DCD and QuadSPI.
- S32 Configuration Tools MCP Server: a live call that times out is reported as `ACTION_TIMEOUT` and is no longer resent or repeated on the CLI.
- S32 Debugger MCP Server: error recovery mechanism - the new `inspect.diagnose_error` action classifies failures against a packaged error taxonomy and suggests the next recovery steps; reworked `s32debugger-error-resolution` skill.
- S32 Debugger MCP Server: `inspect.gdb_client_status` reports the SoC and core identity, live bridge connectivity and the last connection error.
- AI-assisted installation of the standalone S32 Debugger and S32 Flash Tool installers and of NSIS-based NXP tool installers; S32 Debugger and S32 Flash Tool can also be installed into S32 Design Studio from their update sites.
- S32 Design Studio MCP Server: installations are detected under any folder name; agents recommend the NXP Automotive Software Package Manager and the S32 Design Studio product page as download sources for NXP automotive software.
- S32 Flash Tool MCP Server: new `s32flashtool-create-flash-algorithm` skill, additional UART baud rates (2000000, 2500000, 3000000), and the action catalog is refreshed after the GUI is relaunched.
- Skills and knowledge base updates.

---

## v2.0.0 (05.11.2026)

### Added

- S32 Configuration Tools MCP Server: persistent headless server-mode session over JSON-RPC (start/stop/status, health check, automatic reconnect, graceful shutdown). Existing actions (code generation, validation, clock configuration) now run on the live session when available, with automatic fallback to the headless CLI. Open configurations and unsaved changes are protected by an `on_open_config` confirmation (ask/save/replace).
- S32 Debugger MCP Server: CCS JSON-RPC server-based mode with low-level debug control actions and accompanying skills, usable as a recovery / fallback path.
- S32 Design Studio MCP Server: AI-assisted installation of S32 Design Studio and its packages from p2 update sites; S32DS is now opened automatically after `start_tool`.
- Product update functionality: the existing installation (skills, knowledge base, MCP servers) can be updated from GitHub releases without manually downloading a new package.
- Linux support for the S32 Trace and SDAF MCP Servers (OS-agnostic paths and tool invocations).
- Knowledge base updates.
- CUDA PyTorch setup documented for Windows and Linux.

### Changed

- All MCP components updated to version 2.0.0.
- MCP servers upgraded to FastMCP 4.
- `sentence-transformers` dependency updated to >5.6.
- Dependencies loosened and consolidated in the shared package; supported Python versions are 3.11 to 3.14.
- Knowledge base is now chunked by embedding-model tokens (400 tokens, 64 overlap) instead of words. Changing chunking settings now triggers re-ingestion of the affected files.
- `kb_search` falls back to vector-ranked results if the reranker cannot be loaded.
- Knowledge base embedder and reranker fall back to CPU when CUDA is unavailable.
- S32 Debugger MCP Server: improved installation layout validation in `control.set_installation_path`; improved CCS-related skills (default USB probe, TCL scripts always end with `exit`).
- S32 Flash Tool MCP Server: target tool version updated to 2.4.4; skills updated to use the list interfaces action.
- Agent registration: Claude Desktop (MSIX) configuration paths are now detected on Windows; the Goose extension name now matches its ID.

---

## v1.0.0 (28.09.2026)

Initial release.

### Key Features

- Gateway composition - all servers accessible through a single MCP connection
- Namespace-prefixed tool mounting (`nxp_<name>`) to avoid naming conflicts
- Dynamic server discovery via `nxp.mcp.servers` entry-points
- Opt-out mounting semantics (`disabled: true` per server)
- Shared YAML-based configuration model
- Skills system - markdown skill files served as MCP resources for agent guidance
- Vectorized knowledge base (LanceDB + local `bge-base-en-v1.5` embeddings) for offline semantic search over NXP documentation - no cloud calls, no data leaving the machine
- Self-installing `.pyz` installer with per-package selection and automatic agent registration
- Standalone mode - any single server can run on its own with its own config file

---

## Licensing

This release is distributed under the **LA_OPT_Online Code Hosting NXP_Software_License - v1.4 May 2025**, together with the **AI Addendum**.
