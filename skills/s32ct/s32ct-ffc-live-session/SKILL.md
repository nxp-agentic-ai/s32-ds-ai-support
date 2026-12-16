---
name: s32ct-ffc-live-session
description: >
  Drives the FFC (Firmware Feature Control / ICE) tool of a RUNNING NXP S32
  Configuration Tools instance via live JSON-RPC `ffc.*` methods
  (`nxp_s32ct_execute_action`) on the open configuration. Create / rename /
  remove cohorts, set the cohort manager core, list subsystems, categories
  and resources, allocate / deallocate resources (subsystem, category, names
  or `*` patterns), validate, import / export ARXML (FSS_REM_PM / FSS_BTM
  ECVD), JSON, MEX or binary (PaCo / Codef). Reads and edits a cohort's
  Configuration editor (boot options / images, core reset, MU tables,
  software resources, IEE, CAAM) and Advanced Configuration (XRDC) editor,
  incl. array rows (ffc.*CohortSettings, ffc.*CohortArrayItem). Uses MCU
  data `ice/advanced_configuration.xml` (subsystem config, ATU slots, IERB /
  UFS) as reference to configure XRDC nodes, fill gaps in a cohort or fix
  validation errors. Mirrors the FFC interactive CLI (cohort, resource,
  validate, import, export). Use `s32ct-ffc-facade` when no instance runs.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  product: s32ct
  depends_on: '[s32ct-live-session]'
  tags: '[s32ct, jsonrpc, live-session, configuration-tools, ffc, ice, cohort]'
---

# S32CT FFC - Live JSON-RPC Workflow

The FFC tool of a running S32 Configuration Tools instance exposes 17 `ffc.*`
JSON-RPC methods. The MCP discovers them through `rpc.discover` and lists them
as `jsonrpc_live` actions, next to `framework.*`, `pins.*`, `clocks.*` and
`periph.*`. This skill adds what the per-method schemas cannot express: the
order of the calls, how to find valid identifiers, how to read the partial
results, and which calls are destructive.

The generic live-session rules (instance discovery, `live_surface_state`,
`framework.loadMex` / `framework.saveMex`, `CONFIRMATION_REQUIRED`, mode
hygiene) come from `s32ct-live-session`. Read that skill first; they are not
repeated here.

## When to use

Use this skill when:
- The user has (or wants) an FFC configuration open in a running S32CT and asks
  to build or change cohorts, cohort managers or resource allocation.
- The user wants FFC validation results or ARXML / JSON / MEX / binary exports
  from the configuration that is currently open.
- A multi-step FFC edit needs each step checked against the live model.

Do **not** use this skill for:
- Batch / CI runs with no instance running. Use `s32ct-ffc-facade`
  (`s32ct.configure_ffc`, headless CLI).
- Pins, Clocks or Peripherals work. Use the matching live methods or skills.

## Method map

| Area | Method | Required params | Optional params |
|------|--------|-----------------|-----------------|
| Discover | `ffc.listSubsystems` | - | - |
| Discover | `ffc.listCohorts` | - | - |
| Discover | `ffc.showCohort` | `cohort` | - |
| Discover | `ffc.listResources` | - | `subsystem`, `category` (needs `subsystem`), `cohort`, `dumpFile` |
| Cohorts | `ffc.createCohort` | - | `name` (default `Cohort_<id>`) |
| Cohorts | `ffc.setCohortName` | `cohort`, `name` | - |
| Cohorts | `ffc.setCohortManager` | `cohort`, `subsystem`, `resource` | - |
| Cohorts | `ffc.removeCohort` | `cohort` | - |
| Resources | `ffc.allocateResources` | `cohort`, `subsystem` | `category` OR `resources` |
| Resources | `ffc.deallocateResources` | `cohort`, `subsystem` | `category` OR `resources` |
| Verify | `ffc.validate` | - | `includeWarnings` (default false) |
| Files | `ffc.importConfiguration` | `format` (`arxml`/`json`/`mex`) | `paths` (array) or `path` |
| Files | `ffc.exportConfiguration` | `directory`, `format` (`arxml`/`json`/`mex`/`bin`) | `types`, `remPmName`, `btmName`, `jsonName`, `mexName`, `pacoName`, `codefName`, `overwrite` |
| Cohort editors | `ffc.getCohortSettings` | `cohort` | `panel`, `path`, `depth`, `includeHidden`, `includeOptions` |
| Cohort editors | `ffc.setCohortSettings` | `cohort` + (`settings` OR `path`+`value`) | `panel` |
| Cohort editors | `ffc.addCohortArrayItem` | `cohort`, `path` (array) | `panel` |
| Cohort editors | `ffc.removeCohortArrayItem` | `cohort`, `path` (row, or array + `index`) | `panel`, `index` |

