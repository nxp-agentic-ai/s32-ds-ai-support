# Routing Procedure

## Core rule

Route first, generate or execute second.
The route is procedural and mandatory.

## CCS-first observational rule

If the request is only for probe sanity, target information, or core states,
and no interactive debug session is already active, CCS is the first-choice
workflow, not a fallback after GDB.

## Classification model

Choose one execution goal:
- generate Tcl only
- run existing one-shot Tcl
- generate and run one-shot Tcl
- drive an interactive CCS session (start once, send several commands)
- inspect why a CCS Tcl flow failed
- diagnose a failed GDB flow using CCS sanity checks
- validate a family-specific attach/core-status sanity flow

Choose one execution mode:
- one-shot (a self-contained script runs and the CCS process exits)
- interactive session (CCS started once and kept alive; commands sent one at a
  time to the same live process)

Choose one target state:
- generic discovery
- attach-ready
- needs initialization
- post-GDB-failure diagnostic isolation
- family-specific attach/core-status sanity validation

Choose one capture mode when later execution evidence matters:
- result-capture mode
- display-capture mode

## One-shot vs interactive routing

- One-shot -> `s32debugger-ccs-run-tcl-script` (owns `control.run_ccs_tcl`). The
  script runs to the end and exits. Default when a single discovery/status proof
  answers the request.
- Interactive -> `s32debugger-ccs-interactive-session` (owns `control.start_ccs`,
  `control.ccs_command`, `control.ccs_transcript`, `control.stop_ccs`,
  `inspect.ccs_bridge`). CCS is started once and kept alive; commands are sent
  one at a time. Choose when the user wants to iterate or keep the session open
  for follow-up commands.

Both still require `s32debugger-ccs-generate-self-contained-tcl` for the Tcl
command syntax, chain, DAP-variant, endianness, register-name, and chain-reset
rules. Do not emulate an interactive session by routing to repeated one-shot
runs; each one-shot run is a fresh CCS process with no shared chain/connection
state.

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
IP/Ethernet probes; for any USB connection (bare `s32dbg` or `s32dbg:<probe-mac>`),
skip it and continue to CCS routing/execution.

## Fast probe triage (IP/Ethernet probes only)

The probe-availability check is: open a telnet session to the probe, then issue
the `who` command inside that telnet session and inspect its output.
- If the `who` output lists a `ccs` process, the probe is already owned by
  another CCS client and is NOT available: stop.
- If the `who` output contains no `ccs` process, the probe is free and ready for
  a connection: continue.

When connecting to an IP/Ethernet probe:
1. check reachability
2. open a telnet session to `<probe-ip>` and issue `who` inside it
3. if the `who` output shows a `ccs` process, the probe is busy: stop
4. otherwise (no `ccs` process in the output) the probe is ready: continue to
   CCS routing/execution

When connecting over USB (the bare `s32dbg` form or the `s32dbg:<probe-mac>`
form), this triage does not apply: skip it and continue directly to CCS
routing/execution.


If early triage was impossible and CCS connect later fails, open telnet and run
`who` as the fallback busy discriminator before going deeper.
The presence of the telnet client itself in `who` output is not a `ccs` process
and is not proof of occupancy; only a `ccs` process means the probe is busy.

## Capability ladder

1. Probe configured
   - `config cc s32dbg:<probe-ip>` (Ethernet),
     `config cc s32dbg` (single USB probe, default), or
     `config cc s32dbg:<probe-mac>` (specific USB probe among several)

2. Generic chain configured
   - set init action
   - `ccs::config_chain {s32cc dap}`
   - `display ccs::get_target_info`
   - on a "Bus error" from `display ccs::get_target_info`, do the chain reset
     (see Chain-rebuild rule), restart Level 2 from a clean state (re-run
     `config cc` -> init action -> chain) with the DAP-v6 token
     `ccs::config_chain {s32cc dapv6}`, then retry the checkpoint
3. Family-specific chain configured

   - if building the family chain after a prior chain in the same CCS run,
     do the chain reset first (see Chain-rebuild rule)
   - `ccs::config_chain {<family> <dap-variant>}` (resolve the variant per
     family; do not inherit `dap`)
4. Family-specific attach/status completed
   - prefer `display ccs::all_run_mode`
   - use `display ccs::core_run_mode <core>` only for one-core requests

Do not request deeper actions than the current proven layer supports.

## Chain-rebuild rule

Any time a NEW chain is built while a previous chain/connection is still
configured in the same CCS run (the dapv6 retry, or switching the generic chain
to a family chain - common in interactive sessions), the downstream flow must
do the chain reset before the new `config cc` / `ccs::config_chain`. The chain
reset is this Tcl command:

```tcl
delete all
```

Omitting it yields "Maximum number of Command Converters reached" or a chain
that does not cleanly replace the previous one. The detailed procedure lives in
the generate and run skills ("Rebuild a chain with delete all").

## Output semantics rule

For observational requests, do not assume every mandated checkpoint has the
same capture behavior.

- `display ccs::get_target_info` may be paired with result capture if the local
  implementation returns a Tcl value
