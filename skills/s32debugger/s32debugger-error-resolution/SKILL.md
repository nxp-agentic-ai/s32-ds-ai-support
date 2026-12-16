---
name: s32debugger-error-resolution
description: >
  Diagnose standalone S32Debugger startup, bridge, probe, CCS, symbol, and
  live-session failures and turn vague debugger problems into a concrete
  recovery plan. Use this whenever a startup/connect/load/breakpoint flow
  fails, when an S32Debugger MCP action returns an error (with or without a
  taxonomy_hint), when the user pastes an error snippet or transcript, when an
  interactive session opens but does not behave correctly, or even when the
  user only says "it doesn't work" and the failing workflow stage still needs
  to be identified. Classifies errors with the inspect.diagnose_error taxonomy
  (NET / INIT / ORD / ENV / SES), distinguishes lower-layer probe and
  target-visibility issues from higher-layer GDB/session/configuration issues,
  and uses CCS fallback when a failed GDB flow is ambiguous and the lower
  layers remain unproven.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  product: s32debugger
  depends_on: '[s32debugger-ccs-execution-router, s32debugger-ccs-run-tcl-script]'
  tags: '[s32debugger, troubleshooting, diagnostics, error-taxonomy]'
---

# S32Debugger Error Resolution

Diagnose standalone S32Debugger failures by classifying the failing stage,
separating shallow infrastructure problems from deeper debugger behavior, and
turning vague symptoms into a concrete recovery plan. This skill is for
structured troubleshooting, not blind retry advice.

## When to use

Use this skill when:
- A standalone S32Debugger startup, connect, load, bridge, breakpoint, or
  live-session flow fails.
- An S32Debugger MCP action returns `success: false`, or its error details
  carry a `taxonomy_hint`.
- The user pastes an error snippet, transcript, or vague complaint such as
  "it doesn't work".
- A failed GDB flow needs to be separated from lower-layer probe or target
  visibility issues, possibly using CCS sanity fallback.
- A supposedly simple sanity-check, target-info, or core-state request was
  misrouted into GDB even though no interactive session was already active.

Do **not** use this skill for:
- Declaring a session healthy before the key validation point is reached.
- Treating source-path warnings as equivalent to connection or startup failure.

## Quickstart

### 1. Mandatory reference read

Before using this skill, read:
- `references/authoring-procedure.md`
- `references/examples.md`

Do not continue until those files have been reviewed.

### 2. Run the taxonomy suggestion loop first

For any failed S32Debugger MCP action, ask the server before guessing.
`inspect.diagnose_error` is read-only and advisory: it never starts, stops or
resets anything, and it works even without an installation path.

```
1. Diagnose
   - error.details.taxonomy_hint.id present -> execute_action(
       "inspect.diagnose_error", {"error_id": <hint id>, "gdb_client_id": ...})
   - otherwise -> execute_action("inspect.diagnose_error", {
       "error_text":  error.details.message (or the transcript tail),
       "error_label": error.message,          e.g. BRIDGE_REQUEST_FAILED
       "action_name": the action that failed, e.g. control.command,
       "gdb_client_id" / "port": when known})
2. matched=true
   - read entry.feasibility and agent_policy (table below)
   - run every check (read-only) and compare with look_for / if_true / if_false
   - run next_actions in 'order'; ask the user first when ask_user_first=true
     or when the step's confirm_when condition holds
   - verify success_criteria before declaring recovery
3. still failing
   - follow if_still_failing (diagnose_next IDs or the named skill)
   - call inspect.diagnose_error again with attempt = previous attempt + 1
4. ambiguous=true
   - look up the top alternatives by error_id, or re-call with more evidence
     (error_label, action_name, a longer transcript excerpt)
5. matched=false
   - run the returned triage steps, then the failure-layer model below
   - report the fingerprint so a taxonomy entry can be added
6. stop_recovery=true (attempt > max_attempts, i.e. after 3 rounds)
   - stop automatic recovery and report as escalation.instruction says
```

Fill `missing_params` before executing a suggested step; never invent a
`gdb_client_id` or a port.

### 3. Taxonomy prefixes and feasibility

| Prefix | Category | Typical failing stage |
| --- | --- | --- |
| NET | networking / connectivity | probe reachability, GTA, GDB or CCS bridge ports |
| INIT | target initialization | board_init, chain/DAP variant, secured target, memory, ELF load |
| ORD | process ordering / lifecycle | start order, missing session, leftover processes, GTA lifetime |
| ENV | environment / installation | installation path, executables, config files, templates, ports |
| SES | live session / bridge interaction | GDB command errors, symbols, CCS capture, interrupt |