Identifier rules:
- `cohort` takes the numeric id **or** the exact cohort name, as returned by
  `ffc.listCohorts`.
- `subsystem` and `category` take the ids returned by `ffc.listSubsystems`.
  Never guess them.
- `resources` is an array of resource names or `*` wildcard patterns (for
  example `["CM7_*", "eDMA_0"]`). A single string is also accepted.
  `category` and `resources` are mutually exclusive. If you pass neither, the
  whole subsystem is allocated (or deallocated).

## Quickstart

### 1. Confirm the live surface and the open configuration

```python
nxp_s32ct_search_actions(query="^ffc\\.", strategy="regex", limit=15)
```

`live_surface_state` must be `reachable`, or `recovering` (see
`s32ct-live-session`). If no `ffc.*` action is listed, this install does not
serve the FFC JSON-RPC methods: switch to `s32ct-ffc-facade`.

If the configuration still has to be opened, use `framework.loadMex` or
`framework.createConfiguration` as described in `s32ct-live-session`. Every
`ffc.*` call fails with `OPERATION_REJECTED` (S32CT code -32010) and "the FFC
tool is not available" when the FFC tool is disabled or the current MCU does
not support it. Retrying does not help; report the reason to the user.

### 2. Discover identifiers once

```python
nxp_s32ct_execute_action(action_name="ffc.listSubsystems", params={})
# -> {"subsystems": [...ids...], "categories": [...ids...]}
nxp_s32ct_execute_action(action_name="ffc.listCohorts", params={})
# -> {"count": N, "cohorts": [{"id", "name", "manager"?}, ...]}
nxp_s32ct_execute_action(
    action_name="ffc.listResources",
    params={"subsystem": "<SUBSYSTEM_ID>", "category": "<CATEGORY_ID>"},
)
# -> {"subsystem", "category", "tree": [...]}, nodes flag "allocatable"
#    and "allocatedTo"
```

`ffc.listResources` output can be large. Filter by `subsystem` / `category`,
or pass `dumpFile` to write the tree to a text file and read only the part you
need.

### 3. Build the cohort

```python
nxp_s32ct_execute_action(action_name="ffc.createCohort", params={"name": "Cohort_App"})
# -> {"success": true, "cohort": {"id": 3, "name": "Cohort_App"}}

nxp_s32ct_execute_action(
    action_name="ffc.allocateResources",
    params={"cohort": "Cohort_App", "subsystem": "<SUBSYSTEM_ID>",
            "resources": ["<CORE_NAME>", "<PATTERN>*"]},
)

# The manager core must already be allocated to the cohort.
nxp_s32ct_execute_action(
    action_name="ffc.setCohortManager",
    params={"cohort": "Cohort_App", "subsystem": "<SUBSYSTEM_ID>",
            "resource": "<CORE_NAME>"},
)
```

