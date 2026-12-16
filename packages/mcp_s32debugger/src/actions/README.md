# S32Debugger actions

This folder contains the executable action source of truth for the S32Debugger MCP server.

## Layout

- `*.py` - one Python module per action
- `__init__.py` - the public `ACTIONS` manifest; `tools/debugger_tools.py` builds the
  runtime `ActionCatalog` from it

## Current actions

### control
- `control.set_installation_path`
- `control.start_gdb` (starts GTA automatically when it is not running)
- `control.stop_gdb` (stopping the last GDB client also stops GTA)
- `control.command`
- `control.interrupt`
- `control.transcript`
- `control.run_ccs_tcl`
- `control.start_ccs`
- `control.ccs_command`
- `control.ccs_transcript`
- `control.stop_ccs`

### inspect
- `inspect.installation_path`
- `inspect.debug_processes`
- `inspect.gdb_client_status`
- `inspect.gdb_server`
- `inspect.installed_gdbs`
- `inspect.compatible_version`
- `inspect.ccs_bridge`
- `inspect.diagnose_error` (read-only, advisory; works without an installation path)

### generate
- `generate.gdb_config_file`

### install_tool (shared, from `nxp.mcp.shared.install`)
- `tool.install_offers`
- `tool.install_status`
- `tool.install`

## Error taxonomy

`inspect.diagnose_error` classifies failures against the packaged error taxonomy
(`resources/error_taxonomy.yaml`, loaded and validated by `server/error_taxonomy.py`).
Call it without parameters for an overview, or with `category` to list the entries
of one category. The rules for adding entries are in the header comment of the YAML
file and in the `s32debugger-error-resolution` skill.

Handler errors carry an optional `error.details.taxonomy_hint` when an error-text
pattern matches: either `{id, name, feasibility, suggest}`, or
`{ambiguous: true, candidates, suggest}` when several entries tie. Successful JSON
results that contain an `error` string (for example `control.run_ccs_tcl`) get the
same hint as a top-level `taxonomy_hint` key. No hint is added when nothing matches.


When you add or rename an action, check the taxonomy steps that reference it. The
taxonomy unit tests validate every `mcp_action` step against the `ACTIONS`
manifest.

## Example action module

Each action module exports one `ActionExecutable` constant that `__init__.py` adds
to `ACTIONS`.

Example:

```python
from nxp.mcp.shared import ActionContract, ActionExecutable
from nxp.mcp.s32debugger.handlers.action_handlers import inspect_compatible_version

INSPECT_COMPATIBLE_VERSION_ACTION = ActionExecutable(
    contract=ActionContract(
        name="inspect.compatible_version",
        description=(
            "Return the current S32Debugger MCP server version and the minimum "
            "S32Debugger version it is compatible with."
        ),
        params=(),
        related_actions=("inspect.installation_path",),
        category="inspect",
    ),
    handler=inspect_compatible_version,
)
```

## Notes

- Keep contracts metadata-focused and handlers explicit.
- `params[]` should stay ordered with required params first.
- Public/agent-facing `input_schema` is derived by the shared action-protocol layer from internal `params[]`.
