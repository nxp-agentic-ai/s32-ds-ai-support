---
name: s32trace-run-capture
description: >
  Use this skill whenever the user wants to run an S32Trace capture from the
  command line without opening the S32Trace or S32 Design Studio GUI: arm or
  start trace generators on a live target, read the raw trace buffer off the
  target, stop/disable trace generators, decode a raw capture into the
  Trace-view CSV, or check whether a capture is currently active. Wraps the
  native tc2.config, tmc.probe.armv8, and tc2.decoder command-line tools
  shipped with S32 Design Studio.
  Trigger phrases: "start a trace capture", "arm the trace generators",
  "capture trace from the command line", "read the trace buffer", "probe the
  target for trace data", "stop the trace capture", "decode this raw trace
  capture", "convert trace.dat to CSV", "is a capture currently running",
  "run S32Trace headlessly", "capture without opening S32Trace GUI".
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  product: s32trace
  tags: '[s32trace, capture, tc2.config, tmc.probe, tc2.decoder, headless, cli]'
---

# S32Trace Headless Capture Control

Runs an S32Trace capture end-to-end from the command line by wrapping the
native `tc2.config`, `tmc.probe.armv8`, and `tc2.decoder` executables shipped
with S32 Design Studio. No S32Trace or S32 Design Studio GUI interaction is
required.

## When to use

Trigger this skill when the user wants to:
- arm/start trace generators on a live target (mirrors the GUI's "Start Trace"
  button)
- read the raw trace buffer off the target after the program under test has
  run