Allocate before you set the manager. `ffc.setCohortManager` on a core that is
not allocated to the cohort is rejected ("allocate it first with
ffc.allocateResources").

### 4. Read partial results - a successful call can still skip resources

`ffc.allocateResources` returns:

| Field | Meaning |
|-------|---------|
| `requestedCount` / `allocatedCount` | How many resources were asked for and how many were actually allocated |
| `allocated` | Groups of `{subsystem, category, resources}` that were allocated |
| `notAllocated` | `[{cohort, resources}]` - already owned by another cohort, so skipped |
| `unmatchedPatterns` | Names / patterns that matched nothing |
| `hint` | What to do next, when something was skipped |

`ffc.deallocateResources` uses the same fields with `deallocated*` /
`notDeallocated` names. Always compare `allocatedCount` with `requestedCount`,
and report `notAllocated` / `unmatchedPatterns` to the user, even when
`success` is true. For an unmatched pattern, re-read `ffc.listResources`
rather than guessing a new name.

### 5. Verify

```python
nxp_s32ct_execute_action(action_name="ffc.validate", params={})
# -> {"valid": bool, "errorCount": N, "problems": [{severity, resource, message, source}]}
```

Pass `includeWarnings: true` to see warnings as well (adds `warningCount`).
`s32ct.validate` with `tool_name="FFC"` uses this same method when a session is
reachable. Add one verification step at the end of a batch of edits.

### 6. Persist or export

- `framework.saveMex` saves the whole configuration, FFC included (see
  `s32ct-live-session`).
- `ffc.exportConfiguration` writes FFC artifacts into an existing `directory`:
  - `arxml`: the ECVD files. `types` takes `FSS_REM_PM` and/or `FSS_BTM`
    (default: both). Custom file names via `remPmName` / `btmName`.
  - `json`: name via `jsonName`.
  - `mex`: name via `mexName`.
  - `bin`: PaCo and Codef binaries, names via `pacoName` / `codefName`.

  The export is rejected when the configuration is invalid. The error data
  carries the `problems` list; fix those first. It is also rejected when target
  files already exist; the error data lists `existingFiles`. Ask the user before
  re-running it with `overwrite: true`.
  The response lists `exportedFiles`, and `failedFiles` / `warnings` when there
  are any. Check `success`.

## Cohort editor settings

Each cohort has two setting trees, loaded from the MCU ICE XML model:

| `panel` | GUI editor | Content |
|---------|-----------|---------|
| `cohort` (default) | Cohort Configuration | boot configuration / boot images, core reset table, MU tables, software resources, IEE, CAAM, security owner |
| `resources` | Cohort Advanced Configuration | XRDC settings of the cores, non-core initiators, memories and peripherals allocated to the cohort |

**Path scheme**
- A setting is addressed by a slash-separated path of setting **ids**, starting
  below the panel. For example:
`boot_config/boot_config_table/boot_primary_config/boot_primary_config_struct/boot_images_config/boot_primary_images[0]/<setting_id>`
  (every struct nested in a tab is a path segment too).
- Array rows reuse the same ids, so an array segment must select a row:
  `[index]` (0-based, in display order) or `[instanceLabel]`. In the
  `resources` panel the instance label is usually the resource name.
  Instance labels can contain `/`. Core rows of a cluster, for example, are
  named `APS0_A78AE_CL0_C0/APS0_A78AE_CL0_C1`. A `/` inside the brackets does
  not split the path. A label selector is matched in this order: exact label,
  label ignoring case, one `/`-separated part of the label, unique prefix. If
  the selector is ambiguous the call fails with -32002 and lists the matching
  indexes. When unsure, browse the array with `depth: 1` and use `[index]`.
- An empty or omitted path designates the panel root.
- Never build paths from memory. Copy the `path` field returned by
  `ffc.getCohortSettings`.

```python
# 1. Browse: the root returns 2 levels by default; drill down with path
nxp_s32ct_execute_action(action_name="ffc.getCohortSettings",
    params={"cohort": "Cohort_App", "panel": "cohort"})
nxp_s32ct_execute_action(action_name="ffc.getCohortSettings",
    params={"cohort": "Cohort_App", "path": "<tab_id>/<struct_id>"})
# Node fields: id, path, kind (tab/struct/array/bool/enum/dynamicEnum/integer/text/file),
# label, disabled. Value nodes add value, options (or optionsRef), unavailableOptions,
# problems. Arrays add itemCount, items, managedBy, systemManaged, minExpr, maxExpr.
# See "Reading the tree" below for the compact encoding (visible, path, optionSets).

# 2. Edit one or many values (applied in order, one result per item)
nxp_s32ct_execute_action(action_name="ffc.setCohortSettings",
    params={"cohort": "Cohort_App", "settings": [
        {"path": "<path_1>", "value": True},
        {"path": "<path_2>", "value": "0x1000"},
        {"path": "<path_3>", "value": "<enum item id or label>"}]})
# -> {success, changed, appliedCount, failedCount,
#     results: [{path, success, oldValue, value, problems?, error?}]}

# 3. Rows
nxp_s32ct_execute_action(action_name="ffc.addCohortArrayItem",
    params={"cohort": "Cohort_App", "path": "<array path>"})
# -> {index, path: "<array path>[N]", itemCount, item: {...new row sub-tree...}}
nxp_s32ct_execute_action(action_name="ffc.removeCohortArrayItem",
    params={"cohort": "Cohort_App", "path": "<array path>[N]"})
# -> {path: "<array path>", index, removed: "<instance label>", itemCount}
```

**Reading the tree** (compact encoding, nothing is lost)
- `visible` only appears as `visible: false`. A node without `visible` is
  visible. With the default `includeHidden: false`, hidden settings are not
  returned at all.
- Value settings with `disabled: true` carry no `path`, because they cannot be
  edited. If you need it for reporting, it is the parent node `path` + `/` +
  `id`. Every editable setting, every container (tab, struct, array, array
  row) and the requested node itself always carry `path`. Copy that field.
- Legal value lists with 20 or more entries are not repeated on every node.
  The node carries `optionsRef` (for example `"os1"`), and the list is in the
  top-level `optionSets` map of the same response: `optionSets["os1"]`.
  Shorter lists stay inline in `options`. Treat `optionSets[optionsRef]`
  exactly like `options`. The refs are only valid within one response.
- To keep responses small, browse the large trees (`resources` panel,
  `software_resource` tables) level by level with `path` and `depth: 1`
  instead of `depth: -1` on the panel root. Pass `includeOptions: false`
  when you only need the current values.

**Value rules** (these follow the GUI controls)
- `bool`: `true` / `false`. `integer`: decimal or `0x` hex. Values that fail
  validation are rejected and reverted.
- `enum`: an item id or label from `options` (or `optionSets[optionsRef]`).
  `dynamicEnum`: one of `options` (or `optionSets[optionsRef]`). A value
  listed in `unavailableOptions` is already used by another entry and is
  rejected.
- Hidden (`visible:false`) or disabled settings are rejected with
  `OPERATION_REJECTED`. Enable the controlling setting first, then re-read.
- `ffc.setCohortSettings` is not atomic. Check `failedCount` and every
  `results[i].error`. Items that succeeded stay applied even when others fail.

**Row rules**
- Arrays with `systemManaged: true` (rows owned by the tool, such as the XRDC
  rows of allocated resources) cannot gain or lose rows. Change them through
  `ffc.allocateResources` / `ffc.deallocateResources`. Their values can still
  be edited.
- The add is rejected when `maxExpr` is reached. The remove is rejected when
  the array is already at its `minExpr` row count.
- After a remove, the rows that followed shift down by one index. Re-read the
  array before using index-based paths again.
- Adding or removing rows goes through the same code as the GUI add / remove
  buttons when the array is displayed in an open editor, so only that array
  is updated, not the whole editor. Every edit can be undone from the GUI.

## Reference data: `advanced_configuration.xml`

The MCU data package contains a static description of how each resource is
configured for a cohort. Read it when:
- an XRDC node (resources panel) has to be configured and you need to know
  what the tool expects for that resource;
- something seems to be missing from a cohort (an ATU slot, a subsystem
  entry, a core list entry) after an allocation;
- `ffc.validate` reports an error and the message alone does not say which
  value is expected.

**Location**

```
<S32CT/S32DS_install_path>\mcu_data\processors\<mcu_name>\<sdk_version>\ice\advanced_configuration.xml
```

For example:
`C:\NXP\S32ConfigTools.2026.R1.9.3\mcu_data\processors\S32N55\amp_sdk1_0\ice\advanced_configuration.xml`.
- `<mcu_name>` is the processor of the open configuration (S32N55, S32N79, ...).
- `<sdk_version>` is the folder next to it (for example `amp_sdk1_0`).
- If the install path is unknown, list
  `<install>\mcu_data\processors\<mcu_name>\` and use the single SDK folder
  you find. If there are several, ask the user which one.
- Use the copy from the installation the running instance was started from.
  Development repositories contain other copies, and they can differ.

**Structure** (root `ice:advanced_configuration`)

| Element | Scope | Content |
|---------|-------|---------|
| `<module_configs module="FSS_BTM">` | global | Boot task / alarm links (`Fss_Btm/CohortAlarmLinkLst`) |
| `<module_configs module="FSS_REM_PM">` | global | IERB register values (`Fss_Rem_Pm/IerbConfigList/...`), UFS vHCI configuration (`Fss_Rem_Pm/UfsConfigList/...`) |
| `<cohort cohort_id="0">` | default cohort (partition manager) | Core list, `SubsystemConfig` per subsystem (`subsystem_name`, `delayed_init`), ATU configs |
| `<cohort cohort_id="1;2;3;...">` | all other cohorts | The same kinds of containers, with the values used for non-default cohorts |

Inside a cohort block:
- `<container id=... asr_id=... subsystem=...>` holds `<setting id=... asr_id=... value=...>`
  entries. `asr_id` is the ECVD (ARXML) parameter that is generated. `id` is
  the internal setting id.
- **ATU containers** (`asr_id=".../SubsystemConfig/AtuConfig"`) are
  conditional:
  - `<trigger_resources><resource id="PCIE_0" subsystem="HSCS" type="pcie|peripheral"/></trigger_resources>`
    says which allocated resource makes the container appear in a cohort.
  - `<instantiation_rules><rule initiator=... initiator_subsystem=... target_subsystem=... atu_caid=.../></instantiation_rules>`
    picks the ATU in which the slot is created, from the cohort's
    initiators (for example an FSS core, otherwise the initiator's own
    subsystem). It also gives the CAID used.
  - `<limit_values setting="atu_index" min_value=... max_value=.../>` bounds
    the automatically assigned values.
  - The nested `AtuSlotConfig` container is the template for the slot
    (address window, lock bits). Empty `value=""` entries are filled in by
    the tool.

**How to use it**
1. Search the file for the resource name or the subsystem: `PCIE_0`, `NETC`,
   `APS2`, the `asr_id` from an ARXML export, or the setting id from an
   error message. Do not read the whole file. It is about 4000 lines, and it
   may have mixed line endings, so `read_file` line numbers can be wrong.
   Search for text (`search_files`, `Select-String`) instead.
2. Choose the right cohort block. `cohort_id="0"` applies to the default
   cohort only; the `1;2;...` block applies to every other cohort.
3. For a conditional container, check that the trigger resource is
   allocated to the cohort (`ffc.showCohort`) and that an initiator required
   by an `instantiation_rules` rule is present. A container that is
   "missing" from a cohort almost always means a trigger or an initiator is
   missing. Fix it with `ffc.allocateResources`, not by editing values.
4. Compare the expected values with the live ones (`ffc.getCohortSettings`
   on the `resources` panel, or an `ffc.exportConfiguration` ARXML / JSON).
   Then apply the fix with `ffc.setCohortSettings` or by changing the
   allocation, and re-run `ffc.validate`.

**Rules**
- The file is read-only reference data shipped with the tool. Never edit it
  to make a configuration pass. Change the configuration through `ffc.*`
  calls instead.
- Settings that come only from this file (ATU slots, IERB, UFS) usually do
  not appear in the cohort editors. Their effect shows in the exported
  ARXML. Not finding them through `ffc.getCohortSettings` is expected.
- When you report a finding, quote the container `id` / `asr_id` and the
  cohort block you took it from, so the user can check it.

## Guardrails

**Destructive actions - confirm with the user before calling**
- `ffc.removeCohort` deletes the cohort and releases its resources.
- `ffc.deallocateResources` without `category` / `resources` releases the
  whole subsystem from the cohort.
- `ffc.importConfiguration` replaces FFC content. With `format: "mex"` it
  opens that `.mex` as the whole configuration, so unsaved work in the open
  configuration is lost.
- `ffc.exportConfiguration` with `overwrite: true` replaces files on disk.
- `ffc.removeCohortArrayItem` deletes the row and all of its settings (for
  example a boot image entry).

**Import rules**
- `arxml` takes 1 file (FSS_REM_PM) or 2 files (FSS_REM_PM + FSS_BTM), in that
  order. `json` and `mex` take exactly 1. Every path must exist.

**Mode hygiene**
- Do not mix `ffc.*` live edits with `s32ct.configure_ffc` headless runs on the
  same project in one task. Pick one mode.

**Refuse-and-escalate**
- `VALUE_NOT_IN_ENUM` (-32007): the data lists `possibleValues`. Pick one of
  them; do not guess again.
- Unknown cohort / `VALUE_NOT_AVAILABLE` (-32004): use `availableCohorts` from
  the error data when it is there, or re-read `ffc.listCohorts`.
- `OPERATION_REJECTED` (-32010): read `message`, `hint` and the error data.
  Do not retry the same call unchanged.
- `ffc.validate` problems, or XRDC / ATU content missing from a cohort: look
  up the resource in `advanced_configuration.xml` (see "Reference data")
  before changing values. Many such errors come from a missing trigger
  resource or initiator allocation, not from a wrong value.

## Validation loop

1. Every write call returned `success: true`. For allocation, the counts match
   and `notAllocated` / `unmatchedPatterns` are empty or have been reported.
2. `ffc.showCohort` shows the expected `manager` and `allocatedResources`.
3. For cohort editor edits, `ffc.getCohortSettings` on the edited path shows
   the expected values and no `problems`.
4. `ffc.validate` reports `valid: true`.
5. If you exported, every expected file is listed in `exportedFiles`.

## See Also

- `s32ct-live-session` - instance discovery, load / save, and the generic
  live-session rules.
- `s32ct-ffc-facade` - headless FFC fallback (`s32ct.configure_ffc`).
- `s32ct-cli` - generic headless dispatcher.
