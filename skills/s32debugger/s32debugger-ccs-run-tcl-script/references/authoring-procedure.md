# Execution Procedure

## Table of Contents
- [Resolve paths first](#resolve-paths-first)
- [Connection target: Ethernet IP vs USB](#connection-target-ethernet-ip-vs-usb)
- [Fast probe triage sequence (IP/Ethernet probes only)](#fast-probe-triage-sequence-ipethernet-probes-only)
- [Required launcher form](#required-launcher-form)
- [Launch and proof sequence](#launch-and-proof-sequence)
- [Mandatory checkpoint discipline](#mandatory-checkpoint-discipline)
- [Rebuild a chain with delete all](#rebuild-a-chain-with-delete-all)
- [Output capture procedure](#output-capture-procedure)
- [Ordered proof ladder](#ordered-proof-ladder)
- [Ordered interpretation rules](#ordered-interpretation-rules)
- [Forbidden drift](#forbidden-drift)

## Resolve paths first

1. Use an explicit CCS executable path if the user provided one
   (`ccs` on Linux, `ccs.exe` on Windows).
2. Otherwise derive it from the S32Debugger installation root:
   `<installation_path>/S32Debugger/Debugger/Server/CCS/bin/ccs.exe` (Windows)
   or `<installation_path>/S32Debugger/Debugger/Server/CCS/bin/ccs` (Linux).
3. Verify the Tcl script exists.
4. Verify the output/log destination is writable.
5. Stop immediately if any required path is missing.

## Connection target: Ethernet IP vs USB

The connection string for `config cc s32dbg...` depends on the transport:
- Ethernet: `config cc s32dbg:<probe-ip>` - the probe's IP address follows the
  colon.
- USB, single probe (default): `config cc s32dbg` - no colon and no value; the
  one attached probe is selected automatically.
- USB, multiple probes: `config cc s32dbg:<probe-mac>` (e.g.
  `config cc s32dbg:00:04:9F:AA:BB:CC`) - the MAC address is required ONLY to
  disambiguate which of several attached USB probes to use.

The `s32dbg` scheme is identical in every case; only whether a value follows the
colon (and what it is) differs. The fast probe triage below applies ONLY to
IP/Ethernet probes. For any USB connection - the bare `s32dbg` form or the
`s32dbg:<probe-mac>` form - skip the triage and launch CCS directly.

## Fast probe triage sequence (IP/Ethernet probes only)

The probe-availability check is: open a telnet session to the probe, then issue
the `who` command inside that telnet session and inspect its output. A `ccs`
process in the `who` output means another CCS client already owns the probe (not
available); no `ccs` process means the probe is ready for a connection.

When connecting to an IP/Ethernet probe, preserve this order:
1. Check reachability.
2. Open a telnet session to the probe and issue `who` inside it.
3. If the `who` output shows a `ccs` process, the probe is busy: stop
   immediately.
4. If no `ccs` process is present, the probe is ready: launch CCS.

When connecting over USB (the bare `s32dbg` form or the `s32dbg:<probe-mac>`
form), this triage does not apply: skip it and launch CCS directly.

If early triage was impossible and a later probe connect fails, open telnet and
run `who` as a fallback before diagnosing anything deeper. The telnet client's
own entry in `who` is not a `ccs` process and does not indicate occupancy.


## Required launcher form

Use only the CCS executable with `-script`:
`ccs.exe -script <script.tcl>` (Windows) or `ccs -script <script.tcl>` (Linux)

## Launch and proof sequence

### Headless proof sequence

Use this as the default evidence path for automated proof, GDB-failure
comparison, and family-specific sanity.

1. Launch the CCS executable with `-script <script.tcl>`
   (`ccs.exe` on Windows, `ccs` on Linux).
2. Verify the process actually starts.
3. Verify the Tcl script is accepted and begins execution.
4. Capture the first meaningful proof checkpoint reached by the script.
5. If this workflow started the CCS process, terminate it at request completion
   unless the user explicitly asked to keep CCS open.

### Visible mode sequence

Use only when the user explicitly wants the UI.

1. Launch visible CCS.
2. Verify the UI/process started.
3. Verify the script was actually run, not merely that the UI opened.
4. Treat UI launch alone as insufficient proof.

### Alternate port sequence

1. Use `-port` only when there is a real conflict or a concrete isolation need.
2. Record why the alternate port was required.
3. Do not add `-port` without a reason.

## Mandatory checkpoint discipline

### Discovery checkpoint

Use only:
1. `config cc s32dbg:<probe-ip>` (Ethernet), `config cc s32dbg` (single USB
   probe), or `config cc s32dbg:<probe-mac>` (specific USB probe among several)
2. `ccs::config_init_action 1 2 0 0 0 0`
3. `ccs::config_chain {s32cc dap}`
4. `display ccs::get_target_info`
5. stop if sufficient

If step 4 fails with a "Bus error", the generic chain needs the DAP-v6 variant.
Clear the failed chain with `delete all`, restart Level 2 from a clean state
(re-run steps 1-3) with `ccs::config_chain {s32cc dapv6}`, then retry
`display ccs::get_target_info`. This is a fresh Level 2 configuration in the
same CCS run, not a live re-tune of the failed `dap` chain (see "Rebuild a chain
with delete all").


### Family-status checkpoint

Only after family identification, use a separate script:
1. `config cc s32dbg:<probe-ip>`
2. `ccs::config_init_action 1 2 0 0 0 0`
3. `ccs::config_chain {<family> <dap-variant>}`
4. `display ccs::all_run_mode`
5. stop

Resolve `<dap-variant>` per family (do not inherit `dap` from generic
discovery). If this family-status script is run in the SAME CCS session after a
prior chain (e.g. generic discovery in an interactive session), issue
`delete all` before step 1 so the previous chain and command converters are
cleared (see "Rebuild a chain with delete all").

### Per-core register/memory checkpoint preconditions

Before running (or accepting) any script that performs a per-core operation,
verify these preconditions are present in the script, in this order:
1. `display ccs::get_config_chain` resolves the real chain position. The
   position MUST come from this command, NOT from `display ccs::all_run_mode`
   line order.
2. `set ::littleendian(<chain_position>) 1` is emitted once per connection for
   EACH chain position that will be a subject of a register or memory
   operation, before the first `read_reg` / `write_reg` / `read_mem` /
   `write_mem` on that position.
3. register names in `ccs::read_reg` / `ccs::write_reg` are the exact lowercase
   names from the core template file (`pc`, not `PC`).

If any of these is missing, the script is defective; fix the script rather than
reinterpreting the runtime error as a deeper target/chain failure.


## Rebuild a chain with delete all

CCS keeps the command converters and the configured chain as live state within
a running CCS run. When a script (or an interactive session) builds a NEW chain
while a previous chain/connection is still configured in the same run, it must
clear the old state first with `delete all`. Two failure signatures prove the
rule, both observed on real hardware:

- A repeated `config cc s32dbg:<probe>` without a prior `delete all` eventually
  returns "Maximum number of Command Converters reached" (seen as `config fail`
  in the output).
- A new `ccs::config_chain {...}` on top of an already-configured chain does not
  cleanly replace it; the stale chain/CC state interferes with the rebuild.

Clean rebuild order within one CCS run:
1. `delete all`
2. `config cc s32dbg:<target>`
3. `ccs::config_init_action 1 2 0 0 0 0`
4. `ccs::config_chain {<chain> <dap-variant>}`
5. the readable checkpoint

A one-shot script that configures a single chain and ends with `quit` does not
need `delete all`; process exit clears the state. The rule applies when a second
chain is built before the run ends.

## Output capture procedure

Before interpreting missing text as a target failure, classify the checkpoint
command.

### Result-returning checkpoint

- Capture with `set x [command]`.
- Write the value to a proof file if needed.
- Example pattern: `set ti [ccs::get_target_info]`.

### Display-oriented checkpoint

- Treat `display ...` commands as print-oriented by default.
- Treat `ccs::all_run_mode` as print-oriented by default.
- Do not assume redirected stdout/stderr from the `-script` run of the CCS executable will contain
  the visible text.
- Do not assume command substitution will return the visible text.
- Use Tcl-side `puts` interception when machine-readable evidence is required.

### Failure pattern: visible in CCS, empty in capture

If the user confirms that a command displays text in CCS, but:
- `set x [command]` is empty, and
- redirected stdout/stderr are empty,

then the shallowest failing layer is the **capture path**, not the target.

Required next proof step:
1. confirm the command executed
2. confirm whether the command returns a Tcl result
3. if not, capture the printed output inside Tcl
4. only then revisit target, family-chain, or init hypotheses

### Standard Tcl-side capture pattern

For display-oriented proof commands, prefer a local wrapper that mirrors Tcl
`puts` output to a file while preserving the original command sequence.

Example pattern:
```tcl
rename puts __orig_puts
set fp [open "capture.txt" w]
proc puts {args} {
    global fp
    uplevel 1 __orig_puts $args
    # normalize args and mirror printed text to $fp
}
```

This wrapper is preferred over replacing the mandated checkpoint with a
non-equivalent query.

## Ordered proof ladder

Report the deepest proven layer without collapsing later layers into earlier
ones.

1. CCS connection attempted.
2. Probe triage completed.
3. CCS executable (`ccs` / `ccs.exe`) started.
4. Tcl script executed.
5. `config cc` succeeded.
6. `ccs::config_server` succeeded.
7. Generic or family-specific `ccs::config_chain` succeeded.
8. Target-info, core-status, attach, or later action succeeded.

## Ordered interpretation rules

### Generic discovery succeeds

1. Conclude the lower generic probe/target path is working.
2. If the request was discovery-only, this may already answer it.
3. Do not claim family-specific attach/init or higher-level debugger success.

### Generic discovery fails with a "Bus error" at get_target_info

1. Treat this as a generic-chain DAP-variant mismatch, not a probe/target
   failure: `ccs::config_chain {s32cc dap}` built the chain but
   `display ccs::get_target_info` hit a Bus error.
2. Clear the failed chain with `delete all`, restart Level 2 from a clean state
   (re-run `config cc` -> init action -> chain) with
   `ccs::config_chain {s32cc dapv6}` and retry the checkpoint.
3. If the `dapv6` retry succeeds, generic visibility is proven; if it also
   fails, surface it rather than falling back to a family chain to mask the
   generic-chain problem.

### config cc fails with "Maximum number of Command Converters reached"

1. Treat this as missing cleanup of a previous chain/connection in the same CCS
   run, not a probe/target fault.
2. Issue `delete all` to clear the accumulated command converters, then rebuild
   the chain from `config cc` (see "Rebuild a chain with delete all").
3. This is common in interactive sessions and in the dapv6 retry when
   `delete all` was omitted before reconfiguring.

### Family-specific chain fails after generic discovery


1. Preserve the fact that generic visibility is already proven.
2. Localize suspicion to the family chain token, local family support, init
   sequence, or attach readiness.
3. If the family chain was built in the same run after another chain, confirm
   `delete all` preceded it; a "Bus error" / "Initialization sequence is not
   found" can also mean the wrong DAP variant or an ungrounded chain token
   (e.g. there is no `s32n5` token; S32N uses `s32n7` / `s32nz`).
4. Do not collapse the failure back into generic probe reachability.

### Family-specific chain and core-status succeed

1. Conclude more than generic discovery has been proven.
2. Treat attach readiness as demonstrated.
3. Do not treat this as proof of load/run, breakpoints, reset behavior, or full
   bring-up.

### GDB failed, CCS generic discovery succeeds

1. Remove lower probe/visibility layers from the leading-suspect position.
2. Shift suspicion upward to GDB launch, bridge/session handling, target
   assumptions, or family-specific attach behavior.
3. Keep the interpretation evidence-based rather than declarative beyond the
   proven layer.

### Per-core op returns Unimplemented / Invalid parameter

1. Treat this as a wrong chain position, not an unsupported command: every CCS
   command is supported under `-script`.
2. Confirm the position was resolved with `display ccs::get_config_chain` and
   not inferred from `display ccs::all_run_mode` line order (a non-core SoC /
   subsystem node is often at position 0).
3. Re-bind the per-core call to the correct resolved position and re-run.

### Register read/write returns "no such element in array"

1. Treat this as a register-name casing error, not a missing register.
2. Confirm the name is the exact lowercase token from the core template file
   (`pc`, not `PC`; `tcortexm.tcl` for Cortex-M).
3. Correct the casing and re-run.

### Register/memory read-back looks wrong or garbled

1. Suspect missing byte-order setup before concluding a target fault.
2. Confirm `set ::littleendian(<chain_position>) 1` was emitted once per
   connection for that position before the first read/write on it.
3. Add the missing endianness setup and re-run.

## Forbidden drift

Do not do help probing, stdin experiments, or lower-level substitutions first.
