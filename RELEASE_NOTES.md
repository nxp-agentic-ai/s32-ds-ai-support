## Overview

A suite of enablers (MCP Servers, Tools, Skills, Vectorized Knowledge Base) that give AI agents the capabilities to work efficiently with NXP development tools.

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
