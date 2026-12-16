---
name: s32ct-dcd-live
description: >
  Drives the DCD tool (DCD, DCF and DCA variants) of a RUNNING NXP S32
  Configuration Tools instance over its live JSON-RPC methods (`dcd.*`) via
  `nxp_s32ct_execute_action`. Triggers when the user wants to read or change
  the DCD of the configuration open in S32CT - list, add, change, remove or
  reorder DCD commands (write, check, nop, delay, copy) or DCF records, set
  the DCD self-test, read or set DCA settings, import a DCD / DCF / DCA
  binary, validate, or export the image as binary or C source. Covers the
  discover -> edit -> verify -> export -> save loop, the per-variant method
  rules, and the JSON-RPC error codes of every `dcd.*` method. Use
  `s32ct-dcd-facade` (or the DCF / DCA facades) instead when no instance is
  running. Keywords: DCD, DCF, DCA, dcd.addCommand, dcd.listCommands,
  dcd.exportImage, dcd.importBinary, write command, check command, DCF
  record, live session.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  product: s32ct
  depends_on: '[s32ct-live-session]'
  tags: '[s32ct, jsonrpc, live-session, configuration-tools, dcd, dcf, dca, boot-image]'
---

# S32CT DCD - Live JSON-RPC Workflow

The DCD tool of a running S32 Configuration Tools instance publishes 16
`dcd.*` JSON-RPC methods. The MCP server discovers them and exposes them as
`jsonrpc_live` actions. They act on the configuration currently open in the
instance, for the variant the MCU supports:

| Variant | Content | Methods that apply |
|---------|---------|--------------------|
| `dcd` | Command list: write, check, nop, delay, copy; optional self-test header | image methods, command methods, `dcd.setSelfTest` |
| `dcf` | Record list (data word + control word) | image methods, command methods (type `record`) |
| `dca` | Settings tree | image methods, settings methods |

`dcd.getImage` returns the active `variant`. Read it first; a method that does
not apply to the variant fails with `OPERATION_REJECTED` and names the variant.

The parameter schemas come from the tool's own `rpc.discover`. The session
rules (instance discovery, `live_surface_state`, loading and saving the
`.mex`) are in `s32ct-live-session`.

## When to use

Use this skill when:
- The user wants to inspect or edit the DCD commands, DCF records or DCA
  settings of the configuration open in S32CT.
- The user wants to import a DCD / DCF / DCA binary into the open
  configuration, or export it as binary or C source.
- The task is several edits that must be verified one after the other.

Do **not** use this skill for:
- Work with no instance running, or a batch / CI export -> use
  `s32ct-dcd-facade`, `s32ct-dcf-facade` or `s32ct-dca-facade`.
- The IVT pointer that places the DCD image in the boot image -> use
  `s32ct-ivt-live`.

## Available Capabilities

| Type | Name | Invocation |
|------|------|------------|
| MCP tool | `nxp_s32ct_search_actions` | `nxp_s32ct_search_actions(query="^dcd\\.", strategy="regex", limit=20)` |
| MCP tool | `nxp_s32ct_execute_action` | `nxp_s32ct_execute_action(action_name="dcd.getImage", params={})` |
| Resource | `skill://nxp_s32ct/s32ct-dcd-live` | Auto-loaded on trigger |

## Methods

`*` = required parameter.

| Method | Variants | Parameters | Purpose |
|--------|----------|------------|---------|
| `dcd.getImage` | all | - | `variant`, `imageSize`, `imageLimit`, `count`, `selfTestSupported` / `selfTest` (DCD), `settingCount` (DCA), `defaultFileNames`, problem summary |
| `dcd.importBinary` | all | `path`* | Import a binary image (CLI `-ImportBin`) |
| `dcd.exportImage` | all | `path`*, `format` | Export `binary` (default), `c`, or `all` (C then binary) |
| `dcd.resetToDefault` | all | - | Reset to the processor defaults (DCD / DCF: no commands, self-test off) |
| `dcd.setSelfTest` | dcd | `enabled`* | Self-test header on / off, when `selfTestSupported` |
| `dcd.listCommands` | dcd, dcf | - | `commands` and the `commandTypes` that can be added, with their `targetWidths` and `actions` |
| `dcd.getCommand` | dcd, dcf | `index`* | One command |
| `dcd.addCommand` | dcd, dcf | `type`*, `index`, type fields | Add a command (default: at the end) |
| `dcd.setCommand` | dcd, dcf | `index`*, type fields | Change the given fields; omitted fields keep their value |
| `dcd.removeCommand` | dcd, dcf | `index`* | Remove a command |
| `dcd.moveCommand` | dcd, dcf | `from`*, `to`* | Move a command so it ends at `to` |
| `dcd.listSettings` | dca | `scope`, `filter`, `kind` | DCA settings, flat list of scalars |
| `dcd.getSetting` | dca | `id`*, `scope` | One setting (value, constraints) |
| `dcd.setSetting` | dca | `id`*, `value`*, `scope` | Write one DCA setting (GUI write path) |
| `dcd.validate` | all | - | Run the validation and return the problems |
| `dcd.listProblems` | all | `minLevel`, `resource` | Current problems, without re-running validation |

