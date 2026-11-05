---
name: s32debugger-ccs-interactive-session
description: >
  Drive a persistent, interactive CCS session over the resident JSON-RPC
  bridge. Use this whenever the user wants to start CCS once and then send
  several CCS Tcl commands to the same live process (the GDB-equivalent
  interactive flow), keep a CCS session open for follow-up commands, iterate on
  probe/chain/core state without re-launching CCS per command, inspect the
  running bridge, or stop the session. This skill owns the five interactive MCP
  actions `control.start_ccs`, `control.ccs_command`, `control.ccs_transcript`,
  `control.stop_ccs`, and `inspect.ccs_bridge`. It does NOT cover the one-shot
  `control.run_ccs_tcl` action (a full script that runs and exits); for that,
  use `s32debugger-ccs-run-tcl-script`.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.0.0"
  product: s32debugger
  tags: '[s32debugger, ccs, interactive, session]'
---

# S32Debugger Interactive CCS Session

Start CCS once with the resident JSON-RPC bridge and then drive it command by
command, exactly like the interactive GDB flow (`control.start_gdb` ->
`control.command` -> `control.stop_gdb`). The CCS Tcl interpreter stays alive in
the background and every command is a single JSON-RPC round-trip to the same
process - CCS is NOT re-launched per command.

This skill owns the interactive lifecycle actions:
- `control.start_ccs` - launch the resident bridge and wait until its TCP port
  is ready
- `control.ccs_command` - run one CCS Tcl command through the bridge and return
  the result plus captured `puts`/`display` output
- `control.ccs_transcript` - return the accumulated command/output log
- `control.stop_ccs` - gracefully `quit` the bridge, then force-terminate if
  needed
- `inspect.ccs_bridge` - report running state, PID, port, and port-open status

## When to use

Use this skill when:
- The user wants an interactive CCS session: start once, then issue multiple
  commands over time.
- The user wants a CCS session kept open for follow-up commands between turns.
- The user wants to iterate on probe connection, chain configuration, core
  status, or per-core inspection without paying a CCS launch per command.
- The user asks for "the GDB-style flow but for CCS", or to send commands to a
  live CCS one at a time.

Do **not** use this skill for:
- Running one complete, self-contained Tcl script that runs to the end and
  exits; use `s32debugger-ccs-run-tcl-script` (the single caller of
  `control.run_ccs_tcl`).
- Authoring the Tcl command/script body itself; use
  `s32debugger-ccs-generate-self-contained-tcl` for the CCS syntax, chain,
  DAP-variant, endianness, and register-name rules.
- Routing/classifying the request; use `s32debugger-ccs-execution-router`.

## One-shot vs interactive (pick the right mechanism)

| Need | Mechanism | Skill |
| --- | --- | --- |
| Run a whole script once and report what it proved | `control.run_ccs_tcl` | `s32debugger-ccs-run-tcl-script` |
| Start CCS once, send many commands, keep it open | `control.start_ccs` + `control.ccs_command` + `control.stop_ccs` | this skill |

If the user only wants a single discovery or status proof and does not need to
keep sending commands, prefer the one-shot `control.run_ccs_tcl` path; it is
simpler and self-terminating. Choose the interactive session when the value is
in reusing one live CCS process across several commands.

## Quickstart

### 1. Mandatory reference read

Before using this skill, read:
- `references/authoring-procedure.md`
- `references/examples.md`

Do not continue until those files have been reviewed.

### 2. Search the S32Debugger MCP catalog first - mandatory

Before writing any shell command or locating `ccs.exe` manually, search the
S32Debugger MCP actions catalog:

```
s32debugger_search_actions(query="start_ccs ccs_command")
```

If the interactive actions are present, use them exclusively. Never invoke
`ccs` / `ccs.exe` directly via `execute_command` or any shell command. If the
catalog shows only `control.run_ccs_tcl` (the five interactive actions are
absent), the running MCP server predates this feature and must be restarted to
expose them; say so and fall back to the one-shot `run_ccs_tcl` path rather than
shelling out.

### 3. Confirm the installation path, then start the session

If `control.set_installation_path` has not been called yet in this session,
call it before `control.start_ccs`:

