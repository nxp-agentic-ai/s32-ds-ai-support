# Authoring Procedure

## Workflow

1. Select the right Python example template.
   - prefer exact match by `soc_family`, `script_type`, `core_name`, and
     lockstep when relevant
   - if the user already knows `template_name`, use that directly
2. Read the selected template FIRST and extract the transport ports that
   already exist inside it, before any generation.
   - `_GDB_SERVER_PORT` (target GDB server port, default `45000`)
   - `_CCS_PORT` (CCS connection port, default `41475`)
   - these values exist in the Python example template before generation, so
     they are known in time to choose a non-colliding bridge port.
3. Collect the required overrides.
   - target/SoC name
   - probe IP
   - core name, core ID, cluster ID
   - lockstep mode
   - ELF path (`file_debug`)
   - init script path
   - **`port` (JSON-RPC bridge port) is MANDATORY. It has no default and it
     blocks correct generation. Either take it from the user, or derive it by
     the Bridge port selection rule below. Never fabricate an arbitrary value
     and never reuse `_GDB_SERVER_PORT` or `_CCS_PORT`.**
   - logging options
   - secure/reset/lifecycle options when needed
4. Resolve authoritative family-context values first when `core_name`,
   `soc_name`, or init-sensitive inputs are uncertain.
5. Resolve the bridge `port` using the Bridge port selection rule, and assert it
   does not collide with `_GDB_SERVER_PORT` or `_CCS_PORT`.
6. Call `generate.gdb_config_file` with the resolved bridge `port`.
7. Return the generated `.txt` path and describe it as a GDB config artifact
   for later startup, reporting the chosen bridge port and the template's
   `_GDB_SERVER_PORT` / `_CCS_PORT`.

## Bridge port selection rule

The JSON-RPC bridge port must be distinct from the target transport ports that
already live in the template (`_GDB_SERVER_PORT`, `_CCS_PORT`).

1. Primary rule: `bridge_port = _GDB_SERVER_PORT + 1` (e.g. `45001` when
   `_GDB_SERVER_PORT = 45000`).
2. Safe range: the bridge port must stay within `45000-45099`.
3. Non-collision: the bridge port MUST satisfy
   `bridge_port != _GDB_SERVER_PORT` and `bridge_port != _CCS_PORT`.
4. If the candidate is already in use or collides, increment by 1 within the
   `45000-45099` range until a free, non-colliding port is found.

## Fallback policy

If no exact example exists:
1. find the closest matching example in the same family and script type
2. explain clearly which example was found
3. say explicitly that it is a fallback base
4. ask before proceeding with that fallback

## Typical handoff

Common next steps after generation:
1. the bridge port is already embedded in the generated config and is distinct
   from the template's `_GDB_SERVER_PORT` and `_CCS_PORT`
2. start the GDB client with `control.start_gdb` (it launches GTA automatically
   and starts GDB with the generated config)
3. inspect session state
