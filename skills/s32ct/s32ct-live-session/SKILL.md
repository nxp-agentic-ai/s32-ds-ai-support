---
name: s32ct-live-session
description: >
  Drives a RUNNING instance of NXP S32 Configuration Tools over its live
  JSON-RPC surface via `nxp_s32ct_execute_action`, instead of spawning the
  headless launcher. Triggers when the user asks to change the configuration
  they currently have open, to work "in the running tool" / "live session", or
  when a task needs several read-modify-verify steps on one configuration
  (route a pin, change a clock setting, add a peripheral instance, then
  regenerate code). Covers instance discovery (`jsonrpc_available`, `port`),
  loading and saving (`framework.loadMex`, `framework.saveMex`,
  `framework.getMex`), creating a configuration
  (`framework.createConfiguration`), code regeneration
  (`framework.updateCode`), and the per-tool verification loop via
  `*.listProblems` / `ffc.validate`. Use the `s32ct-*-facade` skills instead when no instance is
  running and the work must go through the headless CLI. Keywords: live
  session, running instance, JSON-RPC, rpc.discover, serverMode, framework.*,
  listProblems, `.mex`.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  product: s32ct
  depends_on: '[s32ct-cli]'
  tags: '[s32ct, jsonrpc, live-session, configuration-tools, workflow]'
---

# S32CT Live Session - JSON-RPC Workflow

A running S32 Configuration Tools instance serves its own JSON-RPC surface, and
the MCP server discovers those methods and exposes them as actions alongside the
headless-CLI ones. This skill covers the workflow those live methods need: how
to confirm an instance is reachable, how to load or create the configuration,
how to verify an edit, and how to persist the result.

The individual method schemas are self-describing (they come from the tool's
own `rpc.discover`), so this skill deliberately does not restate them. What it
adds is the **ordering and the verification discipline** that the per-method
schemas cannot express.

## Two execution modes

Every S32CT action reports which mode it runs in:

| Mode | Meaning | Names |
|------|---------|-------|
| `jsonrpc_live` | Forwarded to the running instance; acts on the currently open configuration. PREFERRED. | `framework.*`, `pins.*`, `clocks.*`, `periph.*`, `ffc.*`, `ivt.*`, `dcd.*`, `quadspi.*`, `boot.*`, `asr.*` |
| `cli_headless` | Served by the MCP server via the headless launcher or by parsing files on disk. FALLBACK. | `s32ct.*` |

Prefer `jsonrpc_live` whenever an instance is reachable. Fall back to the
`s32ct.*` actions when it is not, or when the task is genuinely offline
(inspecting a `.mex` on disk, probing the installation, enumerating MCU data).

## s32ct.* actions that run live, and their CLI fallback

Some `s32ct.*` actions switch to the live session by themselves when an
instance is serving on the requested `port` and every parameter can be
honoured live. The response `execution_mode` says which path ran.

| Action | Runs live when | Otherwise |
|--------|----------------|-----------|
| `s32ct.generate_code` | `tool_name` is Pins, Clocks or Peripherals, `export_kind` is `ExportSrc`, no `sdk_version` / launcher override | CLI |
| `s32ct.validate` | `tool_name` is Clocks, Peripherals or FFC, no `diff_against` / `sdk_version` / launcher override | CLI (Pins, the other tools, all tools at once) |
| `s32ct.configure_clocks` / `configure_cli` with `tool_name=Clocks` | only `set_values` / `get_values` are given | CLI |

The CLI is also used when the method is missing on an older install
(JSON-RPC -32601) or the session is lost mid-call.

Rules:

- **The open configuration.** A live run loads `project_path` into the
  session. If that would replace another configuration, unsaved changes, or
  a state the MCP cannot see (an instance it did not start), the call stops
  with `CONFIRMATION_REQUIRED`. Ask the user, then retry with
  `on_open_config: "save"` or `"replace"`. Never pick for them.
- **set_values / get_values.** The CLI applies them only for GTM (some
  other tools, such as IVT, may also accept them; those calls run with a
  warning). For Pins, Clocks and Peripherals a values-only call without a
  live path is refused (`PRECONDITION_FAILED`): start a session, or call
  `clocks.*Setting`, `pins.*PinProperty` / `periph.*Setting` directly. Live
  writes stay unsaved until `framework.saveMex`. IDs that could not be read
  are listed under `unread`.
- **Failures.** A failed run is an error on both paths (`EXECUTION_FAILED`,
  not retryable), never `success: true` with failure text. S32CT's own code
  is in `details.s32ct_rpc_code`. `details.load_failed: true` means the
  install cannot open this `.mex`: retrying will not help, so pick an install
  that has the MCU (`s32ct.env_installs`) and start a session on it.

