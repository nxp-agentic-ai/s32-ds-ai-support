---
name: s32debugger-ccs-generate-self-contained-tcl
description: >
  Generate a self-contained CCS Tcl script for execution by the CCS executable
  (`ccs` on Linux, `ccs.exe` on Windows). Use this
  whenever the user asks for a CCS script to connect to a probe, identify a
  target, get target info, check debug lock state, attach to an already
  initialized SoC, inspect target/core status, do a bring-up-from-reset flow,
  run a minimal CCS sanity check after failed GDB startup, or run a
  family-specific attach/core-status sanity test. Generate the script from the
  confirmed target state: generic discovery, attach-ready, family-specific
  attach/status sanity, needs initialization, or post-GDB-failure isolation,
  while keeping the first readable checkpoint minimal and free of exploratory
  additions.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.0.0"
  product: s32debugger
  tags: '[s32debugger, ccs, generation]'
---

# S32Debugger Generate Self-Contained CCS Tcl

Generate a user-facing CCS Tcl script whose shape matches the confirmed target
state. This skill produces discovery, attach-ready, family-specific sanity,
bring-up, or post-GDB-failure diagnostic Tcl while keeping the result
self-contained, verifiable, and grounded in known CCS syntax and family logic.

## When to use

Use this skill when:
- The user wants a CCS Tcl script for probe connection, target discovery,
  attach, status, or bring-up.
- The user wants a minimal CCS sanity script after a failed GDB flow.
- The user wants a family-specific attach/core-status sanity script without
  immediately mixing in load/run or full bring-up behavior.

Do **not** use this skill for:
- Routing/classifying CCS requests; use `s32debugger-ccs-execution-router`.
- Executing the script and reporting runtime evidence; use
  `s32debugger-ccs-run-tcl-script`.
- Driving a persistent, interactive CCS session (start once, send many commands
  over the bridge); use `s32debugger-ccs-interactive-session`. The syntax rules
  below still apply to the commands that session sends.

## Quickstart

### 1. Mandatory reference read

Before using this skill, read:
- `references/authoring-procedure.md`
- `references/examples.md`

Do not continue until those files have been reviewed.

### 2. Confirm the script class from the target state

```
Classes: generic discovery | attach-ready | family-specific sanity |
         needs initialization | post-GDB-failure sanity
Input:   connection target (probe IP, bare USB, or USB MAC), family/device,
         target state, desired action
Output:  one script shape with no hidden assumptions
```

The connection form depends on the transport:
- Ethernet: `config cc s32dbg:<probe-ip>` - the probe's IP address.
- USB, single probe (default): `config cc s32dbg` - no colon and no value; the
  one attached probe is selected automatically.
- USB, multiple probes: `config cc s32dbg:<probe-mac>` (e.g.
  `config cc s32dbg:00:04:9F:AA:BB:CC`) - the MAC address is required only to
  disambiguate which of several attached USB probes to use.

The `s32dbg` scheme is identical in every case; only whether a value follows the
colon (and what it is) differs.

### 3. Build only the required CCS depth

```
L0-L2: fast probe triage -> config cc -> generic s32cc dap -> get_target_info
       (on a "Bus error" from get_target_info, delete all, then restart L2 with
       s32cc dapv6)
L3-L4: family-specific chain -> readable core-status sanity
L5:    deeper attach/init or bring-up behavior
```

L0 probe triage (reachability + telnet `who`) applies only when the connection
target is an IP/Ethernet probe. When connecting over USB - whether the bare
`config cc s32dbg` (single probe) or `config cc s32dbg:<probe-mac>` (specific
probe among several) - skip L0 entirely and start at L1.



### 4. Classify the checkpoint output style before generating capture logic

```
Result-returning:       capture with `set x [command]`
Display/print-oriented: preserve checkpoint and capture printed output
Default:                treat `ccs::all_run_mode` as display-oriented
```

