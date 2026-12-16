# Examples and Anti-Patterns

## Quick triage examples

- `sanity check the probe and get the core states if possible` with no active
  interactive session -> do probe triage, CCS generic discovery, then
  family-specific CCS all-core status; do not start with GDB attach plumbing
- `connection to server refused` right after connect -> likely CCS/probe or
  local-service stage; check GTA/CCS order and listening endpoints; if still
  ambiguous, run CCS generic discovery
- interactive window appears but follow-up commands fail -> likely bridge
  stage; validate the generated config bridge port and bridge transcript
- breakpoint is hit but source path warning appears -> likely symbol/source
  warning; may be non-blocking if symbolic stop-state is otherwise correct
- repeated ambiguous GDB attach failures -> stop blind retries and run probe
  triage plus CCS generic discovery
- `ccs::all_run_mode` shows core states when tested manually, but automation
  captures an empty result -> likely output-capture mismatch; inspect whether
  the command prints via `display` / `puts` before changing target init or
  chain assumptions
- generic `{s32cc dap}` discovery fails with a "Bus error" at
  `display ccs::get_target_info` (the chain built, but the first checkpoint
  faulted) -> the generic chain itself needs the DAP-v6 variant. Restart Level 2
  from a clean state (re-run `config cc` -> `ccs::config_init_action ...` ->
  `ccs::config_chain {s32cc dapv6}`) within the same CCS run and retry
  `display ccs::get_target_info`. This is a fresh Level 2 configuration, not a
  live re-tune of the failed `dap` chain, and it is distinct from the
  family-chain Bus error below
- family chain build fails with `<part>: Bus error` (generic discovery already
  succeeded) -> likely wrong DAP variant on the family chain; the family used
  `dap` but is an DAP-v6 part (e.g. S32N/s32nz) that requires
  `dapv6`. Confirm the exact chain token in the family init-script header
  (`knowledge/s32debugger/tcl_scripts/<family>_init*.tcl`, chunk_index 0) and
  retry with `ccs::config_chain {<family> dapv6}`

- a per-core op (`ccs::stop_core` / `run_core` / `read_mem` / `write_mem` /
  `config_template` / `core_run_mode`) fails with `Unimplemented` or
  `Invalid parameter` while chain-level queries (`ccs::all_run_mode`) succeed ->
  the core index is a wrong chain position, not an unsupported command. The
  targeted position is likely a non-core node (SoC/subcore); every CCS command
  is supported under `-script`. Run `display ccs::get_config_chain` to get the
  real positions and retry against the resolved core position (the first core is
  often position 1, since the SoC node can occupy position 0)



## Worked `inspect.diagnose_error` examples

### Example 1 - bridge socket dropped (matched, AUTO)

A `control.command` call fails with:

```json
{"success": false, "error": {"message": "BRIDGE_REQUEST_FAILED", "details": {
  "message": "JSON-RPC bridge request failed: [WinError 10054] An existing connection was forcibly closed by the remote host",
  "method": "execute", "port": 8766,
  "taxonomy_hint": {"id": "NET-07", "name": "bridge_connection_lost",
                    "feasibility": "AUTO", "suggest": "inspect.diagnose_error"}}}}
```

Diagnose it:

```
execute_action("inspect.diagnose_error",
               {"error_id": "NET-07", "gdb_client_id": "m7_0"})
```

or, without a hint, pass `error_text`, `error_label=BRIDGE_REQUEST_FAILED` and
`action_name=control.command`. That returns `matched=true`, score 1.0 with
evidence from the pattern, the label and the action, and NET-08 / NET-06 as
alternatives. The response contains:
- checks: C1 `inspect.gdb_client_status` (look for running=false and
  last_error -> diagnose SES-02), then C2 `inspect.ccs_bridge` for CCS
  requests
- next_actions: 1 `control.stop_gdb` with `confirm_when` (last client + shared
  GTA, see ORD-10), 2 `control.start_gdb` (`missing_params` lists `gdb_path`
  and `config_file` - take them from the original launch, for example
  `launch_context` in `inspect.gdb_client_status`), 3 `control.start_ccs` for
  CCS requests only