- `display ccs::all_run_mode` should be assumed display-oriented until proven otherwise

If capture semantics affect downstream execution, preserve the checkpoint but
choose a capture-aware execution path. In an interactive session, display-
oriented output arrives in the response `output` field, not `result`.

## Mandatory checkpoint rule

For quick sanity, identification, or all-core status requests, the router must
select the first readable sufficient checkpoint and stop there.

Mandatory readable checkpoints:
- generic discovery: `display ccs::get_target_info` after `ccs::config_chain {s32cc dap}`
- family all-core status: `display ccs::all_run_mode` after `ccs::config_chain {<family> <dap-variant>}`

These bindings are mandatory. Do not move a checkpoint onto a different chain.

## Forbidden substitution and mixing rule

Do not replace the mandated readable checkpoint with:
- `ccs::core_run_mode`
- per-core loops
- `ccs::get_config_chain`
- raw chain parsing
- custom Tcl parsing

Do not mix the generic discovery checkpoint and the family all-core checkpoint
into one unlabeled script or one unlabeled report.
Do not run `display ccs::get_target_info` under a family chain.
Do not run `display ccs::all_run_mode` under `s32cc dap`.

Exception: only after explicit escalation conditions are met.

## Route expectations by state

When a state includes ordered operational steps, preserve that order. Do not
collapse an execution sequence into unordered bullets when later generation or
execution depends on command order.

### Generic discovery sequence

1. Check probe reachability.
2. Open a telnet session to `<probe-ip>` and issue `who` inside it.
3. If the `who` output shows a `ccs` process, report the probe as busy and stop
   immediately; if no `ccs` process is listed, the probe is ready, so continue.
4. Run `config cc s32dbg:<probe-ip>`.
5. If the grounded flow supports it, apply optional `ccs::config_server ...`.
6. Set an init sequence before chain creation; the minimum fallback is
   `ccs::config_init_action 1 2 0 0 0 0`.
7. Run `ccs::config_chain {s32cc dap}`.
8. Run `display ccs::get_target_info`.
9. If step 8 fails with a "Bus error", do the chain reset (see Chain-rebuild
   rule), restart Level 2 from a clean state (re-run steps 4, 6 and 7) with the
   DAP-v6 token `ccs::config_chain {s32cc dapv6}`, then retry
   `display ccs::get_target_info`.
10. Do not call `display ccs::get_config_chain` for the generic chain unless a
    grounded flow explicitly requires it.


### Attach-ready sequence

1. Confirm the request is really attach-ready and does not require bring-up
   from reset.
2. Choose a minimal attach/status Tcl path.
3. Avoid bring-up logic.
4. Keep output scoped to attach/status behavior.
5. Do not use `get_target_info` on family-specific chains.

### Needs initialization sequence

1. Confirm the target is not safely handled by an attach-ready path.
2. Require KB-backed init logic before selecting the bring-up path.
3. Keep the Tcl self-contained or source only verified local files.
4. Stop if the required init behavior cannot be grounded.

### Post-GDB-failure isolation sequence

1. Start with fast probe triage.
2. Run generic discovery before deeper family-specific attach/init logic.
3. Escalate only when generic visibility is already proven or the user asks.

### Family-specific attach/core-status sanity sequence

1. Require a known, grounded family chain token (do not invent one from the
   marketing name; e.g. there is no `s32n5` token - S32N uses `s32n7` /
   `s32nz`).
2. If building the family chain after a prior chain in the same CCS run,
   do the chain reset first (see Chain-rebuild rule).
3. Decide whether the request is all-core status or one-core status.
4. Prefer readable status output.
5. Keep the scope narrower than full bring-up or load/run validation.
6. Classify the mandated checkpoint as result-capture or display-capture when
   later machine-readable evidence is required.

### Interactive session sequence

1. Confirm the user wants a persistent session (start once, send several
   commands, keep open), not a single self-contained run.
2. Route to `s32debugger-ccs-interactive-session`; it owns start/command/
   transcript/stop/inspect.
3. Use the generate skill for the syntax of each command sent, including the
   chain reset before any chain rebuild within the session.

## Escalation conditions

Escalation is permitted only when:
- the mandated display command failed
- the output was ambiguous
- the user explicitly requested deeper analysis
- the display command is unavailable in the proven environment

The reason must be stated explicitly.

## Mandatory family-status path

If the request is family-specific all-core status:
1. complete or report generic discovery first when identification is still unproven
2. do the chain reset (see Chain-rebuild rule) if rebuilding the chain in the
   same CCS run
3. configure the family chain with the resolved DAP variant
4. run `display ccs::all_run_mode`
5. report that output directly
6. stop

## Final audit

Before answering:
- confirm the mandated checkpoint was selected
- confirm the checkpoint was used with the correct chain
- confirm the execution mode (one-shot vs interactive) was classified and routed
- confirm no forbidden substitution or forbidden mixing was used
- confirm the route stops at the first sufficient readable result
- confirm the capture mode is identified when it affects downstream execution
