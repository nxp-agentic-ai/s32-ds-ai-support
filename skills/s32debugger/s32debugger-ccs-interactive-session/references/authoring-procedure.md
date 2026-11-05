# Interactive Session Procedure

## Session lifecycle

The interactive CCS session mirrors the interactive GDB flow:

1. `control.start_ccs` - launch the resident bridge once; wait for the port.
2. `control.ccs_command` - send commands, one JSON-RPC round-trip each, to the
   same live CCS process.
3. `control.ccs_transcript` - read the accumulated command/output log.
4. `control.stop_ccs` - graceful `quit`, then force-terminate if needed.
5. `inspect.ccs_bridge` - check running state / PID / port at any time.

CCS is launched exactly ONCE. Every subsequent command reuses that same
interpreter; it is never relaunched per command. This is the only reason the
session is worthwhile over the one-shot `control.run_ccs_tcl` path.

## One-shot vs interactive

- `control.run_ccs_tcl` (owned by `s32debugger-ccs-run-tcl-script`) runs a whole
  self-contained `.tcl` to the end and exits. Use it when a single
  discovery/status proof answers the request.
- `control.start_ccs` + `control.ccs_command` + `control.stop_ccs` keep one CCS
  alive across many commands. Use it when the user wants to iterate or keep a
  session open for follow-up commands.

Do not emulate an interactive session by calling `control.run_ccs_tcl` many
times; each call is a fresh CCS process with no shared state.

## Resolve paths first

Do not hardcode or re-derive the CCS executable path. `control.start_ccs`
resolves `<ccs>` from the effective installation path
(`<installation_path>/S32Debugger/Debugger/Server/CCS/bin/ccs.exe` on Windows,
`.../ccs` on Linux) and the bundled `ccs_bridge.tcl`. Ensure
`control.set_installation_path` was called for the session first; consume any
`Error:` the action returns rather than reconstructing paths.

## Launch model (why it must be MCP-launched)

`control.start_ccs` launches `ccs(.exe) -script ccs_bridge.tcl` non-blocking,
with `CCS_BRIDGE_RESIDENT=1` and `CCS_BRIDGE_PORT=<port>` in the environment.
The bridge script opens a loopback TCP socket and enters `vwait`, which keeps
the CCS process resident.

The bridge is in-interpreter Tcl: the only sanctioned way to load it into a CCS
interpreter is `ccs -script` at launch. A CCS instance started any other way
(GUI, a different `-script`, GTA's own CCS) has no supported channel to source
the bridge afterward (CCS's connection server on port 41475 is a device command
protocol, not a Tcl-eval endpoint). Therefore:

- `control.start_ccs` always launches and owns its CCS process.
- It cannot attach to an arbitrary pre-existing CCS process.
- `control.stop_ccs` terminates the process it owns.

## Readiness

ccs.exe on Windows is a GUI-subsystem binary whose stdout is swallowed, so
readiness is detected by connecting to the TCP port, never by grepping console
output. `control.start_ccs` polls the port and returns only once it accepts
connections (or reports that the process exited first / the port was already in
use). Treat the session as usable only when `running` and `port_open` are true.

## Command and output semantics

Each `control.ccs_command` returns `{"port", "response": {...}}`. The inner
`response.result` object carries:
- `ok` - true/false; a false `ok` means the command errored but the session and
  connection survive.
- `command` - the command that was run.
- `output` - captured `puts` / `display` console text.
- `result` - the Tcl return value of the command.

Capture rule (same classification as the generate/run skills):
- Display-oriented commands (`display ...`, and `ccs::all_run_mode` by default)
  put their human-readable text in `output`. Read it from `output`, not
  `result`.
- Result-returning commands put their value in `result`.

For example, `display ccs::get_target_info` returns the decoded, human-readable
record in `output`; the bare `ccs::get_target_info` returns a packed Tcl list in
`result`.

## Rebuild a chain with delete all

The session is one persistent interpreter, so connection and chain state carries
across commands. This is the point of the session, but it means a reconfiguration
is NOT clean by default. Before building a NEW chain in an existing session,
first clear the old command converters and chain:

```
control.ccs_command {"command": "delete all"}
```

Two concrete failure modes this prevents, both observed on real hardware:
- Repeating `config cc s32dbg:<probe>` without `delete all` eventually fails with
  "Maximum number of Command Converters reached".
- Running a new `ccs::config_chain {...}` on top of an already-configured chain
  does not cleanly replace it; the previous chain/CC state interferes.

Required order when switching chains inside one session (e.g. moving from the
generic discovery chain to a family chain, or performing the generic-chain Bus
error -> dapv6 retry):

1. `delete all`
2. `config cc s32dbg:<target>`
3. `ccs::config_init_action 1 2 0 0 0 0`
4. `ccs::config_chain {<chain> <dap-variant>}`
5. the readable checkpoint (`display ccs::get_target_info` for generic;
   `display ccs::all_run_mode` for a family chain)

## Reuse the generate skill's per-core rules

Commands sent through `control.ccs_command` obey the same CCS semantics as a
one-shot script. For any per-core operation, apply the rules owned by
`s32debugger-ccs-generate-self-contained-tcl`:

- Resolve the DAP variant per family (`dap` vs `dapv6`); do not inherit `dap`
  from the generic chain onto a family chain.
- Resolve chain positions with `display ccs::get_config_chain` (the `display`
  form), never from `display ccs::all_run_mode` line order.
- `set ::littleendian(<chain_position>) 1` once per connection for each position
  before any register/memory access.
- Use exact lowercase register names (`pc`, not `PC`) from the core template
  file.

These rules are not re-derived here; this skill only adds the session lifecycle
and the `delete all` rebuild rule on top of them.

## Probe occupancy triage (IP/Ethernet only)

The `config cc s32dbg...` form depends on the transport:
- Ethernet: `config cc s32dbg:<probe-ip>` - the probe's IP address.
- USB, single probe (default): `config cc s32dbg` - no colon and no value; the
  one attached probe is selected automatically.
- USB, multiple probes: `config cc s32dbg:<probe-mac>` (e.g.
  `config cc s32dbg:00:04:9F:AA:BB:CC`) - the MAC address is required only to
  disambiguate which of several attached USB probes to use.

For IP/Ethernet probes, before starting a session: check reachability, open a
telnet session to the probe, run `who`, and stop if a `ccs` process already owns
the probe. Skip this triage entirely for any USB connection - the bare `s32dbg`
form or the `s32dbg:<probe-mac>` form.

## Stopping

- `control.stop_ccs` sends a graceful `quit` over the bridge, then
  force-terminates the process if it does not exit.
- A `control.ccs_command` whose command is `exit`/`quit`/`q` is intercepted and
  stops the session instead of being sent over the bridge.
- If this workflow started the session, stop it at request completion unless the
  user explicitly asked to keep it open.

## Catalog-absent fallback

If `s32debugger_search_actions` does not list the interactive actions
(`control.start_ccs`, `control.ccs_command`, `control.ccs_transcript`,
`control.stop_ccs`, `inspect.ccs_bridge`), the running MCP server predates this
feature. Report that it must be restarted to expose them, and fall back to the
one-shot `control.run_ccs_tcl` path. Never shell out to `ccs` / `ccs.exe`.