## When to use

Use this skill when:
- The user wants to modify the configuration they already have open.
- The task is a multi-step edit on one configuration and you want each step
  verified against the live model rather than re-running the launcher.
- You need live, computed values (resolved clock frequencies, current problem
  list, legal values for a setting) rather than what is written in the file.

Do **not** use this skill for:
- Batch / CI-style regeneration with no instance running -> use
  `s32ct-cli` or the matching `s32ct-*-facade`.
- Read-only structural questions about a `.mex` file on disk -> use the
  `s32ct.inspect_*` actions.
- Installation / version probing -> use `s32ct.env_*` and `s32ct-get-version`.

## Available Capabilities

| Type | Name | Invocation |
|------|------|------------|
| MCP tool | `nxp_s32ct_search_actions` | Discover live methods; read `jsonrpc_available` |
| MCP tool | `nxp_s32ct_execute_action` | `nxp_s32ct_execute_action(action_name="framework.loadMex", params={...})` |
| Resource | `skill://nxp_s32ct/s32ct-live-session` | Auto-loaded on trigger |

## Quickstart

### 1. Confirm an instance is reachable

```python
nxp_s32ct_search_actions(query="framework.loadMex", limit=1)
```

Read `jsonrpc_available` and `live_surface_state` on the response:

| `live_surface_state` | Meaning | What to do |
|---|---|---|
| `reachable` | An instance answered; live calls run immediately. | Continue here. |
| `recovering` | The instance is NOT answering, but the session remembers its method surface and may restart. The live actions are still listed and still valid. | Just call the action. The first call relaunches the session, so expect it to take as long as a normal startup. |
| `unavailable` | No live surface is known for this port. | Pass the correct `port`, ask the user to open S32CT, or switch to the headless `s32ct-*-facade` path. |

`recovering` is what you see after an instance was killed or crashed. Treat it
as "slow but working", not as an error: do not re-run `s32ct.server_start` and
do not conclude the action no longer exists. `s32ct.server_status` reports the
same thing in detail (`recoverable`, `cached_live_methods`, `launch_consent`).

The port comes from `settings.jsonrpc_port` (default 11001). Pass `port` on
either MCP tool to target a different instance when several run side by side.


### 2. Get a configuration into the session

Either open an existing one:

```python
nxp_s32ct_execute_action(
    action_name="framework.loadMex",
    params={"path": "<absolute>/project.mex"},
)
```

or create one (discover valid values first with
`framework.listProcessors` / `listBoards` / `listKits` / `listCores`):

```python
nxp_s32ct_execute_action(
    action_name="framework.createConfiguration",
    params={"mcu": "<MCU>", "sdkVersion": "<SDK>"},
)
```

`framework.loadMex` replaces the current configuration, so confirm with the
user before calling it on a session that may hold unsaved work.

### 3. Discover, then edit

Resolve identifiers with one targeted read before writing; do not guess ids.

| Tool | Discover | Read one | Write |
|------|----------|----------|-------|
| Clocks | `clocks.listConfigs`, `clocks.listSettings` | `clocks.getSetting` | `clocks.setSetting` |
| Pins | `pins.listPeripheralSignals`, `pins.listSignalPins`, `pins.listRoutedPins` | `pins.getPinProperties` | `pins.routePinSignal`, `pins.setPinProperty`, `pins.autoRoute` |
| Peripherals | `periph.listAllComponents`, `periph.listChildren`, `periph.listFunctionalGroups` | `periph.getSetting` | `periph.addInstance`, `periph.setSetting`, `periph.addArrayItem` |
| FFC | `ffc.listSubsystems`, `ffc.listCohorts`, `ffc.listResources` | `ffc.showCohort` | `ffc.createCohort`, `ffc.setCohortName`, `ffc.setCohortManager`, `ffc.allocateResources`, `ffc.deallocateResources`, `ffc.removeCohort`, `ffc.importConfiguration` |
| IVT | `ivt.listPointers`, `ivt.listSettings` | `ivt.getSetting` | `ivt.setPointer`, `ivt.setSetting`, `ivt.importBlobImage` (see `s32ct-ivt-live`) |
| DCD / DCF / DCA | `dcd.getImage`, `dcd.listCommands`, `dcd.listSettings` | `dcd.getCommand`, `dcd.getSetting` | `dcd.addCommand`, `dcd.setCommand`, `dcd.setSetting` (see `s32ct-dcd-live`) |
| QuadSPI | `quadspi.getImage`, `quadspi.listRegisters`, `quadspi.listSettings` | `quadspi.getRegister`, `quadspi.getSetting` | `quadspi.setRegister`, `quadspi.setSetting` (see `s32ct-quadspi-live`) |

