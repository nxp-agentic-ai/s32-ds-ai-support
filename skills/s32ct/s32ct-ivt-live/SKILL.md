---
name: s32ct-ivt-live
description: >
  Drives the IVT (Image Vector Table) tool of a RUNNING NXP S32 Configuration
  Tools instance over its live JSON-RPC methods (`ivt.*`) via
  `nxp_s32ct_execute_action`. Triggers when the user wants to read or change
  the IVT of the configuration open in S32CT - list or move boot pointers
  (DCD, HSE, application bootloader, custom pointers), lock / reserve a
  pointer, set its size or file path, change an IVT image setting, import an
  IVT binary or a blob image, validate the IVT, or export the IVT image
  (binary / C), the blob image, or the binaries of the configured segments.
  Covers the discover -> edit -> verify -> export -> save loop and the
  JSON-RPC error codes of every `ivt.*` method. Use `s32ct-ivt-facade`
  instead when no instance is running (headless `s32ct.configure_ivt`).
  Keywords: IVT, ivt.listPointers, ivt.setPointer, ivt.importBlobImage,
  ivt.exportBlobImage, ivt.exportIvtImage, boot image, blob, live session.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  product: s32ct
  depends_on: '[s32ct-live-session]'
  tags: '[s32ct, jsonrpc, live-session, configuration-tools, ivt, boot-image]'
---

# S32CT IVT - Live JSON-RPC Workflow

The IVT tool of a running S32 Configuration Tools instance publishes 13
`ivt.*` JSON-RPC methods. The MCP server discovers them and exposes them as
`jsonrpc_live` actions next to the headless `s32ct.*` ones. They act on the
IVT of the configuration currently open in the instance.

The parameter schemas come from the tool's own `rpc.discover`; read them with
`nxp_s32ct_search_actions`. This skill adds what the schemas cannot say: the
order of the calls, which method to use for what, and how to read the errors.
The session rules (instance discovery, `live_surface_state`, loading and
saving the `.mex`) are in `s32ct-live-session`.

## When to use

Use this skill when:
- The user wants to inspect or change the IVT of the configuration open in
  S32CT: pointer addresses, sizes, file paths, reserved / locked state, or an
  IVT image setting (boot target, secured boot, backup image, ...).
- The user wants to import an IVT binary or a blob image into the open
  configuration, or export the IVT image, the blob image or the segment
  binaries from it.
- The task is several IVT edits that must be verified one after the other.

Do **not** use this skill for:
- Work with no instance running, or a batch / CI regeneration -> use
  `s32ct-ivt-facade` (`s32ct.configure_ivt`).
- Building a bootable blob from raw application binaries with coordinated
  `.mex` edits -> use `s32ct-ivt-build-blob`.
- Flashing the produced image -> use the S32 Flash Tool skills.

## Available Capabilities

| Type | Name | Invocation |
|------|------|------------|
| MCP tool | `nxp_s32ct_search_actions` | `nxp_s32ct_search_actions(query="^ivt\\.", strategy="regex", limit=20)` |
| MCP tool | `nxp_s32ct_execute_action` | `nxp_s32ct_execute_action(action_name="ivt.listPointers", params={})` |
| Resource | `skill://nxp_s32ct/s32ct-ivt-live` | Auto-loaded on trigger |

## Methods

`*` = required parameter.