- stop/disable trace generators (mirrors the GUI's "Stop Trace" button)
- decode a raw capture into the Trace-view CSV consumed by `analysis.*`
- check whether a capture is currently active on this server

Do not use this skill to create or edit the S32Trace configuration XML (use
`s32trace-create-configuration`), to analyze an already-decoded CSV (use
`s32trace-analyze-trace` or its siblings), or to run/flash/debug the program
under test (use the `s32debugger-*` skills).

## Available Capabilities

| Type | Name | Purpose |
|------|------|---------|
| MCP tool | `search_actions` | discover available actions, their input schemas, and descriptions |
| MCP tool | `execute_action` | validated dispatcher -- pass `action_name` + action-specific `params` |

All capture operations are routed through `execute_action`:

| Action name | Required params | Optional params |
|---|---|---|
| `capture.start` | `config_path` | `s32ds_installation_path`, `timeout_s` |
| `capture.probe` | `config_path`, `output_file` | `s32ds_installation_path`, `timeout_s` |
| `capture.stop` | -- | `s32ds_installation_path`, `timeout_s` |
| `capture.decode` | `input_file`, `output_file`, `tc2_xml` | `s32ds_installation_path`, `timeout_s` |
| `capture.status` | -- | -- |

Call `search_actions` first (or with a focused query such as `"capture
start"`) to get the full parameter documentation before calling
`execute_action`.

## Typical workflow

```
configurator.create_from_template -> configure_* edits  (build the config XML
                                       -- see s32trace-create-configuration)
  -> capture.start      (tc2.config -c <config_path> -- arms the target)
  -> run the program under test       (e.g. via mcp_s32debugger or S32DS)
  -> capture.probe      (tmc.probe.armv8 -c <config_path> -o <output_file>)
  -> capture.stop       (tc2.config -d -- disables all generators)
  -> capture.decode     (tc2.decoder -i <raw> -o <csv> -t <tc2_xml>)
  -> analysis.load_trace (load the decoded CSV + ELF -- see s32trace-analyze-trace)
```

`capture.start` and `capture.probe` both use the same `config_path`.
`capture.decode`'s `tc2_xml` parameter is the platform configuration XML --
normally the same config file used for `capture.start`/`capture.probe` unless
the user has a dedicated platform XML.

## Quickstart

1. Call `search_actions(query="capture start")` to confirm the action name and
   input schema.
2. Confirm `config_path` with the user -- an existing S32Trace config XML
   produced by `s32trace-create-configuration` (or an existing saved config).
   Never invent this path.
3. Call `execute_action(action_name="capture.start", params={"config_path": ...})`.
   Check `success: true` before proceeding.
4. Instruct the user to run the program under test (or hand off to a
   `s32debugger-*` skill) before continuing.
5. Call `execute_action(action_name="capture.probe", params={"config_path": ..., "output_file": ...})`
   to read the raw buffer. Record `output_file` for the decode step.
6. Call `execute_action(action_name="capture.stop")` to disable the generators.
7. Call `execute_action(action_name="capture.decode", params={"input_file": <output_file from step 5>, "output_file": ..., "tc2_xml": <config_path>})`.
8. Hand the decoded CSV + matching ELF to `analysis.load_trace` (see
   `s32trace-analyze-trace`) to continue with analysis.

## Workflow

1. **Confirm the config file.** `config_path` must already exist (built via
   `s32trace-create-configuration`). Never guess or fabricate this path --
   ask the user if it is not provided.

2. **Arm the target.** Call
   `execute_action(action_name="capture.start", params={"config_path": <config_path>})`.
   Verify `success: true`. If `success: false`, report `stderr` verbatim;
   common causes are an unreachable GTA/CCS target-access endpoint or an
   invalid config.

3. **Run the program under test.** This skill does not run or flash the
   program -- hand off to a `s32debugger-*` skill, or ask the user to run it
   externally, then wait for confirmation that the run has completed (or hit
   a breakpoint) before continuing.

4. **Read the raw trace buffer.** Call
   `execute_action(action_name="capture.probe", params={"config_path": <config_path>, "output_file": <raw_path>})`.
   Choose `output_file` under a working/output directory the user has
   confirmed (e.g. next to the config, or the config's "Results Output
   Folder" from `configurator.describe_trace_flow`). Verify `success: true`.

5. **Stop the capture.** Call
   `execute_action(action_name="capture.stop")`. This is idempotent and safe
   to call even if nothing is currently active -- call it once the raw buffer
   has been read (step 4), since stopping disables the generators.

6. **Decode the raw capture.** Call
   `execute_action(action_name="capture.decode", params={"input_file": <raw_path>, "output_file": <csv_path>, "tc2_xml": <config_path>})`.
   Place `output_file` at `<Results Output Folder>/<name>/<name>.csv` so it
   lines up with the layout `analysis.load_trace` expects. Verify
   `decoded_csv_exists: true` in the result.

7. **Hand off to analysis.** Once `capture.decode` succeeds, direct the user
   (or continue, if asked) into `s32trace-analyze-trace` with the produced
   CSV and the matching ELF.

## Guardrails

**Scope**
- `capture.*` actions only invoke the native `tc2.config` / `tmc.probe.armv8`
  / `tc2.decoder` executables shipped with S32DS; they never modify the
  S32Trace configuration XML (use `s32trace-create-configuration` for that).
- This skill does not run, flash, or debug the program under test -- hand
  off to a `s32debugger-*` skill or ask the user to run it externally.

**Destructive actions**
- `capture.stop` disables trace generators on the live target. Always call
  `capture.probe` first if the raw buffer has not yet been read -- once
  stopped, the buffer may no longer be readable in the expected state.
- `capture.probe` and `capture.decode` create their output file's parent
  directory if missing and silently replace any existing file at
  `output_file` (the tools themselves do not prompt). Before calling either
  action, check whether `output_file` already exists; if it does, tell the
  user and get explicit confirmation (or choose a new path) before
  proceeding.

**Secrets**
- No secrets or PII are involved; no redaction required.

**OS paths**
- Windows install root example: `C:/NXP/S32DS.3.6.10`
- Linux install root example: `/opt/NXP/S32DS.3.6.10`
- Native tools live under
  `<install>/eclipse/plugins/com.nxp.s32ds.sa.native.<os>.<arch>_<version>/target/bin/`.

**Refuse-and-escalate**
- `capture.start` or `capture.probe` returns `success: false`: report
  `stderr` verbatim. Common cause: the Target Access block's GTA/CCS endpoint
  (configured via `configurator.set_target_access`) is unreachable -- verify
  the target is connected and the endpoint is correct before retrying.
  Do not retry blindly more than once without changing something.
- `capture.decode` raises a precondition error about a missing input file:
  the raw capture from `capture.probe` either failed or was written to a
  different path -- re-check `output_file` from the `capture.probe` result.
- `decoded_csv_exists: false` after a successful `capture.decode` exit code:
  report this to the user; the decoder may have silently failed to produce
  output for this platform configuration.
- No native trace-tools plugin found under the installation's
  `eclipse/plugins/` folder: S32DS may not be installed, or
  `s32ds_installation_path` points at the wrong root -- ask the user to
  confirm the installation path.

**Resource limits**
- Each `capture.*` subprocess call defaults to a 60-second timeout
  (`timeout_s`). Increase only when the user explicitly expects a longer
  operation (e.g. a very large trace buffer); never silently retry on
  timeout without telling the user.

## Validation loop

1. After `capture.start`, confirm `success: true` before telling the user the
   target is armed.
2. After `capture.probe`, confirm `success: true` and that `output_file`
   exists before calling `capture.stop`.
3. After `capture.decode`, confirm both `success: true` and
   `decoded_csv_exists: true` before handing off to analysis.
4. Pass criterion: a decoded CSV file exists at the expected path and
   `capture.status` (if called) reflects the expected state.

## Out of scope

- Creating or editing the S32Trace configuration XML (use
  `s32trace-create-configuration`).
- Analyzing a decoded CSV (use `s32trace-analyze-trace`,
  `s32trace-analyze-timeline`, `s32trace-analyze-coverage`, or
  `s32trace-analyze-performance`).
- Running, flashing, or debugging the program under test (use the
  `s32debugger-*` skills).
- Installing or updating S32 Design Studio.

## See Also

- `search_actions(query="capture")` -- returns the full parameter schema for
  all 5 `capture.*` actions.
- `s32trace-create-configuration` -- sibling skill that builds the
  `config_path` consumed by `capture.start` / `capture.probe` /
  `capture.decode`.
- `s32trace-analyze-trace` -- sibling skill that consumes the CSV produced by
  `capture.decode`.