### 5. Emit a self-verifying Tcl artifact

```
Include: readable display output, result/log markers, catch around critical ops
Verify:  script proves probe config, chain config, and requested status/result
```

## Guardrails

**Mandatory reference rule**
- Read the listed reference files before selecting a branch, generating output,
  or producing the final answer.
- Treat the references as part of the skill, not as optional supplemental
  notes.

**Scope**
- Generate CCS Tcl only; do not execute it here.
- Match the output strictly to the confirmed class: generic discovery,
  attach-ready, family-specific attach/core-status sanity, needs
  initialization, or post-GDB-failure isolation.
- Keep the final script user-facing and self-contained.
- For family-specific attach or init behavior, rely on the knowledge DB rather
  than invented syntax, guessed family support, or hidden KB-only paths.
- Keep the first readable checkpoint minimal and on the correct chain.
- Preserve the mandated checkpoint command even when a different capture method
  is needed.

**Destructive actions**
- Default to the smallest script that answers the user's request.
- If the generated workflow will later start the CCS executable (`ccs` /
  `ccs.exe`), make it easy for the
  execution flow to terminate that process unless the user explicitly wants it
  kept open.
- If a telnet `who` shows a `ccs` process on the probe, generate a hard-stop
  behavior rather than retry loops; if no `ccs` process is present, the probe is
  ready.
- When the script builds a second chain before it exits (dapv6 retry, or
  switching the generic chain to a family chain), precede the new chain with
  `delete all` to clear the previous chain and command converters.

**Refuse-and-escalate**
- If target state is unclear, ask whether the script is for generic discovery,
  attach-ready control, family-specific attach/status sanity, bring-up from
  reset, or post-GDB-failure isolation.
- If required family init logic cannot be grounded in KB evidence or verified
  local files, stop instead of inventing it.
- If a family chain token or its DAP variant is not grounded in the KB /
  installed CCS data, surface the uncertainty rather than inventing a token from
  the marketing name (e.g. there is no `s32n5` token; S32N uses `s32n7` /
  `s32nz`).
- If early probe triage is impossible and probe connect later fails, require
  telnet `who` as fallback before deeper diagnosis.
- If a failed GDB flow has not yet proven lower layers, keep the first CCS
  diagnostic script at generic discovery scope unless explicit evidence justifies
  escalation.
- If machine-readable proof is required for a display-oriented command, add a
  narrow output mirror rather than changing the target sequence.

**Resource limits**
- Build only the minimum capability ladder depth required by the request.
- Keep placeholders explicit; do not silently guess chain tokens, core indices,
  or init sequences.

**Do**
- Choose the connection form by transport: `s32dbg:<probe-ip>` for IP/Ethernet
  probes; the bare `s32dbg` for a single USB probe; `s32dbg:<probe-mac>` only to
  disambiguate when multiple USB probes are attached.
- Skip the L0 reachability + telnet `who` triage for any USB connection (bare
  `s32dbg` or `s32dbg:<probe-mac>`); that triage applies only to IP/Ethernet
  probes.

- Prefer human-readable `display` forms for user-facing query and status output.
- Use `display ccs::all_run_mode` by default for all-core status requests on a
  configured family chain.
