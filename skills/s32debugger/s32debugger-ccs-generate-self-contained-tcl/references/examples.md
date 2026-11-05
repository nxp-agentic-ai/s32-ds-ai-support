# Examples and Checks

## Typical triggers

- create a CCS script to identify the target
- make a self-contained Tcl to attach to my SoC
- generate a family-specific CCS sanity script
- GDB failed; give me a minimal CCS sanity-check script
- make a bring-up-from-reset CCS Tcl script

## Common verification cues

- the connection form is correct for the transport: a probe IP for Ethernet, the
  bare `s32dbg` for a single USB probe, or a probe MAC for a specific USB probe
  among several
- the `s32dbg` scheme is used, as an IP (`s32dbg:10.17.102.37`), the bare
  `s32dbg` (single USB probe), or a MAC (`s32dbg:00:04:9F:AA:BB:CC`, to pick one
  of several USB probes)
- if an IP/Ethernet probe is used, the script models reachability plus opening a
  telnet session and issuing `who`, and hard-stops only when the `who` output
  lists a `ccs` process (no `ccs` process means the probe is ready)
- if connecting over USB (bare `s32dbg` or `s32dbg:<probe-mac>`), the
  reachability + telnet `who` triage is skipped (it applies only to IP/Ethernet
  probes)

- generic discovery uses `display ccs::get_target_info`
- if the generic `{s32cc dap}` chain gives a "Bus error" at
  `display ccs::get_target_info`, Level 2 is restarted (`delete all` first) and
  retried with `{s32cc dapv6}`
- family-specific chains do not call `get_target_info`
- when a second chain is built in the same CCS run (dapv6 retry, or switching
  the generic chain to a family chain), it is preceded by `delete all`

- the family chain uses the DAP variant resolved for that family (`dap` vs
  `dapv6`), not the `dap` token carried over from generic discovery
- the family chain token is a grounded value (e.g. `s32nz` / `s32n7` for S32N),
  not an invented marketing-name token (there is no `s32n5` token)
- all-core status uses `display ccs::all_run_mode` by default
- any per-core operation is preceded by `display ccs::get_config_chain`, and the
  core index is taken from the resolved chain position (not from the
  `ccs::all_run_mode` line order)
- any register or memory operation is preceded by
  `set ::littleendian(<chain_position>) 1`, emitted once per connection for each
  target chain position, after the position is resolved and before the first
  read/write on it
- register names in `ccs::read_reg` / `ccs::write_reg` are the exact lowercase
  names from the core template file (e.g. `pc`, not `PC`)


- critical steps emit readable evidence or explicit result markers
- no hidden KB-only paths remain
- the first readable checkpoint is the smallest sufficient one
- no exploratory wrappers are inserted before that checkpoint
- machine-readable capture, when required, matches the checkpoint type:
  Tcl result for result-returning commands, printed-output capture for
  display-oriented commands

## Minimal correct examples

### Discovery script

```tcl
config cc s32dbg:10.17.102.37
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32cc dap}
display ccs::get_target_info
quit
```

### Discovery script - USB probe (single probe, default)

Same flow as above, but the probe is connected over USB. With a single probe
attached, the connection target is the bare `s32dbg` (no colon, no value), and
the reachability + telnet `who` triage is skipped:

```tcl
config cc s32dbg
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32cc dap}
display ccs::get_target_info
quit
```

### Discovery script - USB probe (multiple probes, select by MAC)

When several USB probes are attached, add the MAC address after the `s32dbg:`
scheme to pick exactly one; the reachability + telnet `who` triage is still
skipped (USB):

```tcl
config cc s32dbg:00:04:9F:AA:BB:CC
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32cc dap}
display ccs::get_target_info
quit
```

### Discovery script - generic Bus error fallback


If `display ccs::get_target_info` on the `{s32cc dap}` chain fails with a "Bus
error", restart Level 2 from a clean state (`delete all` first) and retry with
`{s32cc dapv6}` (see `authoring-procedure.md` -> "Generic chain Bus error ->
dapv6 + Level 2 restart" and "Rebuild a chain with delete all"):

```tcl
delete all
config cc s32dbg:10.17.102.37
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32cc dapv6}
display ccs::get_target_info
quit
```


### Family-status script

S32N is an RTU-based / DAP-v6 family, so the chain uses `dapv6`. Always resolve
the variant for the actual family before emitting this (see
`authoring-procedure.md` -> "Resolve the DAP variant"). The S32N family tokens
are `s32n7` and `s32nz` (there is no `s32n5`); S32N55 silicon uses `s32nz`.

```tcl
config cc s32dbg:10.17.102.37
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32n7 dapv6}
display ccs::all_run_mode
quit
```

A classic (DAP) family such as S32G3 would instead use `{s32g3 dap}`.

### Family-status script after generic discovery in the same CCS run

If this family-status phase runs in the SAME CCS session after a generic
discovery chain (common in an interactive session), clear the previous chain
with `delete all` before rebuilding (see `authoring-procedure.md` -> "Rebuild a
chain with delete all"):

```tcl
delete all
config cc s32dbg:10.17.102.37
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32nz dapv6}
display ccs::all_run_mode
quit
```

### Per-core register read (chain position + endianness + register name)

Read the PC of the first Cortex-M7 on an S32N (DAP-v6) target. Resolve the
position, set the byte order once for that position, then read the lowercase
register name:

```tcl
config cc s32dbg:10.17.102.37
ccs::config_init_action 1 2 0 0 0 0
ccs::config_chain {s32nz dapv6}
display ccs::get_config_chain
ccs::stop_core 1
set ::littleendian(1) 1
display ccs::read_reg 1 pc 1
quit
```

Note the order: `get_config_chain` (position 1 is the first core, position 0 is
the SoC) -> `set ::littleendian(1) 1` (once per connection for position 1) ->
`read_reg 1 pc 1` (lowercase `pc`, not `PC`).


## Anti-patterns

- emitting attach-only Tcl for a cold target
- emitting full bring-up Tcl when attach-ready was requested
- generating a family-specific attach script as the first response to an
  ambiguous GDB failure
- inheriting the generic `s32cc dap` token onto a family chain instead of
  resolving the family's DAP variant (using `dap` on a `dapv6` part such as
  S32N causes a chain "Bus error")
- inventing a family chain token from the marketing name (e.g. `s32n5`); the
  grounded S32N tokens are `s32n7` / `s32nz`, and a wrong token fails with "no
  such element in array"
- building a second chain in the same CCS run without `delete all` first (leads
  to "Maximum number of Command Converters reached" or a chain that does not
  cleanly replace the previous one)
- addressing a core by index for any per-core op without first resolving its
  position via `display ccs::get_config_chain`; the SoC/subcore nodes shift core
  positions on every part, and `ccs::all_run_mode` line order is not the chain
  position (getting this wrong yields `Unimplemented` / `Invalid parameter`)
- issuing a register/memory operation without first emitting
  `set ::littleendian(<chain_position>) 1` for that position (once per
  connection); missing byte-order setup yields wrong/garbled read-back values
- using an uppercase register name such as `PC` in `ccs::read_reg` /
  `ccs::write_reg` (fails with "no such element in array"); names are lowercase
  and case-sensitive (`pc`), taken from the core template file (`tcortexm.tcl`)
- using silent query commands when readable `display` output is available


- pretending a placeholder-heavy script is production-ready
- replacing `display ccs::all_run_mode` with a different command solely to make capture easier
- assuming every CCS proof command returns its visible text as a Tcl result
- adding wrappers, mixed phases, or lower-level substitutions before the
  mandated readable checkpoint