| Method | Parameters | Purpose |
|--------|------------|---------|
| `ivt.listPointers` | - | Pointers (standard and custom) in pointer-table order: `name`, `kind`, `address`, `size`, `reserved`, `locked`, `filePath`, `visible`, `unmodifiable` |
| `ivt.setPointer` | `pointer` or `pointers`, `address`, `size`, `filePath`, `reserved`, `locked` | Change one or several pointers (CLI `-SetReserved`, ...) |
| `ivt.listSettings` | `scope`, `filter`, `kind`, `includeHidden` | Settings tree of `scope`: `image` (default) or a pointer name |
| `ivt.getSetting` | `id`*, `scope` | One setting (value, constraints, children); searched in the image and every pointer |
| `ivt.setSetting` | `id`*, `value`*, `scope` | Write one IVT **image** setting (GUI write path) |
| `ivt.importIvtImage` | `path`* | Import an IVT binary image |
| `ivt.importBlobImage` | `path`*, `blobOffset`, `bootDevice`, `pointersPath`, `customPointersAddrs`, `useCustomPointersFromTool`, `customPointersMex` | Import a blob image (CLI `-ImportBlob`, no dialogs) |
| `ivt.exportIvtImage` | `path`*, `format` | Export the IVT image, `binary` (default) or `c` |
| `ivt.exportBlobImage` | `path`*, `unmodifiedSegments` | Export the blob image (CLI `-ExportBlob`) |
| `ivt.exportConfiguredFilepaths` | `path`* | Export the binary of every segment that has a file path into a folder |
| `ivt.validate` | - | Run the IVT validation and return the problems |
| `ivt.listProblems` | `minLevel`, `resource` | Current problems, without re-running validation |
| `ivt.resetToDefault` | - | Reset the IVT to the processor defaults |

## Quickstart

### 1. Confirm the IVT methods are live

```python
nxp_s32ct_search_actions(query="^ivt\\.", strategy="regex", limit=20)
```

The `ivt.*` actions must be listed with `execution_mode: jsonrpc_live`. If
none are listed, the instance is older than the IVT JSON-RPC API or no
instance answers: see `s32ct-live-session` (`live_surface_state`) or fall back
to `s32ct-ivt-facade`.

### 2. Open the configuration

```python
nxp_s32ct_execute_action(action_name="framework.loadMex", params={"path": "<absolute>/project.mex"})
```

Skip this when the user's configuration is already open. Every `ivt.*` method
needs an open configuration with the IVT tool enabled; otherwise it fails with
`OPERATION_REJECTED`.

### 3. Discover before writing

```python
nxp_s32ct_execute_action(action_name="ivt.listPointers", params={})
nxp_s32ct_execute_action(action_name="ivt.listSettings", params={"scope": "image"})
```

Take pointer names and setting ids from these results; do not guess them.
Pointer names are matched ignoring case.

### 4. Edit

```python
# Unlock a pointer and move it in one request.
nxp_s32ct_execute_action(
    action_name="ivt.setPointer",
    params={"pointer": "DCD", "locked": False, "address": "0x34001000"},
)
# Same change on several pointers.
nxp_s32ct_execute_action(
    action_name="ivt.setPointer",
    params={"pointers": ["DCD", "HSE"], "reserved": True},
)
# An IVT image setting (id from ivt.listSettings / ivt.getSetting).
nxp_s32ct_execute_action(action_name="ivt.setSetting", params={"id": "<setting id>", "value": True})
```

`ivt.setPointer` can succeed partly. Always read the result:
`{success, updated: [...], failed: [{name, property, message}]}`. A request
that moves a locked pointer returns `success: false` with an `address` entry in
`failed` and leaves the address unchanged. Unlock it first (`locked: false`),
in the same request or before.

`ivt.setSetting` writes image settings only. Pointer properties are read-only
through it (`OPERATION_REJECTED`); use `ivt.setPointer` for them.

### 5. Import (optional)

```python
nxp_s32ct_execute_action(action_name="ivt.importIvtImage", params={"path": "<absolute>/ivt.bin"})
nxp_s32ct_execute_action(
    action_name="ivt.importBlobImage",
    params={"path": "<absolute>/app.blob", "pointersPath": "<existing folder>"},
)
```

An import replaces the pointers of the open configuration. `pointersPath` must
be an existing folder; the segment binaries are written there.

### 6. Verify

```python
nxp_s32ct_execute_action(action_name="ivt.validate", params={})
```

The result is `{valid, count, errors, warnings, problems: [{severity, resource,
message, type}]}`. An invalid configuration is a normal result, not an error.
Use `ivt.listProblems` with `minLevel` (for example `"Error"`) to read the
current problems without running the validation again.

### 7. Export and save