- Resolve the DAP variant (`dap` vs `dapv6`) per family before emitting a
  family chain (see `references/authoring-procedure.md` -> "Resolve the DAP
  variant").
- Issue `delete all` before building a new chain whenever a previous chain is
  still configured in the same CCS run (dapv6 retry, or generic->family switch;
  see `references/authoring-procedure.md` -> "Rebuild a chain with delete all").
- Handle the generic-chain Bus error: if `display ccs::get_target_info` on the
  generic `{s32cc dap}` chain fails with a "Bus error", `delete all`, restart
  Level 2 from a clean state and retry with `{s32cc dapv6}` (see
  `references/authoring-procedure.md` -> "Generic chain Bus error -> dapv6 +
  Level 2 restart").

- Before emitting ANY command that takes a chain position as an argument
  (per-core `stop_core` / `run_core` / `read_mem` / `write_mem` / `read_reg` /
  `write_reg` / `core_run_mode` / `config_template`), resolve the position with
  `display ccs::get_config_chain` (the `display` form, never the bare one); the
  position MUST NOT be inferred from `display ccs::all_run_mode` line order (see
  `references/authoring-procedure.md` -> "Resolve the chain position before
  per-core operations").
- Before ANY register or memory operation, emit
  `set ::littleendian(<chain_position>) 1` once per connection for each target
  chain position (see `references/authoring-procedure.md` -> "Set endianness
  before register/memory access").
- Before emitting `ccs::read_reg` / `ccs::write_reg`, use the exact lowercase
  register name from the core template file (`pc`, not `PC`; see
  `references/authoring-procedure.md` -> "Resolve register names before
  per-core register access").


- Add Tcl-side output capture only when the requested proof command is display-
  oriented and machine-readable evidence is required.


**Do not**
- Add `display ccs::get_config_chain` to the generic `s32cc dap` discovery
  pattern.
- Use `get_target_info` on family-specific chains.
- Invent a family chain token from the marketing name (e.g. `s32n5`); use the
  grounded token (`s32n7` / `s32nz` for S32N).
- Build a second chain in the same CCS run without `delete all` first.
- Replace `display ccs::all_run_mode` with a different query only to simplify
  capture.
- Mix the first post-GDB-failure sanity script with ELF load, run control, or
  full bring-up logic.
- Add help probing, stdin-feed patterns, or exploratory wrappers before the
  first sufficient readable checkpoint.

## Validation loop
0. Confirm the required reference files were reviewed before executing the
   workflow or finalizing the answer.
1. Confirm target state and script class are aligned.
2. Verify the transport form is correct (`s32dbg:<probe-ip>` for Ethernet, bare
   `s32dbg` for a single USB probe, or `s32dbg:<probe-mac>` for a specific USB
   probe among several) and the fast path is modeled when connecting to an
   IP/Ethernet probe: reachability, then a telnet session running `who` (a `ccs`
   process in the output means busy; none means ready), then CCS connection. For
   any USB target (bare or MAC), verify the L0 triage is skipped.

3. Verify the capability ladder depth matches the request: generic discovery,
   family-specific sanity, or bring-up.
4. Verify readable evidence is built in: `display` output where appropriate,
   result/log markers, and `catch` around critical steps.
5. Verify no hidden KB-only source path or unverified helper-proc dependency
   remains in the emitted user-facing script.
6. Verify the first readable checkpoint is the smallest sufficient one and is
   bound to the correct chain.
7. If a second chain is built before the script exits, verify it is preceded by
   `delete all`.
8. If machine-readable capture is required, verify the generated capture method
   matches the checkpoint type: Tcl result for result-returning commands,
   printed-output capture for display-oriented commands.
9. Return assumptions, the generated Tcl, what was inlined vs adapted, and a
   short verification checklist.

## Out of scope

- Executing the Tcl and interpreting runtime evidence.
- Routing between CCS workflows before the target state is classified.
- Driving a persistent interactive CCS session (see
  `s32debugger-ccs-interactive-session`).
- Treating family-specific core-status sanity as proof of load/run, breakpoint,
  reset policy, or full bring-up behavior.
- Inventing unsupported CCS syntax or family initialization sequences.

## See Also

- `references/authoring-procedure.md` - script classes, capability ladder,
  capture-aware script authoring, and self-contained generation rules.
- `references/examples.md` - trigger examples, anti-patterns, and verification
  cues.
- Related skills: `s32debugger-ccs-execution-router`,
  `s32debugger-ccs-run-tcl-script`, `s32debugger-ccs-interactive-session`,
  `s32debugger-error-resolution`