### Command fields per type

| `type` | Fields | Notes |
|--------|--------|-------|
| `write` | `registers`: `[{address, value}]`, `targetWidth`, `action` | `registers` replaces the whole list; an omitted `value` takes the register reset value |
| `check` | `address`, `mask`, `count`, `targetWidth`, `action` | `count` is the poll count |
| `nop` | - | |
| `delay` | `delay` | |
| `copy` | `pairs`: `[{source, destination}]`, `targetWidth`, `action` | `pairs` replaces the whole list |
| `record` (DCF) | `dataWord`, `controlWord` | |

- Numbers are `0x...` hex or decimal, as JSON strings or integers. Results can
  return the same value in either form (a check `count` is `"10"` after
  `dcd.addCommand` and `"0xa"` after `dcd.importBinary`), so compare values as
  numbers.
- `targetWidth` and `action` accept the item `id`, `name` or `value` listed by
  `dcd.listCommands` for that type.
- A field that does not apply to the type is rejected (`INVALID_PARAMS`, the
  allowed keys in `details.data.possibleValues`).
- `index` counts real commands only (0-based); the empty rows the GUI keeps are
  not counted.
- `dcd.setCommand` cannot change the type; remove the command and add a new one.

## Quickstart

### 1. Confirm the DCD methods are live and read the variant

```python
nxp_s32ct_search_actions(query="^dcd\\.", strategy="regex", limit=20)
nxp_s32ct_execute_action(action_name="framework.loadMex", params={"path": "<absolute>/project.mex"})  # if not open yet
nxp_s32ct_execute_action(action_name="dcd.getImage", params={})
```

If no `dcd.*` action is listed, the instance is older than the DCD JSON-RPC API
or no instance answers: see `s32ct-live-session` or use the facades.

### 2. Discover before writing (DCD / DCF)

```python
nxp_s32ct_execute_action(action_name="dcd.listCommands", params={})
```

Take the command types, target widths and actions from `commandTypes`; do not
guess them.

### 3. Edit

```python
nxp_s32ct_execute_action(
    action_name="dcd.addCommand",
    params={"type": "write", "registers": [{"address": "0x40000000", "value": "0x1"}]},
)
nxp_s32ct_execute_action(
    action_name="dcd.addCommand",
    params={"type": "check", "index": 0, "address": "0x40000000", "mask": "0x1", "count": 10},
)
nxp_s32ct_execute_action(action_name="dcd.setCommand", params={"index": 1, "registers": [{"address": "0x40000004", "value": "0x2"}]})
nxp_s32ct_execute_action(action_name="dcd.moveCommand", params={"from": 0, "to": 1})
nxp_s32ct_execute_action(action_name="dcd.removeCommand", params={"index": 0})
# DCF: a record (data word + control word).
nxp_s32ct_execute_action(
    action_name="dcd.addCommand",
    params={"type": "record", "dataWord": "0x12345678", "controlWord": "0x0"},
)
# DCA: read the settings, then write one (id from dcd.listSettings).
nxp_s32ct_execute_action(action_name="dcd.listSettings", params={})
nxp_s32ct_execute_action(action_name="dcd.setSetting", params={"id": "<id from listSettings>", "value": "<value>"})
```

Each write returns `success`, `count`, `variant`, `problems: {errors,
warnings}` and the `command` written (`dcd.removeCommand` returns no command;
`dcd.moveCommand` returns `from` / `to` instead of `index`). The command is
built the way a `.mex` file is loaded, so an out-of-range or unaligned value is
accepted and reported as a problem, as in the GUI. Check `problems.errors`
after each write.

