---
name: s32ct-quadspi-live
description: >
  Drives the QuadSPI tool of a RUNNING NXP S32 Configuration Tools instance
  over its live JSON-RPC methods (`quadspi.*`) via `nxp_s32ct_execute_action`.
  Triggers when the user wants to read or change the QuadSPI configuration
  open in S32CT - list or read QuadSPI registers and bit fields, set a
  register value or one bit field (MCR, SFACR, FLSHCR, ...), read or change a
  QuadSPI general setting, validate, reset to the processor defaults, or
  export the QuadSPI image as binary or C source. Covers the discover -> edit
  -> verify -> export -> save loop, what can and cannot be edited (command
  sequences / LUT are read-only, no binary import), and the JSON-RPC error
  codes of every `quadspi.*` method. Use `s32ct-quadspi-facade` instead when
  no instance is running. Keywords: QuadSPI, quadspi.setRegister,
  quadspi.listRegisters, quadspi.exportImage, bit field, register, live
  session.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  product: s32ct
  depends_on: '[s32ct-live-session]'
  tags: '[s32ct, jsonrpc, live-session, configuration-tools, quadspi, boot-image]'
---

# S32CT QuadSPI - Live JSON-RPC Workflow

The QuadSPI tool of a running S32 Configuration Tools instance publishes 11
`quadspi.*` JSON-RPC methods. The MCP server discovers them and exposes them
as `jsonrpc_live` actions. They act on the configuration currently open in the
instance.

| Part of the configuration | Over JSON-RPC |
|---------------------------|---------------|
| General settings (bool, enum, integer, input file) | Read and write |
| Registers and their bit fields | Read and write |
| Command sequences (LUT) | Read only (`quadspi.listSettings` / `quadspi.getSetting`) |
| Binary import | Not available (the GUI import opens a dialog); use `s32ct-quadspi-facade` `-ImportBin` |

The parameter schemas come from the tool's own `rpc.discover`. The session
rules (instance discovery, `live_surface_state`, loading and saving the
`.mex`) are in `s32ct-live-session`.

## When to use

Use this skill when:
- The user wants to inspect or edit the QuadSPI registers, bit fields or
  general settings of the configuration open in S32CT.
- The user wants to validate the QuadSPI configuration or export the image as
  binary or C source from the running instance.
- The task is several edits that must be verified one after the other.

Do **not** use this skill for:
- Work with no instance running, a batch / CI export, or a binary import ->
  use `s32ct-quadspi-facade`.
- Editing the command sequences (LUT) -> use the QuadSPI view of S32CT.
- The IVT pointer that places the QuadSPI parameters in the boot image -> use
  `s32ct-ivt-live`.

## Available Capabilities

| Type | Name | Invocation |
|------|------|------------|
| MCP tool | `nxp_s32ct_search_actions` | `nxp_s32ct_search_actions(query="^quadspi\\.", strategy="regex", limit=20)` |
| MCP tool | `nxp_s32ct_execute_action` | `nxp_s32ct_execute_action(action_name="quadspi.getImage", params={})` |
| Resource | `skill://nxp_s32ct/s32ct-quadspi-live` | Auto-loaded on trigger |

## Methods

`*` = required parameter.

| Method | Parameters | Purpose |
|--------|------------|---------|
| `quadspi.getImage` | - | `generalSettings`, `sequences`, `registers`, `visibleRegisters`, `viewOpen`, `defaultFileNames`, problem summary |
| `quadspi.listRegisters` | `includeBitfields`, `includeHidden` | Registers in model order (by default only the visible ones) |
| `quadspi.getRegister` | `name`* | One register with its bit fields (name is case-insensitive) |
| `quadspi.setRegister` | `name`*, `value`*, `bitfield` | Set the register value, or one bit field when `bitfield` is given |
| `quadspi.listSettings` | `scope`, `filter`, `kind`, `includeHidden` | General settings (editable) and command sequence settings (read-only), flat list |
| `quadspi.getSetting` | `id`*, `scope` | One setting with its children |
| `quadspi.setSetting` | `id`*, `value`*, `scope` | Write one general setting (GUI write path) |
| `quadspi.resetToDefault` | - | Reset to the processor defaults ('Reset to Processor Defaults' without the dialog) |
| `quadspi.validate` | - | Run the validation and return the problems |
| `quadspi.listProblems` | `minLevel`, `resource` | Current problems, without re-running validation |
| `quadspi.exportImage` | `path`*, `format` | Export `binary` (default), `c`, or `all` (C then binary) |

### Values

- Register `value`: decimal or `0x` hexadecimal, as a JSON string or integer.
- Bit field `value`: decimal, `0x` hexadecimal or `0b` binary; it must fit in
  the bit field `width`. Results return bit field values as binary strings
  (`"1"`, `"0101"`) and register values as returned by the model, so compare
  register values as numbers.
- A register write updates its bit fields; a bit field write recalculates the
  register. When a register value has an error-level problem, the bit fields
  are left unchanged, as in the GUI.
- A disabled bit field (`enabled: false` in `quadspi.getRegister`) cannot be
  written (`SETTING_NOT_ENABLED`); the general settings decide which bit
  fields are enabled.
- Reserved, read-only or out-of-range bits are accepted and reported as
  problems, as in the GUI. Check `problems.errors` after each write.

