---
name: s32debugger-ccs-execution-router
description: >
  Route CCS execution requests to the correct standalone CCS Tcl workflow.
  Use this whenever the user mentions CCS, the CCS executable (`ccs` /
  `ccs.exe`), CCS Tcl, probe connection,
  target identification, get_target_info, debug lock status, core status,
  attach-ready targets, bring-up from reset, CCS as a fallback after failed
  GDB startup, a family-specific CCS attach/core-status sanity check, or an
  interactive CCS session (start once, send several commands, keep it open).
  This skill classifies the goal as generic discovery, attach-ready
  attach/control, needs initialization, post-GDB-failure diagnostic isolation,
  family-specific CCS attach/core-status sanity validation, or interactive
  session, and treats CCS as the first path for sanity checks, target
  identification, and core-state requests when no interactive debug session is
  already active.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.0.0"
  product: s32debugger
  depends_on: '[s32debugger-ccs-generate-self-contained-tcl, s32debugger-ccs-run-tcl-script, s32debugger-ccs-interactive-session]'
  tags: '[s32debugger, ccs, routing]'
---

# S32Debugger CCS Execution Router

Route a CCS request to the narrowest correct standalone Tcl workflow. This
skill classifies the goal and then hands off to a downstream skill. It is a
thin router on purpose: it does **not** contain the procedures to author, to
execute, or to interactively drive a CCS Tcl script. Those live in the
downstream skills, and you must load them.

## Mandatory downstream-skill gate

This router cannot complete CCS work on its own. Before doing the work:

- Before authoring or sketching ANY Tcl body, you MUST
  `use_skill s32debugger-ccs-generate-self-contained-tcl` and follow it. The
  authoring procedure (capability ladder, DAP-variant resolution, chain-position
  resolution, endianness setup, register-name casing, capture modes, the
  `delete all` chain-rebuild rule) lives there, not here.
- Before executing or validating ANY one-shot Tcl script, you MUST
  `use_skill s32debugger-ccs-run-tcl-script` and follow it. It is the single
  documented caller of the `control.run_ccs_tcl` MCP action and owns all
  one-shot execution evidence and interpretation.
- Before starting or driving a PERSISTENT interactive CCS session (start once,
  send several commands, keep it open), you MUST
  `use_skill s32debugger-ccs-interactive-session` and follow it. It owns the
  `control.start_ccs` / `control.ccs_command` / `control.ccs_transcript` /
  `control.stop_ccs` / `inspect.ccs_bridge` lifecycle.

Do not answer a CCS generate/run/interactive request from this router alone. If
you find yourself about to emit Tcl, invoke execution, or start a session
without having loaded the matching downstream skill, stop and load it first.

## When to use

Use this skill when:
- The user asks for CCS, the CCS executable (`ccs` / `ccs.exe`), or CCS Tcl
  generation/execution.
- The user wants target identification, target info, attach, core status, or a
  family-specific CCS attach sanity check.
- The user wants an interactive CCS session: start CCS once and send several
  commands to the same live process, or keep a session open for follow-up
  commands.
- The user wants CCS used as a fallback to isolate whether a failed GDB flow is
  a lower-layer probe/target issue or a higher-layer GDB/session issue.
- The user wants a probe sanity check, target identification, or core-state
  collection and no interactive debug session is already active.

Do **not** use this skill to write the Tcl body, to execute a script, or to
drive a session; route to the downstream skills above.

## CCS-first observational rule

If the request is only for probe sanity, target information, or core states,
and no interactive debug session is already active, CCS is the first-choice
workflow, not a fallback after GDB. Do not detour into a fresh GDB live-session
path when this rule applies.

## One-shot vs interactive

- One-shot (`control.run_ccs_tcl`, `s32debugger-ccs-run-tcl-script`): a whole
  self-contained script runs and the CCS process exits. Default for a single
  discovery/status proof.
- Interactive (`control.start_ccs` + `control.ccs_command` + `control.stop_ccs`,
  `s32debugger-ccs-interactive-session`): CCS is started once and kept alive;
  commands are sent one at a time to the same live process. Choose this when the
  user wants to iterate or keep the session open for follow-up commands.