```python
nxp_s32ct_execute_action(action_name="ivt.exportIvtImage", params={"path": "<out dir>", "format": "binary"})
nxp_s32ct_execute_action(action_name="ivt.exportBlobImage", params={"path": "<out dir>"})
nxp_s32ct_execute_action(action_name="ivt.exportConfiguredFilepaths", params={"path": "<existing out dir>"})
nxp_s32ct_execute_action(action_name="framework.saveMex", params={})
```

- `path` may be a file or an existing folder. For a folder the tool's default
  file name is added; the result returns the written `path`.
- `ivt.exportConfiguredFilepaths` needs an existing folder and returns
  `{exported, failed, notProvided}`: segment names, including `IVT Image`.
- Every export validates first. With an error-level problem it is rejected
  with `OPERATION_REJECTED` and the problems in `error.details.data.problems`;
  nothing is written. Fix the problems, then export again.
- Edits stay unsaved until `framework.saveMex`.

## Errors

A failed S32CT call comes back as `success: false` with
`error.message == "IDE_CALL_FAILED"`; the S32CT code is in
`error.details.code` and its data in `error.details.data`. A missing required
or unknown parameter is rejected by the MCP before the call
(`error.message == "INVALID_PARAMS"`).

| Code | Name | Typical cause | What to do |
|------|------|---------------|------------|
| -32602 | `INVALID_PARAMS` | Missing pointer, no property to set, unknown `format`, `minLevel` or export folder that is a file | Fix the params from the action schema |
| -32001 | `INSTANCE_NOT_FOUND` | Unknown pointer or scope | Pick a name from `details.data.possibleValues` |
| -32002 | `PATH_NOT_FOUND` | Unknown setting id | Re-read `ivt.listSettings` |
| -32006 | `VALUE_NOT_PARSEABLE` | Address, size, `blobOffset` or `customPointersAddrs` is not a number | Use `0x...` or decimal literals |
| -32007 | `VALUE_NOT_IN_ENUM` | Unknown enum label or `bootDevice` | Pick from `details.data.possibleValues` |
| -32008 | `SETTING_NOT_ENABLED` | The setting is disabled by another setting | Enable the controlling setting first |
| -32010 | `OPERATION_REJECTED` | No configuration / IVT disabled, missing input file, image too large, export blocked by problems, pointer setting written through `ivt.setSetting` | Read the message and `details.data` |

## Guardrails

**Scope**
- Only drives the IVT tool of a running S32CT instance. Does not program
  devices; it produces boot image files.

**Destructive actions - confirm before calling**
- `ivt.resetToDefault` discards every IVT change of the open configuration.
- `ivt.importIvtImage` and `ivt.importBlobImage` replace the pointers.
- The exports overwrite files at `path`; `ivt.importBlobImage` with
  `pointersPath` writes the segment binaries into that folder.
- `framework.loadMex` replaces the open configuration (see
  `s32ct-live-session`).

**Mode hygiene**
- Do not mix these live calls with `s32ct.configure_ivt` runs on the same
  project in one task; pick one mode.

**Refuse-and-escalate**
- No `ivt.*` action in the catalog -> say which port was queried and offer
  `s32ct-ivt-facade`.
- `OPERATION_REJECTED` on every method -> the configuration has no IVT tool
  (wrong MCU or tool disabled); report it, do not retry.

## Validation loop

1. The `ivt.*` actions are listed as `jsonrpc_live`.
2. Each write returns the requested value (`ivt.setPointer`: the pointer is in
   `updated` and not in `failed`).
3. `ivt.validate` returns `valid: true`, or only problems the user accepted.
4. The export returns the written `path` and the file exists.
5. `framework.saveMex` was called if the user wants to keep the changes.

## Out of scope

- Starting S32CT - see `s32ct-live-session` (`s32ct.server_start`).
- Headless batch work - see `s32ct-ivt-facade`.
- DCD / DCF / DCA images - see `s32ct-dcd-live`.

## See Also

- `s32ct-live-session` - session rules shared by all live methods.
- `s32ct-ivt-facade` - headless fallback (`s32ct.configure_ivt`).
- `s32ct-ivt-build-blob` - bootable blob from raw application binaries.
- `s32ct-dcd-live` - the DCD tool over the same JSON-RPC foundation.