The FFC methods have their own ordering rules and partial-result fields. See
`s32ct-ffc-live-session`.

Several write methods already return the updated Problems view, so a separate
verification call is often unnecessary for a single edit.

### 4. Verify

```python
nxp_s32ct_execute_action(action_name="clocks.listProblems", params={})
```

Use the `*.listProblems` method of the tool you touched
(`clocks.listProblems`, `pins.listProblems`, `periph.listProblems`, `ivt.listProblems`, `dcd.listProblems`,
`quadspi.listProblems`). FFC uses
`ffc.validate` instead (`{valid, errorCount, problems}`). Place one
verification step at the end of a batch of edits rather than after every field.

### 5. Persist and regenerate

```python
nxp_s32ct_execute_action(action_name="framework.saveMex", params={})      # File > Save
nxp_s32ct_execute_action(action_name="framework.updateCode", params={})   # regenerate C sources
```

- `framework.saveMex` without `path` writes back to the loaded file; with
  `path` it behaves as Save As and rebinds the current file.
- `framework.getMex` is the read-only alternative: it returns or writes the
  `.mex` XML without touching the current file or the dirty flag.
- Per-tool exports are also available: `clocks.exportCode`,
  `pins.exportCode`, `periph.exportCode`, and `ffc.exportConfiguration`
  (FFC ARXML / JSON / MEX / binary). The boot tools export images
  instead: `ivt.exportIvtImage`, `ivt.exportBlobImage`, `dcd.exportImage`,
  `quadspi.exportImage`.

## Guardrails

**Scope**
- Only drives a configuration inside a running S32CT instance. Does not
  modify hardware or program devices.

**Destructive actions - confirm before calling**
- `framework.loadMex` replaces the open configuration; unsaved work is lost.
- `framework.saveMex` overwrites the `.mex` on disk.
- `*.resetToDefault` discards the current settings of that tool.
- `ffc.removeCohort`, `ffc.deallocateResources` and `ffc.importConfiguration`
  discard FFC content. `ffc.exportConfiguration` with `overwrite: true`
  replaces files.
- `framework.updateCode` and the `*.exportCode` methods overwrite generated
  sources in the output location.
- `framework.exit` and `s32ct.server_stop` stop a `-serverMode` instance. Both
  are treated as a deliberate end of the session: the live actions leave the
  catalog and nothing restarts the instance on its own. Use
  `s32ct.server_start` to begin a new one.


**Mode hygiene**
- Do not interleave live edits with headless `s32ct.*` runs on the same
  project in one workflow. The launcher writes files the open session does not
  know about, so the two views can diverge. Pick one mode per task.

**Refuse-and-escalate**
- `live_surface_state: unavailable` (`jsonrpc_available: false`) -> report that
  no instance answered (state the port) and offer either the correct `port` or
  the headless fallback. Do not retry the same port repeatedly.
- `live_surface_state: recovering` is NOT a failure. Call the action; the
  session restarts itself. Only escalate if the call then fails.
- A retryable dependency error on a live call means the instance went away and
  could not be brought back - for example an externally started instance, which
  the MCP never relaunches because it does not own it. Report that and offer the
  headless fallback rather than retrying blindly.

- An invalid-params error -> re-read the action's `input_schema` and fetch
  legal values with the matching `list*` / `get*` method. Do not guess again.

## Validation loop

1. `jsonrpc_available` is `true` and the intended action is in the catalog.
2. The write call returns without error, and the returned value is the value
   you asked for.
3. The tool's `*.listProblems` reports no new problems at error severity.
4. If code was regenerated, the expected sources exist in the output location.

## Out of scope

- Interactive GUI operations - use the S32 Configuration Tools UI directly.
- Starting an S32CT instance. This skill assumes one is already running; the
  MCP server does not launch it.
- Headless batch workflows - see `s32ct-cli` and the `s32ct-*-facade` skills.

## See Also

- `s32ct-cli` - the generic headless dispatcher (fallback surface).
- `s32ct-pins-facade`, `s32ct-clocks-facade`, `s32ct-peripherals-facade` -
  headless per-tool facades; each notes the live methods to prefer instead.
- `s32ct-ffc-live-session` - FFC cohorts, resource allocation, validation and
  export over the live `ffc.*` methods.
- `s32ct-pins-info`, `s32ct-clocks-info`, `s32ct-peripherals-info` -
  read-only `.mex` inspection on disk.
- `s32ct-ivt-live`, `s32ct-dcd-live`, `s32ct-quadspi-live` - the boot tools
  (IVT, DCD / DCF / DCA, QuadSPI) over live JSON-RPC.
- `s32ct-distributions` - launcher selection for the headless path.