Both still rely on the generate skill for the Tcl command syntax, chain,
DAP-variant, endianness, register-name, and `delete all` rules.

## Routing steps

1. Read `references/authoring-procedure.md` (routing decision tree and
   classification) and `references/examples.md` (triggers and anti-patterns).
2. If connecting to an IP/Ethernet probe, note the occupancy check as a
   precondition for the downstream flow: reachability -> open a telnet session
   to `<probe-ip>` and run `who` inside it -> a `ccs` process in the output
   means busy (stop); no `ccs` process means ready. When connecting over USB -
   the bare `s32dbg` (single probe) or `s32dbg:<probe-mac>` (specific probe among
   several) - this occupancy check does not apply and is skipped. The downstream
   skills own the detailed procedure.

3. Classify the request into one execution goal and one target state (below).
4. Select the downstream route from the matrix.
5. Load the selected downstream skill via `use_skill` before proceeding.

### Target-state classification (pick one)

- generic discovery
- attach-ready
- needs initialization
- post-GDB-failure diagnostic isolation
- family-specific attach/core-status sanity validation

### Execution-mode classification (pick one)

- one-shot (run a self-contained script and exit)
- interactive session (start once, send several commands, keep open)

### Routing matrix

| User need / proven layer | Route |
| --- | --- |
| need Tcl body, script not yet written | `s32debugger-ccs-generate-self-contained-tcl` |
| existing one-shot Tcl should be run or validated | `s32debugger-ccs-run-tcl-script` |
| generate and then run (one-shot) | generate skill, then run skill |
| start CCS once and send several commands / keep session open | `s32debugger-ccs-interactive-session` (generate skill for the command syntax as needed) |
| failed GDB flow, lower layers unproven | generic discovery first (generate, then run) |
| generic discovery already succeeded, family chain still unproven | family-specific attach/core-status sanity (generate, then run) |
| attach-ready target, no init needed | attach/control Tcl path (generate, then run) |
| target clearly needs bring-up from reset | init/bring-up Tcl path (generate, then run) |

## Clarifying-question priority

Ask only what blocks route choice:
1. one-shot script or interactive session (start once, send several commands)?
2. generate or run?
3. generic discovery or family-specific sanity?
4. attach-ready or needs initialization?
5. all-core status or one-core status, if family-specific sanity is requested?

## Guardrails

- Route only; do not author the Tcl body, execute a script, or drive a session
  here. Keep generation, one-shot execution, and interactive session as separate
  decisions, each behind its downstream skill.
- Preserve the five-state target classification and the one-shot-vs-interactive
  execution classification.
- Default to routing and script selection, not execution.
- Never invoke `ccs` / `ccs.exe` directly via `execute_command` or any shell
  command; one-shot execution goes through the `control.run_ccs_tcl` MCP action
  (run skill) and interactive sessions through the `control.start_ccs` family
  (interactive skill).
- For family-specific attach/init behavior, rely on the knowledge DB rather
  than invented CCS syntax; the downstream skills carry the grounding rules.
- If target state or execution mode is unclear and it changes the route, ask
  before routing.
- If telnet `who` shows another CCS client, the downstream flow must stop
  instead of retrying CCS connects.

## Result contract

A good routing result contains:
- normalized CCS goal
- target-state classification
- execution-mode classification (one-shot vs interactive)
- chosen downstream skill (and order if more than one is needed)
- smallest missing blocker
- short reason for the route
- confirmation that the downstream skill was loaded via `use_skill`

## Out of scope

- Authoring the full Tcl script body (see the generate skill).
- Executing a one-shot script (see the run skill).
- Driving an interactive session (see the interactive-session skill).
- Any detailed CCS command procedure, capture-mode handling, DAP-variant,
  chain-position, endianness, register-name, or `delete all` rule: all of that
  belongs to the downstream skills you must load.

## See Also

- `references/authoring-procedure.md` - routing decision tree and
  classification guidance.
- `references/examples.md` - common triggers, anti-patterns, and concise
  question templates.
- Related skills: `s32debugger-ccs-generate-self-contained-tcl`,
  `s32debugger-ccs-run-tcl-script`, `s32debugger-ccs-interactive-session`,
  `s32debugger-error-resolution`