For DCA, use `dcd.listSettings`, then `dcd.getSetting` / `dcd.setSetting` with
an id from the list.

### 4. Verify

```python
nxp_s32ct_execute_action(action_name="dcd.validate", params={})
```

The result is `{valid, count, errors, warnings, problems: [{severity, resource,
message, type}]}`. An invalid configuration is a normal result, not an error.

### 5. Export and save

```python
nxp_s32ct_execute_action(action_name="dcd.exportImage", params={"path": "<out dir>", "format": "all"})
nxp_s32ct_execute_action(action_name="framework.saveMex", params={})
```

- `path` may be a file or an existing folder. For a folder the default names
  from `dcd.getImage` `defaultFileNames` are added (`dcdBinaryImage`,
  `dcdCImage.c`, and the DCF / DCA equivalents).
- `format: all` returns `files` (C source, then binary); the other formats
  return `path`. The `.mex` is not written; use `framework.saveMex`.
- The export validates first. With an error-level problem it is rejected with
  `OPERATION_REJECTED` and the problems in `error.details.data.problems`;
  nothing is written.

## Errors

A failed S32CT call comes back as `success: false` with
`error.message == "IDE_CALL_FAILED"`; the S32CT code is in
`error.details.code` and its data in `error.details.data`. A missing required
or unknown parameter is rejected by the MCP before the call
(`error.message == "INVALID_PARAMS"`).

| Code | Name | Typical cause | What to do |
|------|------|---------------|------------|
| -32602 | `INVALID_PARAMS` | Index out of range (`details.data.count`), missing field for a new command, field not applicable to the type, bad number, unknown `format`, type change in `dcd.setCommand` | Fix the params; use `details.data` |
| -32001 | `INSTANCE_NOT_FOUND` | DCA settings only: unknown `scope` | Pick a scope from `details.data.possibleValues` |
| -32002 | `PATH_NOT_FOUND` | DCA settings only: unknown setting id | Re-read `dcd.listSettings` |
| -32006 | `VALUE_NOT_PARSEABLE` | DCA settings only: the value of an integer setting is not a number | Use `0x...` or decimal literals |
| -32007 | `VALUE_NOT_IN_ENUM` | Type not available for the variant (for example `record` on DCD), unknown `targetWidth` / `action`, unknown DCA enum value | Pick from `details.data.possibleValues` |
| -32008 | `SETTING_NOT_ENABLED` | DCA settings only: the setting is disabled by another setting | Enable the controlling setting first |
| -32010 | `OPERATION_REJECTED` | No configuration or DCD tool disabled, method not available for the variant, no self-test header, missing input file, import failure, export blocked by problems | Read the message and `details.data` |

## Guardrails

**Scope**
- Only drives the DCD tool of a running S32CT instance. Does not program
  devices; it produces image files.

**Destructive actions - confirm before calling**
- `dcd.resetToDefault` removes every command (DCD / DCF) or resets every
  setting (DCA).
- `dcd.importBinary` replaces the commands / settings of the open
  configuration.
- `dcd.removeCommand` deletes a command; `dcd.exportImage` overwrites files at
  `path`.

**Mode hygiene**
- Do not mix these live calls with `s32ct.configure_dcd` runs on the same
  project in one task; pick one mode.

**Refuse-and-escalate**
- No `dcd.*` action in the catalog -> say which port was queried and offer the
  matching facade.
- `OPERATION_REJECTED` naming the variant -> use the methods of that variant;
  do not retry the same call.

## Validation loop

1. `dcd.getImage` reports the variant the task needs.
2. Each write returns the requested command and no new `problems.errors`.
3. `dcd.validate` returns `valid: true`, or only problems the user accepted.
4. The export returns the written `path` / `files` and the files exist.
5. `framework.saveMex` was called if the user wants to keep the changes.

## Out of scope

- Starting S32CT - see `s32ct-live-session` (`s32ct.server_start`).
- Headless batch work - see `s32ct-dcd-facade`, `s32ct-dcf-facade`,
  `s32ct-dca-facade`.
- IVT pointers and blob images - see `s32ct-ivt-live`.

## See Also

- `s32ct-live-session` - session rules shared by all live methods.
- `s32ct-dcd-facade`, `s32ct-dcf-facade`, `s32ct-dca-facade` - headless
  fallbacks.
- `s32ct-ivt-live` - the IVT tool over the same JSON-RPC foundation.