- if_still_failing: diagnose SES-02 / NET-12

Correct agent behavior: run C1; if GDB exited, follow SES-02. Before step 1,
check whether this is the last client and whether GTA is shared; if so, ask
the user. Then restart and verify the success criterion.

### Example 2 - unknown error (unmatched)

```
execute_action("inspect.diagnose_error",
               {"error_text": "Unexpected reply 0xdeadbeef from probe at 10.0.0.5"})
```

This returns `matched=false`, the fingerprint `c6269c77600e`, the normalized
text `unexpected reply <hex> from probe at <ip>`, and generic triage
(installation path, client status, debug processes, user step, CCS sanity
script, this skill). Run the triage, apply the failure-layer model, and report
the fingerprint with the final answer. Hex values, IPs, paths and numbers are
normalized, so the same failure gets the same fingerprint on every run.

### Example 3 - attempt limit reached

The third re-diagnosis of the same failure:

```
execute_action("inspect.diagnose_error", {"error_id": "NET-07", "attempt": 4})
```

This returns `stop_recovery=true`, an empty `next_actions` and an `escalation`
object. Stop recovering and report the entry ID, the evidence, the checks
already run with their results, and the fingerprint.

### Example 4 - server not configured (ENV-01)

Any action fails with `PRECONDITION_FAILED`: "No S32Debugger installation path
is configured". `inspect.diagnose_error` still works, because it needs no
installation path, and returns ENV-01 with path-free steps only: the check
`inspect.installation_path`, then a skill step to locate the installation,
then `control.set_installation_path`.

## Interpretation matrix cues

- GDB failed + CCS generic discovery succeeds -> lower generic path is healthy;
  likely issue moves upward to GDB/session/configuration or deeper attach logic
- GDB failed + CCS generic discovery fails -> likely lower-layer issue, UNLESS
  the failure is a "Bus error" at `display ccs::get_target_info` on the
  `{s32cc dap}` chain: that is a generic-chain DAP-variant mismatch, so restart
  Level 2 and retry with `{s32cc dapv6}` before concluding a lower-layer issue

- GDB failed + generic discovery succeeds + family sanity succeeds -> lower
  path and known family chain are healthy; likely issue is above that layer
- GDB failed + generic discovery succeeds + family sanity fails -> likely issue
  is family chain, local support, init sequence, or target-state mismatch;
  if the family sanity failed with a "Bus error" while building the chain,
  check the DAP variant first (`dap` vs `dapv6`) before anything else

- visible CCS output + empty command substitution + empty redirected stdout/stderr
  -> likely output-capture mismatch, not immediate evidence of a target failure
- chain-level query works + a specific per-core op returns `Unimplemented` /
  `Invalid parameter` -> chain-position mismatch (wrong index / non-core node),
  not an unsupported command; resolve positions with
  `display ccs::get_config_chain` before concluding anything about CCS or target
  capability


## Anti-patterns

- proposing a fix for a failed S32Debugger action without calling
  `inspect.diagnose_error` first
- running a GUARDED `ask_user_first` step, or a `confirm_when` step whose
  condition holds, without explicit user confirmation
- re-diagnosing in a loop without increasing `attempt`, or continuing after
  `stop_recovery=true`
- filling `missing_params` such as `gdb_client_id`, `gdb_path` or `port` with
  guessed values
- repeatedly retrying GDB without first proving probe availability or generic
  target visibility
- escalating directly from ambiguous GDB failure to full bring-up without
  considering generic CCS discovery
- treating a failed GDB session as proof that the target requires init
- treating successful family-specific core-status output as proof of full
  load/run/reset behavior
- starting with GDB session prep for an observational-only sanity / target-info
  / core-state request when no interactive session is already active
- diagnosing a capture-path mismatch as a family-init problem without first
  checking whether the command is display-oriented
- escalating from empty redirected stdout/stderr directly to target-state
  conclusions