```
s32debugger_execute_action("control.set_installation_path",
                           {"installation_path": "<root>"})
s32debugger_execute_action("control.start_ccs", {})          # default port 8768
```

`control.start_ccs` launches `ccs(.exe) -script ccs_bridge.tcl` non-blocking
(resident mode and port passed via environment), then polls the TCP port until
it accepts connections. Readiness is proven by the port opening, NOT by stdout
(ccs.exe is a GUI-subsystem binary whose stdout is swallowed). Pass an explicit
`{"port": <n>}` only when the default collides with another listener.

### 4. Drive the session one command at a time

```
s32debugger_execute_action("control.ccs_command",
                           {"command": "config cc s32dbg:<probe-ip>"})
s32debugger_execute_action("control.ccs_command",
                           {"command": "ccs::config_init_action 1 2 0 0 0 0"})
s32debugger_execute_action("control.ccs_command",
                           {"command": "ccs::config_chain {s32cc dap}"})
s32debugger_execute_action("control.ccs_command",
                           {"command": "display ccs::get_target_info"})
```

Each call returns `{"port", "response": {...}}` where the inner result carries
`ok`, `output` (captured `puts`/`display` text), and `result` (the Tcl return
value). Read `display` output from `output`, not from `result`.

The `config cc` form depends on the transport: `config cc s32dbg:<probe-ip>` for
an Ethernet probe, the bare `config cc s32dbg` for a single USB probe (default),
or `config cc s32dbg:<probe-mac>` to pick one of several attached USB probes. The
telnet `who` occupancy triage applies only to Ethernet probes; skip it for any
USB connection (bare `s32dbg` or `s32dbg:<probe-mac>`).

### 5. State persists across commands - exploit it, and clean up after it

Because it is one live interpreter, chain and connection state set by one
command is visible to the next. This is the whole point of the session, but it
has one hard consequence:

```
Rule: before building a NEW chain in the same session (dapv6 retry, or
      switching the generic chain to a family chain), issue
      control.ccs_command {"command": "delete all"} first.
```

A fresh `config cc` without `delete all` accumulates command converters and
eventually fails with "Maximum number of Command Converters reached"; a new
`config_chain` on top of an existing one does not cleanly replace it. See
`references/authoring-procedure.md` -> "Rebuild a chain with delete all".

### 6. Stop the session when done

```
s32debugger_execute_action("control.stop_ccs", {})
```

If this workflow started the session, stop it at request completion unless the
user explicitly asks to keep it open. A `control.ccs_command` whose command is
`exit`/`quit`/`q` also stops the session (it is intercepted and not sent over
the bridge). Use `inspect.ccs_bridge` at any point to confirm running state,
PID, and port.

## Guardrails

**Mandatory reference rule**
- Read the listed reference files before starting a session, sending commands,
  or producing the final answer.
- Treat the references as part of the skill, not as optional supplemental notes.

**Scope**
- Own only the interactive lifecycle: start, command, transcript, stop, inspect.
- Do not author CCS Tcl syntax rules here; the generate skill owns DAP-variant
  resolution, chain-position resolution, endianness, and register-name casing.
  Those rules apply equally to commands sent through `control.ccs_command`.
- Prefer the one-shot `control.run_ccs_tcl` path when the user does not need a
  persistent session.

**Launch and attach**
- The bridge must be MCP-launched. It cannot attach to an arbitrary,
  pre-existing CCS process: the bridge is in-interpreter Tcl injected only via
  `ccs -script ccs_bridge.tcl` at launch, and CCS exposes no channel to source
  it into a running interpreter afterward. `control.start_ccs` always launches
  and owns its CCS process.
- Only one resident bridge is tracked per session; if one is already running,
  `control.start_ccs` reports it rather than starting a second.

**Readiness**
- Treat the session as ready only when the port is open (as `control.start_ccs`
  verifies / `inspect.ccs_bridge` reports). Do not infer readiness from stdout.

**Destructive actions**
- Issue `delete all` before building a new chain in the same session; otherwise
  reconfiguration accumulates command converters and fails.
- If this workflow started the session, stop it at request completion unless the
  user explicitly asks to keep it open.