| Feasibility | Agent may | Agent must not |
| --- | --- | --- |
| AUTO | run checks and next_actions in order, limited to this MCP session's own clients, bridge and config; ask first when confirm_when holds | exceed max_attempts; act on processes or sessions this MCP session did not start |
| GUARDED | run checks; run ask_user_first steps only after explicit user confirmation | stop external processes or reset the target silently |
| DIAGNOSE | run checks, report findings and the recommended user action | retry the failing action blindly |
| NONE | report it; continue when blocking=false | attempt any recovery |

An entry's `layer` maps onto the failure-layer model below (`H` = host / MCP
configuration, checked before Layer 0).

### 4. Classify the failure by workflow stage

When the taxonomy does not match, or to confirm a match, classify by stage:

```
Stages: config | GTA/local service | CCS/probe | bridge | target state |
        ELF/symbols | lower-layer ambiguity after failed GDB flow
Goal:   find the shallowest unproven layer before proposing retries
```

### 5. Keep the failure-layer model inline

| Layer | Meaning | Next proof step if unproven |
| --- | --- | --- |
| 0 | probe reachability / occupancy | reachability, telnet `who` |
| 1 | generic CCS / DAP visibility | generic CCS discovery |
| 2 | family-specific attach/core-status sanity | family sanity script |
| 3 | family-specific attach/init readiness beyond status | deeper family attach/init check |
| 4 | GDB bridge/session orchestration | bridge status, loader config, session diagnostics |
| 5 | ELF / symbol / breakpoint / run-control | `file`/`symbol-file`, load, breakpoints, PC/BT |

Layer 0 applies only to an IP/Ethernet probe. When connecting over USB - the
bare `s32dbg` for a single probe (default), or `s32dbg:<probe-mac>` for a
specific probe among several - the reachability + telnet `who` occupancy triage
is not applicable; skip it and start at Layer 1.

### 6. Apply the CCS-first observational rule when appropriate

Apply the **CCS-first observational rule**.
See `references/authoring-procedure.md`.

### 7. Keep blocking-vs-warning interpretation explicit

```
Blocking: connect/startup/bridge/load failures, missing symbols when required
Non-blocking: source lookup warnings after a correct symbolic stop (SES-04)
Rule: use the shallowest unproven layer to choose the next diagnostic action
```

### 8. Classify output-capture mismatches before changing target assumptions

If a user reports that a CCS command visibly prints useful output, but the
agent sees:
- an empty Tcl result from `set x [command]`, and
- empty redirected stdout/stderr from the CCS executable's `-script` run,

then treat this as a likely capture-path mismatch (SES-05) until proven
otherwise.

## Guardrails

**Mandatory reference rule**
- Read the listed reference files before selecting a branch, generating output,
  or producing the final answer.
- Treat the references as part of the skill, not as optional supplemental
  notes.

**Scope**
- Diagnose standalone S32Debugger failures involving config generation, GTA,
  GDB, probe connectivity, bridge-backed interaction, ELF/symbol handling,
  breakpoint validation, and ambiguity between GDB failures and lower layers.
- Classify by workflow stage first, then by failure category and recovery step.
- Distinguish lower-layer probe and generic target visibility from higher-layer
  GDB/session/configuration behavior.
- Distinguish target/probe failures from output-capture-path failures when the
  requested CCS evidence is display-oriented.

**Taxonomy rules**
- `inspect.diagnose_error` output is advice, not proof: run the checks and
  cite their results before acting on a root cause.
- Honor the feasibility rating; never upgrade GUARDED or DIAGNOSE to AUTO.
- AUTO is not blanket consent. Ask the user first, even for an AUTO entry,
  when a step's confirm_when condition holds, when a missing_params value is
  not already known from the session, or when inspect.debug_processes shows
  the step would touch a GDB / GTA / CCS process this MCP session did not start.
- `control.stop_gdb` on the last GDB client also stops GTA (ORD-10); when the
  GTA may be shared with another client or tool, ask the user first.
- Always pass the attempt counter on re-diagnosis; stop when
  `stop_recovery` is true.

**Destructive actions**
- Default to diagnosis and evidence-based next checks, not blind retries.
- Do not declare success before connect, bridge validation, or stop-state
  validation has actually been reached.
- Do not recommend repeated GDB retries when probe availability or generic
  target visibility is still unproven.
- Do not recommend starting a GDB live-session path when the
  **CCS-first observational rule** applies.

**Refuse-and-escalate**
- If the exact failing stage is unclear, ask for the precise error text or the
  last step that failed.
- If the **CCS-first observational rule** applies, route to CCS Layers 0-2
  before discussing GDB live-session setup.
- If a GDB attach/connect/startup failure is ambiguous, prefer probe triage and
  CCS generic discovery before deeper GDB/session speculation.