## Quickstart

### 1. Confirm the QuadSPI methods are live

```python
nxp_s32ct_search_actions(query="^quadspi\\.", strategy="regex", limit=20)
nxp_s32ct_execute_action(action_name="framework.loadMex", params={"path": "<absolute>/project.mex"})  # if not open yet
nxp_s32ct_execute_action(action_name="quadspi.getImage", params={})
```

If no `quadspi.*` action is listed, the instance is older than the QuadSPI
JSON-RPC API or no instance answers: see `s32ct-live-session` or use the
facade.

### 2. Discover before writing

```python
nxp_s32ct_execute_action(action_name="quadspi.listRegisters", params={"includeBitfields": True})
nxp_s32ct_execute_action(action_name="quadspi.listSettings", params={"kind": "bool"})
```

Take register names, bit field names and widths, and setting ids from these
results; do not guess them.

### 3. Edit

```python
nxp_s32ct_execute_action(action_name="quadspi.setRegister", params={"name": "SFACR", "bitfield": "BYTE_SWAP", "value": "0b1"})
nxp_s32ct_execute_action(action_name="quadspi.setRegister", params={"name": "SFACR", "value": "0x20000"})
nxp_s32ct_execute_action(action_name="quadspi.setSetting", params={"id": "<id from listSettings>", "value": True})
```

`quadspi.setRegister` returns `success`, `register` (the new value),
`previousValue` (register write) or `bitfields: [{name, value,
previousValue, ...}]` (bit field write), and `problems: {errors, warnings}`.
`quadspi.setSetting` returns `previousValue` and `value`. A general setting
change can change which registers are visible and which bit fields are
enabled; read them again after it.

### 4. Verify

```python
nxp_s32ct_execute_action(action_name="quadspi.validate", params={})
```

The result is `{valid, count, errors, warnings, problems: [{severity,
resource, message, type}]}`. An invalid configuration is a normal result, not
an error. Without an open QuadSPI view (`viewOpen: false`, for example
`-serverMode`), the validation runs the GUI checks on the model: general
settings, visible registers and bit fields, command sequences. With a view
open, the problems kept by the view are returned.

### 5. Export and save

```python
nxp_s32ct_execute_action(action_name="quadspi.exportImage", params={"path": "<out dir>", "format": "all"})
nxp_s32ct_execute_action(action_name="framework.saveMex", params={})
```

- `path` may be a file or an existing folder. For a folder the default names
  from `quadspi.getImage` `defaultFileNames` are added (`quadspiBinaryImage`,
  `quadspiCImage.c`).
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
| -32602 | `INVALID_PARAMS` | Missing `value`, unknown `format` (`details.data.possibleValues`), unknown `minLevel` | Fix the params |
| -32001 | `INSTANCE_NOT_FOUND` | Unknown setting `scope` (only `image` exists) | Omit `scope` |
| -32002 | `PATH_NOT_FOUND` | Unknown register (`details.data.hint`), bit field or setting id | Re-read `quadspi.listRegisters` / `quadspi.listSettings` |
| -32006 | `VALUE_NOT_PARSEABLE` | Register value not an integer, bit field value not an integer or wider than the bit field, bool / integer setting value not parseable | Use decimal, `0x` or `0b` literals within the width |
| -32007 | `VALUE_NOT_IN_ENUM` | Unknown enum setting value | Pick from the setting's `possibleValues` |
| -32008 | `SETTING_NOT_ENABLED` | Bit field or setting disabled by the current settings | Change the controlling general setting first |
| -32010 | `OPERATION_REJECTED` | No configuration or QuadSPI tool disabled, command sequence setting (read-only), input file path not valid, export blocked by problems, output file cannot be written | Read the message and `details.data` |

## Guardrails

**Scope**
- Only drives the QuadSPI tool of a running S32CT instance. Does not program
  devices or flash memories; it produces image files.

**Destructive actions - confirm before calling**
- `quadspi.resetToDefault` resets every register and setting to the
  processor defaults.
- `quadspi.exportImage` overwrites files at `path`.

**Mode hygiene**
- Do not mix these live calls with `s32ct.configure_quadspi` runs on the same
  project in one task; pick one mode.

**Refuse-and-escalate**
- No `quadspi.*` action in the catalog -> say which port was queried and
  offer `s32ct-quadspi-facade`.
- A request to edit a command sequence or import a binary over JSON-RPC ->
  explain it is not available and offer the GUI or the facade.

## Validation loop

1. `quadspi.getImage` succeeds on the open configuration.
2. Each write returns the requested value and no new `problems.errors`.
3. `quadspi.validate` returns `valid: true`, or only problems the user
   accepted.
4. The export returns the written `path` / `files` and the files exist.
5. `framework.saveMex` was called if the user wants to keep the changes.

## Out of scope

- Starting S32CT - see `s32ct-live-session` (`s32ct.server_start`).
- Headless batch work and binary import - see `s32ct-quadspi-facade`.
- IVT pointers and blob images - see `s32ct-ivt-live`.

## See Also

- `s32ct-live-session` - session rules shared by all live methods.
- `s32ct-quadspi-facade` - headless fallback.
- `s32ct-ivt-live`, `s32ct-dcd-live` - the other boot tools over the same
  JSON-RPC foundation.