- If connecting to an IP/Ethernet probe and telnet `who` shows another `ccs`
  process on the probe, stop instead of starting a session; skip this triage for
  any USB connection (bare `s32dbg` or `s32dbg:<probe-mac>`).

**Refuse-and-escalate**
- If `control.start_ccs` reports the port already in use, choose another port or
  stop; do not blindly retry.
- If `control.start_ccs` reports the process exited before the port opened,
  surface that and stop; do not loop.
- If the catalog lacks the interactive actions, report that the MCP server must
  be restarted and fall back to one-shot `run_ccs_tcl`; never shell out to
  `ccs`/`ccs.exe`.
- For family-specific chain/init behavior, rely on the knowledge DB rather than
  invented syntax; the generate skill carries the grounding rules.

**Do**
- Reuse one session across related commands instead of launching CCS per
  command.
- Read `display` output from the response `output` field; read result-returning
  values from `result`.
- Apply the generate skill's per-core rules (resolve chain position with
  `display ccs::get_config_chain`, set `::littleendian(<pos>) 1`, lowercase
  register names) to commands sent through the session.
- Use `control.ccs_transcript` to summarize everything the session has done.

**Do not**
- Re-derive or hardcode the CCS path; `control.start_ccs` owns resolution.
- Treat a successful `control.start_ccs` as proof of any chain/target state; it
  only proves the bridge is up.
- Build a new chain without `delete all` first in the same session.
- Attempt to attach the bridge to a CCS instance the MCP did not start.

## Result contract

- `control.start_ccs` returns `{"message", "running", "pid", "port",
  "port_open"}`. Treat the session as usable only when `running` and
  `port_open` are true.
- `control.ccs_command` and `control.ccs_transcript` return
  `{"port", "response": {...}}`. The inner `response.result` carries `ok`,
  `command`, `output` (captured console text), and `result` (Tcl value); on a
  failed command the connection survives and the error is reported.
- `control.stop_ccs` returns `{"message"}` describing graceful vs forced stop.
- `inspect.ccs_bridge` returns `{"running", "pid", "port", "port_open"}`.

A good interactive result should contain:
- whether a session was started by this workflow or already running
- the deepest proven layer reached by the commands issued
- how `display`-oriented output was read (from `output`, not `result`)
- whether `delete all` was issued before any chain rebuild
- whether the session was stopped or deliberately left open

## Validation loop
0. Confirm the required reference files were reviewed before starting the
   session or finalizing the answer.
1. Confirm an installation path is configured so `control.start_ccs` can resolve
   `<ccs>`.
2. Confirm the interactive actions exist in the catalog; if not, report the
   restart requirement and fall back to one-shot `run_ccs_tcl`.
3. Start the session and confirm `running` + `port_open` before sending
   commands.
4. For IP/Ethernet probes, confirm probe-occupancy triage (telnet `who`) was
   honored; skip it for any USB connection (bare `s32dbg` or `s32dbg:<probe-mac>`).
5. Send commands one at a time; read `display` output from `output`.
6. Before any chain rebuild in the session, confirm `delete all` was issued
   first.
7. Apply the generate skill's per-core preconditions for any per-core
   register/memory command.
8. Stop the session at completion unless the user asked to keep it open, and
   confirm via `inspect.ccs_bridge` or the stop message.
9. Return session lifecycle, deepest proven layer, capture notes, and next best
   action.

## Out of scope

- Running a single self-contained script that exits (`control.run_ccs_tcl`;
  see `s32debugger-ccs-run-tcl-script`).
- Authoring the Tcl command bodies and CCS syntax rules (see
  `s32debugger-ccs-generate-self-contained-tcl`).
- Routing/classification before the interactive-vs-one-shot decision (see
  `s32debugger-ccs-execution-router`).
- Attaching to a CCS process the MCP did not launch.

## See Also

- `references/authoring-procedure.md` - session lifecycle, readiness, the
  `delete all` chain-rebuild rule, output-field semantics, and per-core rule
  reuse.
- `references/examples.md` - interactive command sequences, outcomes, and
  anti-patterns.
- Related skills: `s32debugger-ccs-execution-router`,
  `s32debugger-ccs-generate-self-contained-tcl`,
  `s32debugger-ccs-run-tcl-script`, `s32debugger-error-resolution`.
