# Examples and Questions

## Typical triggers

- create a CCS Tcl script
- run this Tcl with the CCS executable (`ccs` on Linux, `ccs.exe` on Windows)
- connect CCS to my probe and identify the target
- get target info
- get core status through CCS
- start an interactive CCS session / keep a CCS session open and let me send
  several commands
- give me the GDB-style interactive flow but for CCS
- GDB failed; use CCS to sanity-check the target
- run a family-specific attach sanity check

## Smallest blocking questions

- Do you want a one-shot script (runs and exits) or an interactive session
  (start CCS once, send several commands, keep it open)?
- Do you want generic discovery, attach-ready control, family-specific
  attach/status sanity, full bring-up from reset, or post-GDB-failure sanity?
- Do you want Tcl generation only, execution of an existing script, or both?
- What connection target should be used: a probe IP (Ethernet,
  `s32dbg:<probe-ip>`), a single USB probe (bare `s32dbg`), or a specific USB
  probe among several (`s32dbg:<probe-mac>`)? For any USB target the occupancy
  check is skipped.
- If this follows a failed GDB flow, what failed and at which stage?
- If family-specific attach is requested, what family chain token should be
  used and do you want all-core status or one specific core?
- If later execution evidence is required, should the checkpoint be treated as
  result-capture or display-capture?

## Correct flow for target identification plus all-core status

This is also the preferred flow for observational requests when no interactive
session is already active.

1. probe triage
2. generic discovery
3. `ccs::config_chain {s32cc dap}`
4. `display ccs::get_target_info`
5. if step 4 fails with a "Bus error", `delete all`, restart Level 2 from a
   clean state and retry with `ccs::config_chain {s32cc dapv6}`
6. if family status is still needed, start a separate family-status phase;
   `delete all` first if rebuilding in the same CCS run
7. `ccs::config_chain {<family> <dap-variant>}` (resolved variant, grounded
   token - e.g. `s32nz` / `s32n7` for S32N, never `s32n5`)
8. `display ccs::all_run_mode`
9. report each phase with its own evidence
10. stop

If machine-readable execution capture is later required, preserve this flow but
mark the family-status phase as display-capture mode.

## Correct flow for an interactive session

1. confirm the user wants a persistent session, not a single self-contained run
2. route to `s32debugger-ccs-interactive-session`
3. that skill starts CCS once (`control.start_ccs`), sends commands with
   `control.ccs_command`, and stops with `control.stop_ccs`
4. the generate skill supplies the syntax of each command, including `delete all`
   before any chain rebuild inside the session

## Anti-patterns

- invoking `ccs` / `ccs.exe` directly via `execute_command` or any shell
  command instead of using the MCP actions (`control.run_ccs_tcl` for one-shot,
  the `control.start_ccs` family for interactive); always search the
  S32Debugger MCP catalog first and use the action if it is present
- emulating an interactive session by routing to repeated one-shot
  `control.run_ccs_tcl` runs; each run is a separate CCS process with no shared
  chain/connection state
- generating attach-only Tcl for a cold target
- generating full init Tcl when the user asked to just attach
- skipping generic discovery when identification/readiness is the real goal
- treating `config cc` success as proof that attach/init will succeed
- preferring `cwtap:` in new flows
- continuing CCS retries even though `who` shows another CCS client
- running the reachability + telnet `who` occupancy triage on a USB connection
  (the bare `s32dbg` or `s32dbg:<probe-mac>`); that triage applies only to
  IP/Ethernet probes and must be skipped for USB
- rebuilding a chain in the same CCS run without `delete all` first, then
  misreading the "Maximum number of Command Converters reached" / stale-chain
  failure as a probe or target fault
- inventing a family chain token from the marketing name (e.g. `s32n5`); the
  grounded S32N tokens are `s32n7` / `s32nz`
- treating family-specific core-status collection as proof of load/run or full
  bring-up behavior
- moved the discovery checkpoint onto the wrong chain
- mixed two mandated workflows into one unlabeled script
- replaced the mandatory readable checkpoint
- continued below the first sufficient answer
- reporting a combined fast-report result that makes evidence attribution
  ambiguous
- routing `ccs::all_run_mode` as if it were guaranteed to behave like a
  result-returning query
- changing the family-status checkpoint instead of changing the capture method

## Required response if blocked

If the agent cannot use the mandated checkpoint, it must say:

`I cannot follow the mandated CCS skill path because <reason>.`

Then either stop or ask whether to troubleshoot deeper.