- If generic CCS discovery succeeds but family-chain readiness is still
  unproven, escalate to a family-specific attach/core-status sanity test before
  assuming full bring-up is needed.
- If the problem is clearly a path, ELF, symbol, or output-capture mismatch,
  keep the diagnosis at that layer instead of escalating to CCS init changes.

**Do**
- Call `inspect.diagnose_error` for every failed S32Debugger action before
  proposing a fix.
- Identify the shallowest unproven layer.
- Cite observed evidence for the proposed cause category.
- Say what success should look like after retry.
- Apply the **CCS-first observational rule** before recommending a GDB path.
- Check whether a CCS proof command is result-returning or display-oriented
  before choosing a capture mechanism.

**Do not**
- Run `ask_user_first` steps without explicit user confirmation.
- Mix symbol/source warnings with connection/startup failures.
- Treat a successful family-specific core-status sanity check as proof that
  load/run/reset or full bring-up is already validated.
- Guess root causes without linking them to evidence.
- Prepare GDB live-session plumbing before proving whether a CCS quick check is
  sufficient.
- Diagnose a visible-in-CCS but empty-in-capture symptom as a family-init
  problem before checking whether the command is display-oriented.

### Core fallback sequence

If a GDB attach/connect/startup failure is ambiguous and lower layers are not
proven, use this order:
1. probe reachability check
2. telnet `who`
3. minimal CCS generic discovery
4. family-specific attach/core-status sanity only if generic discovery already
   succeeded and the next question is chain readiness
5. only then escalate upward to GDB bridge/session, loader config, or symbol
   handling hypotheses if the lower layers are already proven

If the **CCS-first observational rule** applies, start at steps 1-4 directly;
do not treat CCS as merely a post-GDB fallback.

### Interpretation rules

- CCS executable (`ccs` / `ccs.exe`) or probe visibility success does **not** prove GDB/session health.
- Generic CCS discovery success proves lower-layer visibility, not family init.
- Family-specific core-status success proves chain readiness, not ELF/load/run.
- A correct symbolic stop with source-path warning is often non-blocking.
- A command that is visible in CCS but empty via command substitution or
  redirected stdout/stderr may indicate a capture-path mismatch rather than a
  target failure.
- A `pattern_status: provisional` match is based on expected wording that has
  not been confirmed yet; weigh it lower than a `verified` match.

### Result contract

A good troubleshooting result should contain:
- failure stage
- taxonomy entry ID and feasibility (or the fingerprint when unmatched)
- probable category
- evidence used (including the check results)
- next proof step
- recommended retry or fix sequence
- explicit success criterion after retry

## Validation loop
0. Confirm the required reference files were reviewed before executing the
   workflow or finalizing the answer.
1. Confirm `inspect.diagnose_error` was called for each failed action and its
   feasibility rating and attempt limit were honored.
2. Confirm the failure is classified by workflow stage: config, GTA/local
   service, CCS/probe, bridge, target execution state, ELF/symbols, or
   lower-layer ambiguity after failed GDB flow.
3. Verify the evidence cited actually supports the probable failure category.
4. Verify blocking vs non-blocking status is explicit where relevant.
5. If the failure is ambiguous, identify the shallowest unproven layer and the
   next diagnostic action intended to prove it.
6. Verify the **CCS-first observational rule** was applied correctly.
7. If visible CCS output is part of the complaint, verify whether the command is
   result-returning or display-oriented before changing target assumptions.
8. Verify the proposed fix or retry sequence is concrete and ordered, and that
   every ask_user_first / confirm_when step was confirmed by the user.
9. Return the failure stage, taxonomy ID, probable category, evidence, likely
   causes, exact next checks, recommended recovery sequence, and what success
   should look like after retry.

## Out of scope

- Declaring a session ready without bridge validation, connect success, or
  stop-state verification.
- Blindly retrying GDB when lower layers remain unproven.
- Treating a successful generic CCS discovery run as proof that all later
  family-specific or GDB steps must also work.
- Treating non-blocking source warnings as infrastructure failures.
- Violating the **CCS-first observational rule**.
- Continuing automatic recovery after `stop_recovery` is true.

## See Also

- `references/authoring-procedure.md` - failure-layer model, taxonomy
  suggestion loop details, fallback logic, capture-path mismatch handling, and
  common failure categories.
- `references/examples.md` - quick triage examples, worked diagnose_error
  examples, interpretation matrix, and anti-patterns.
- `inspect.diagnose_error` without parameters (overview) or with only
  `category` (entry list) - the runtime list of the 48 taxonomy entries.
- Related skills: `s32debugger-ccs-execution-router`,
  `s32debugger-ccs-generate-self-contained-tcl`,
  `s32debugger-ccs-run-tcl-script`
