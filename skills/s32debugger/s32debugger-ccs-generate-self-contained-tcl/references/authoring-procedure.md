# Authoring Procedure

## Table of Contents
- [Script classes](#script-classes)
- [Connection target: Ethernet IP vs USB](#connection-target-ethernet-ip-vs-usb)
- [Capability ladder](#capability-ladder)
- [Mandatory minimal-path rule](#mandatory-minimal-path-rule)
- [Rebuild a chain with delete all](#rebuild-a-chain-with-delete-all)
- [Generic chain Bus error -> dapv6 + Level 2 restart](#generic-chain-bus-error---dapv6--level-2-restart)
- [Chain tokens are KB/data-driven - do not invent them](#chain-tokens-are-kbdata-driven---do-not-invent-them)
- [Resolve the DAP variant](#resolve-the-dap-variant)
- [Resolve the chain position before per-core operations](#resolve-the-chain-position-before-per-core-operations)
- [Set endianness before register/memory access](#set-endianness-before-registermemory-access)
- [Resolve register names before per-core register access](#resolve-register-names-before-per-core-register-access)
- [Capture-aware script authoring](#capture-aware-script-authoring)
- [Generation rules](#generation-rules)
- [Class guidance](#class-guidance)

## Script classes

Choose exactly one:
- generic discovery
- attach-ready
- family-specific attach/core-status sanity
- needs initialization
- post-GDB-failure sanity

## Connection target: Ethernet IP vs USB

The connection string for `config cc s32dbg...` depends on the transport:
- Ethernet: `config cc s32dbg:<probe-ip>` - the probe's IP address follows the
  colon.
- USB, single probe (default): `config cc s32dbg` - no colon and no value; the
  one attached probe is selected automatically.
- USB, multiple probes: `config cc s32dbg:<probe-mac>` (e.g.
  `config cc s32dbg:00:04:9F:AA:BB:CC`) - the MAC address is required ONLY to
  disambiguate which of several attached USB probes to use.

The `s32dbg` scheme is the same in every case; only whether a value follows the
colon (and what it is) differs. Level 0 probe triage (reachability + telnet
`who`) applies ONLY to IP/Ethernet probes. For any USB connection - the bare
`s32dbg` form or the `s32dbg:<probe-mac>` form - skip Level 0 entirely and begin
at Level 1.

## Capability ladder

### Level 0 (IP/Ethernet probes only; skip for USB)
- probe reachability
- open a telnet session to the probe and issue `who` inside it
- if the `who` output lists a `ccs` process, the probe is busy: stop
- if no `ccs` process appears in the `who` output, the probe is ready: continue
- when connecting over USB (bare `s32dbg` or `s32dbg:<probe-mac>`), this level is
  not applicable: skip it and go straight to Level 1

### Level 1
- `config cc s32dbg:<probe-ip>` (Ethernet),
  `config cc s32dbg` (single USB probe, default), or
  `config cc s32dbg:<probe-mac>` (specific USB probe among several)


### Level 2
- set init action
- `ccs::config_chain {s32cc dap}`
- `display ccs::get_target_info`
- if `display ccs::get_target_info` fails with a "Bus error", the generic chain
  needs the DAP-v6 variant: restart Level 2 from a clean state (`delete all` ->
  re-run `config cc` -> `ccs::config_init_action ...` ->
  `ccs::config_chain {s32cc dapv6}`) and retry `display ccs::get_target_info`
  (see "Generic chain Bus error -> dapv6 + Level 2 restart")


### Level 3
- resolve the DAP variant first (see "Resolve the DAP variant"), then
  `ccs::config_chain {<family> <dap-variant>}`
- no `get_target_info` on the family chain
- do NOT inherit the `dap` token from the Level 2 generic chain; the generic
  `s32cc` chain defaults to `dap`, but the family chain may require `dapv6`
- if this family chain is being built AFTER a prior chain in the same CCS
  session/run (e.g. after generic discovery), issue `delete all` first to clear
  the previous chain and command converters (see "Rebuild a chain with
  delete all")



### Level 4
- `display ccs::all_run_mode` for all-core status
- `display ccs::core_run_mode <core>` only for one-core requests
- keep the scope at status/inspection sanity

### Level 4.5 (required before any per-core operation)
- `display ccs::get_config_chain` to resolve the real chain position of every
  core/subcore before addressing one by index (see "Resolve the chain position
  before per-core operations")

### Level 4.6 (required before any register/memory operation)
- `set ::littleendian(<chain_position>) 1` once per connection, for each chain
  position that will be a subject of a register or memory operation (see "Set
  endianness before register/memory access"). This runs after the position is
  resolved at Level 4.5 and before any Level 5 read/write on that position.

### Level 5
- deeper family-specific attach/init or bring-up behavior (per-core
  `stop_core` / `run_core` / `read_mem` / `write_mem` / `read_reg` /
  `write_reg`), which requires the chain positions resolved at Level 4.5 and,
  for register/memory access, the endianness set at Level 4.6



Stop at the lowest level that answers the request.

## Mandatory minimal-path rule

Generate only the smallest script needed to reach the first sufficient readable
checkpoint.

### Discovery script core

```tcl
config cc s32dbg:<probe-ip>
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32cc dap}
display ccs::get_target_info
quit
```

If `display ccs::get_target_info` fails with a "Bus error" on this generic
chain, the probe/target needs the DAP-v6 variant. Restart Level 2 from a clean
state and retry with `{s32cc dapv6}` (see "Generic chain Bus error -> dapv6 +
Level 2 restart"):

```tcl
delete all
config cc s32dbg:<probe-ip>
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32cc dapv6}
display ccs::get_target_info
quit
```


### Family-status script core

The `<dap-variant>` is `dap` or `dapv6` and MUST be resolved per family (see
"Resolve the DAP variant" below). Do not default it to `dap`.

```tcl
config cc s32dbg:<probe-ip>
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {<family> <dap-variant>}
display ccs::all_run_mode
quit
```

## Rebuild a chain with delete all

CCS keeps the command converters and the configured chain as live state within
a running CCS session. A single self-contained script that configures ONE chain
and exits does not need `delete all`. But any time a NEW chain is built while a
previous chain/connection is still configured in the same CCS session or run,
clear the old state first with:

```tcl
delete all
```

This matters in two situations:

1. The generic-chain Bus error -> dapv6 retry (same CCS run): the failed `dap`
   chain and its command converter must be cleared before re-running
   `config cc` + `ccs::config_chain {s32cc dapv6}`. Without `delete all`, the
   repeated `config cc` accumulates command converters and eventually fails with
   "Maximum number of Command Converters reached", and the new chain does not
   cleanly replace the failed one.
2. Switching from the generic discovery chain to a family chain in the same CCS
   run (common in an interactive session): issue `delete all` before the family
   `config cc` + `ccs::config_chain {<family> <dap-variant>}`.

Required order for a clean rebuild within one CCS session/run:
1. `delete all`
2. `config cc s32dbg:<target>`
3. `ccs::config_init_action 1 2 0 0 0 0`
4. `ccs::config_chain {<chain> <dap-variant>}`
5. the readable checkpoint

In a one-shot self-contained script that ends with `quit`, process exit clears
the state, so a trailing cleanup is not required; the rule is about rebuilding a
chain BEFORE the session ends.

## Generic chain Bus error -> dapv6 + Level 2 restart

The generic `s32cc dap` chain works for most parts, but on some probe/target
combinations `ccs::config_chain {s32cc dap}` succeeds while the first readable
checkpoint `display ccs::get_target_info` fails with a "Bus error". This means
the generic chain also needs the DAP-v6 variant.

`dap` and `dapv6` build the debug chain differently, so switching the variant is
not a live re-tune of the already-configured chain: the Level 2 configuration
must be restarted from a clean state within the same CCS run. Do NOT just re-run
`ccs::config_chain {s32cc dapv6}` on top of the failed `dap` context.

Recovery sequence (interpretation A - same CCS run, re-establish Level 2):
1. Clear the failed chain and its command converter: `delete all`.
2. Re-run the Level 1 probe configuration: `config cc s32dbg:<probe-ip>`.
3. Re-run the init action: `ccs::config_init_action 1 2 0 0 0 0`.
4. Re-run the generic chain with the DAP-v6 token:
   `ccs::config_chain {s32cc dapv6}`.
5. Retry the checkpoint: `display ccs::get_target_info`.

If the retry with `dapv6` still fails, surface the failure rather than guessing;
do not silently fall back to a family chain to mask a generic-chain problem.


Resolution order (stop at the first that yields an answer):
1. Read the target family's init-script header in the KB
   (`knowledge/s32debugger/tcl_scripts/<family>_init*.tcl`, chunk_index 0). The
   header comment block states the exact chain, e.g.
   `ccs::config_chain { s32s250 dapv6 }` or `ccs::config_chain {s32g3 dap}`.
   Use that variant verbatim.
2. If no header is available, apply the family heuristic below.
3. If still ambiguous, surface the uncertainty rather than guessing.

Family heuristic (evidence-backed; verify against the header when possible):
- `dapv6`: RTU-based / newer families - S32N (s32nz / S32N5x, s32n7), S32S
  (S32S250), and other SoCs whose init scripts use large APSEL addresses (e.g.
  `0x5BFE8`, `0x5BE94`, `0x1C20`).
- `dap`: classic families - S32G / S32G3, S32R (S32R41 / S32R47), S32K, SAF86xx,
  and other SoCs whose init scripts use small AP indices (e.g. `0`, `2`, `0xC`).

Quick tell: if the family init sequence selects APs with 4-5 hex-digit
addresses, it is a DAP-v6 part and the chain token is `dapv6`.

## Chain tokens are KB/data-driven - do not invent them

The family chain token passed to `ccs::config_chain {<token> <dap-variant>}` is
a specific supported value, not a free-form family name. Resolve it from the KB
init-script header or the installed CCS data; never invent a token from the
marketing name. Concrete example from real hardware: there is NO `s32n5` token.
The S32N family tokens are `s32n7` and `s32nz`, and S32N55 silicon is reached
with `{s32nz dapv6}`. Guessing `s32n5` yields "no such element in array" (unknown
core token); using `{s32nz dap}` yields "Bus error" / "Initialization sequence
is not found". When a token or its DAP variant is not grounded, surface the
uncertainty instead of guessing.

## Resolve the DAP variant

The family chain (Level 3+) needs the correct DAP variant token. The generic
`s32cc` chain defaults to `dap`, but this default MUST NOT be inherited onto the
family chain: some devices require `dapv6`, and using `dap` on them
produces a "Bus error" while building the debug chain.

## Resolve the chain position before per-core operations

Mandatory precondition: before emitting ANY command that takes a chain position
as an argument, the chain position MUST be derived from
`display ccs::get_config_chain` and MUST NOT be inferred from the output of
`display ccs::all_run_mode`. `all_run_mode` lists only cores and its line order
is not the chain position; using it to pick a position is a defect, not a
shortcut.

Any per-core operation - `ccs::stop_core`, `ccs::run_core`, `ccs::read_mem`,
`ccs::write_mem`, `ccs::read_reg`, `ccs::write_reg`, `ccs::config_template`,
`ccs::core_run_mode` - takes a chain position, NOT a core-enumeration index.
Before emitting any of them, resolve the real positions with:

```tcl
display ccs::get_config_chain
```

Always use the `display ccs::get_config_chain` form, never the bare
`ccs::get_config_chain`. The bare result-returning form returns NUMERIC core
type codes (e.g. `357 312 274 312 274 335 232`), so any attempt to match a core
by its human-readable name against that output fails silently. The `display`
form prints each node with its position AND its readable name (e.g.
`Chain Position 1: Cortex-M7`), which is what the per-core binding requires.

This prints every node on the chain with its position, including SoC / subsystem
/ subcore nodes that are NOT debuggable cores. Use that output to bind each
per-core call to the correct position.


Critical pitfalls this avoids:
- The chain can include non-core nodes (SoC / subsystem / subcore), so the first
  debuggable core is not necessarily at position 0.
- `ccs::all_run_mode` lists ONLY cores, so its printed line order does NOT equal
  the chain position once any non-core node is present. Never derive a per-core
  index from the `all_run_mode` line number.
- Symptom of getting this wrong: per-core calls aimed at a non-core node fail
  with `Unimplemented` or `Invalid parameter`, even though the same command is
  valid on a real core. These errors mean "wrong chain position", not "command
  unsupported by connectionless CCS". Every CCS command is supported under
  `-script`.


Resolution order:
1. Emit `display ccs::get_config_chain` and map names to positions.
2. Cross-check against the family init script (e.g.
   `knowledge/s32debugger/tcl_scripts/<family>.tcl` / `<family>_init.tcl`),
   which encodes the expected position layout (M7 cores first, then subsystem /
   RTU cores at computed offsets).
3. Only then address cores by their resolved positions.

## Set endianness before register/memory access

Mandatory precondition for register/memory work: before ANY register or memory
operation on a core (`ccs::read_reg`, `ccs::write_reg`, `ccs::read_mem`,
`ccs::write_mem`), the target's byte order MUST be declared with:

```tcl
set ::littleendian(<chain_position>) 1
```

Rules:
- `<chain_position>` is the position resolved at Level 4.5 with
  `display ccs::get_config_chain` - never a raw `all_run_mode` line index.
- Issue it ONCE PER CONNECTION for EACH chain position that will be the subject
  of a register or memory operation. It does not need to be repeated before
  every read/write on the same position within the same connection, but each
  new target position needs its own `set ::littleendian(<pos>) 1`.
- Emit it AFTER the position is resolved (Level 4.5) and BEFORE the first
  register/memory access on that position (Level 5).

Ordering for any per-core register/memory work:
1. `display ccs::get_config_chain` -> resolve the real position.
2. `set ::littleendian(<pos>) 1` -> once per connection, per target position.
3. resolve the register name casing (see "Resolve register names before
   per-core register access").
4. then `ccs::read_reg` / `ccs::write_reg` / `ccs::read_mem` / `ccs::write_mem`.

Example (Cortex-M7 at resolved chain position 1, read the PC):
```tcl
display ccs::get_config_chain
set ::littleendian(1) 1
display ccs::read_reg 1 pc 1
```

## Resolve register names before per-core register access

Register names passed to `ccs::read_reg` / `ccs::write_reg` are LOWERCASE and
CASE-SENSITIVE. On Cortex-M cores the valid names include `pc`, `sp`, `lr`,
`r0`-`r15`, `xpsr`, `msp`, `psp`, `primask`, `control`, etc. An uppercase name
such as `PC` fails with "no such element in array" - this means "wrong name
casing", not "register unsupported".

The authoritative name list is the core's template register file, not memory or
guesswork. For Cortex-M cores it is:

```
<install>/S32Debugger/Debugger/Server/CCS/bin/tcortexm.tcl
```

That file defines each register with `addreg`, e.g. `addreg pc ...` at the
lowercase name the runtime expects. For other core types, consult the matching
template register file (e.g. the Cortex-R / Cortex-A template) shipped alongside
`tcortexm.tcl` in the same `CCS/bin` directory.

Resolution order:
1. Identify the target core type from `display ccs::get_config_chain`.
2. Read the register names from that core's template file (`tcortexm.tcl` for
   Cortex-M) rather than assuming casing.
3. Use the exact lowercase name in `ccs::read_reg` / `ccs::write_reg`.

## Capture-aware script authoring


When the requested proof command is display-oriented:
1. keep the mandated command in place
2. avoid replacing it with a non-equivalent helper query
3. if machine capture is needed, add a minimal local `puts` mirror wrapper
4. keep the wrapper narrower than the target command sequence itself

Example use case:
- family status still uses `display ccs::all_run_mode`
- capture support is added around Tcl `puts`, not by changing the checkpoint

## Generation rules

1. Search KB material for CCS syntax, family support, and init examples.
2. Keep the final Tcl self-contained.
3. Source only verified local files; never rely on hidden KB-only paths.
4. Prefer readable `display` output for user-facing query/status steps.
5. Add result/log markers and `catch` around critical operations when they do
   not obscure the first sufficient readable checkpoint.
6. If the requested proof command is result-returning, capture through Tcl
   result assignment.
7. If the requested proof command is display-oriented, preserve it and capture
   the printed output rather than changing the command.
8. Surface uncertainty explicitly instead of guessing.
9. Do not add CLI archaeology, launcher probing, stdin piping, extra logging,
   or lower-level probing before the mandated checkpoint.
10. When a script builds a second chain before it exits (or when the commands
    are driven through an interactive session), precede the new chain with
    `delete all` (see "Rebuild a chain with delete all").

## Class guidance

### Generic discovery
- use `s32cc dap`
- prefer `display ccs::get_target_info`
- if `display ccs::get_target_info` fails with a "Bus error", restart Level 2
  (`delete all` first) and retry with `{s32cc dapv6}` (see "Generic chain Bus
  error -> dapv6 + Level 2 restart")
- do not add `display ccs::get_config_chain` here (it is a status-only class;
  `get_config_chain` is instead required at Level 4.5 before per-core operations
  in bring-up / needs-initialization scripts)



### Attach-ready
- avoid bring-up logic
- use family-specific chain only when justified
- prefer readable status output

### Family-specific sanity
- use known family chain
- resolve the DAP variant per "Resolve the DAP variant" before emitting the
  chain; never inherit `dap` from the generic discovery step
- if the family chain follows a prior chain in the same CCS run, issue
  `delete all` before building it
- prefer `display ccs::all_run_mode`

- do not mix in load/run or full bring-up by default
- treat `ccs::all_run_mode` as display-oriented unless grounded local evidence
  proves it returns the displayed text directly

### Needs initialization
- inline grounded init logic or source a verified local file
- stop if required init behavior cannot be emitted safely

### Post-GDB-failure sanity
- default to the narrowest script: fast probe triage plus generic discovery
- escalate only after generic visibility is proven or explicitly requested
