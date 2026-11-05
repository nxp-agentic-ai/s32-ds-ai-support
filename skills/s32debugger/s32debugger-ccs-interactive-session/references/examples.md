# Examples and Checks

## Typical triggers

- start an interactive CCS session and keep it open
- connect CCS to my probe, then let me send commands one at a time
- open CCS once and run several Tcl commands against the same session
- give me the GDB-style interactive flow but for CCS
- keep the CCS session open so I can inspect more cores after this
- stop / close the CCS session

## Common verification cues

- the interactive actions exist in the catalog (`control.start_ccs`,
  `control.ccs_command`, `control.ccs_transcript`, `control.stop_ccs`,
  `inspect.ccs_bridge`); if only `control.run_ccs_tcl` is present, the MCP
  server must be restarted
- an installation path is configured so `control.start_ccs` can resolve `<ccs>`
- the session is treated as usable only when `running` and `port_open` are true
- `display`-oriented output is read from the response `output` field, not
  `result`
- `delete all` is issued before building a NEW chain in the same session
- the family chain uses the DAP variant resolved for that family (`dap` vs
  `dapv6`), not the `dap` token carried over from generic discovery
- per-core operations resolve the chain position with
  `display ccs::get_config_chain` first
- the session is stopped at completion unless the user asked to keep it open

## Minimal correct interactive sequences

### Start, identify target, stop

```
control.set_installation_path {"installation_path": "C:/NXP/S32DBG.3.6.10"}
control.start_ccs {}                                   # default port 8768
control.ccs_command {"command": "config cc s32dbg:10.17.102.18"}
control.ccs_command {"command": "ccs::config_init_action 1 2 0 0 0 0"}
control.ccs_command {"command": "ccs::config_chain {s32cc dap}"}
control.ccs_command {"command": "display ccs::get_target_info"}
control.stop_ccs {}
```

The `display ccs::get_target_info` result arrives in the response `output`
field as a decoded record (e.g. `Target Type: s32nz`, `Target IDCODE:
0x1A55C02B`, `App Debug: Unlocked`).

### Switch to a family chain in the SAME session (delete all first)

After generic discovery identifies an S32N (`s32nz`) target, reconfigure to the
family chain. Because connection/chain state persists in the session, clear it
with `delete all` before rebuilding:

```
control.ccs_command {"command": "delete all"}
control.ccs_command {"command": "config cc s32dbg:10.17.102.18"}
control.ccs_command {"command": "ccs::config_chain {s32nz dapv6}"}
control.ccs_command {"command": "display ccs::get_config_chain"}
control.ccs_command {"command": "display ccs::all_run_mode"}
```

S32N is a DAP-v6 family, so the family chain uses `dapv6` (not `dap`). The
`display ccs::all_run_mode` output (in the `output` field) lists each core's run
mode, e.g. `cortexm7: Execute Mode`, remaining cores `Disabled Mode`.

### Inspect the running session / stop

```
inspect.ccs_bridge {}                 # -> {"running": true, "pid": ..., "port": 8768, "port_open": true}
control.stop_ccs {}                   # graceful quit, force-terminate if needed
```

## Real-hardware walk-through (S32N55 on 10.17.102.18)

This is the exact flow validated end to end:

1. `control.start_ccs {}` -> bridge up on port 8768, `running`/`port_open` true.
2. generic discovery (`s32cc dap`) + `display ccs::get_target_info` ->
   `Target Type: s32nz`, IDCODE `0x1A55C02B`, App Debug `Unlocked`.
3. `delete all` -> clear the generic chain/CCs before rebuilding.
4. `ccs::config_chain {s32nz dapv6}` -> builds the S32N55 chain (position 0 =
   S32N55, then Cortex-M7 and Cortex-R52 cores). Note: `dap` here produced a
   "Bus error"; `dapv6` is required for this family.
5. `display ccs::all_run_mode` -> Cortex-M7 core 0 `Execute Mode`, the second M7
   and all 16 Cortex-R52 cores `Disabled Mode`.
6. `control.stop_ccs {}` -> graceful `quit`, port closed.

Lessons encoded from this run:
- No `s32n5` chain token exists; valid S32N tokens are `s32n7` / `s32nz`, and
  S32N55 silicon uses `{s32nz dapv6}`.
- `delete all` is required before the chain rebuild, or `config cc` hits
  "Maximum number of Command Converters reached".
- On a family-chain "Bus error", the fix is the DAP variant (`dapv6`), resolved
  per the generate skill, not a probe/target fault.

## Anti-patterns

- calling `control.run_ccs_tcl` repeatedly to fake an interactive session; each
  call is a separate CCS process with no shared chain/connection state
- treating a successful `control.start_ccs` as proof of any chain/target state;
  it only proves the bridge is up
- building a new chain in the same session without `delete all` first (leads to
  "Maximum number of Command Converters reached" or a chain that does not
  cleanly replace the previous one)
- inheriting the generic `s32cc dap` token onto a family chain instead of
  resolving the family's DAP variant (using `dap` on a `dapv6` part such as
  S32N causes a chain "Bus error")
- reading `display`-oriented output from `result` instead of `output`
- inferring readiness from stdout (ccs.exe swallows it) instead of the port /
  `port_open`
- invoking `ccs` / `ccs.exe` directly via `execute_command`; always use the MCP
  actions, and if they are absent, report the restart requirement and fall back
  to one-shot `run_ccs_tcl`
- trying to attach the bridge to a CCS instance the MCP did not launch; the
  bridge is injected only via `ccs -script` at launch
- leaving the session running at request completion when the user did not ask to
  keep it open
