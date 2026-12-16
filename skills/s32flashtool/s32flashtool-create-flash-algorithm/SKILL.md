---
name: s32flashtool-create-flash-algorithm
description: Uses the delivered flash algorithm examples to create an algorithm for a new flash memory.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  product: s32flashtool
  depends_on: '["s32flashtool-agent-rules-minimal", "s32flashtool-workflow-index", "s32flashtool-rpc-api"]'
  tags: '["s32flashtool", "cli", "gui", "rpc", "flash", "flashsdk", "algorithm", "s32ds"]'
---


# S32FlashTool Create a Custom Flash Algorithm

Creates a flash algorithm using the delivered flash algorithm project examples with the S32 Flash Tool installer.

This skill uses both the **CLI** and the **GUI** modes of the S32 Flash Tool, beside the S32 Design Studio specific tools.

This skill is **operation-focused**:
- it explains when the build of a new flash algorithm is necessary
- how to choose the appropriate example project (and, when the target device is a variant of an
  already-supported family member, how to adapt that sibling's algorithm instead of starting blank)
- how to trigger the import and build project operations in S32 Design Studio
- what are the main things to care about, in case of a new algorithm
- how to validate the outcome, including validating the registry edits without a target connected

> Names shown in tool-call snippets below are routing hints. Confirm current parameter names and enum values via `search_actions(query="<action_name>", detailed=true, limit=1)`.

## When to use

Use this skill when the user wants to:
- use a flash memory for which there is no support in the current S32 Flash Tool installation.
- adapt an existing FlashSDK algorithm (e.g. a different density/variant of an already-supported
  chip in the same family) to a new, closely related flash device.

## When not to use

Do **not** use this skill for:
- flash operations -> use the appropriate `s32flashtool` skill
- executing a binary from SRAM -> use `s32flashtool-sram`
- identifying the processor -> use `s32flashtool-read-mcuid`
- learning how to import and build a project with S32 Design Studio -> use `s32ds` specific skills
- extracting datasheet/reference-manual text for non-flash-algorithm purposes -> this skill only
  documents the extraction technique needed to compare sector layout / timing against an existing
  algorithm.

## Shared references
- Apply shared rules from `s32flashtool-agent-rules-minimal/SKILL.md`.
- Use `s32flashtool-workflow-index/SKILL.md` to select the correct operation skill.
- Use `s32ds-analyze-project/SKILL.md` for project inspection, import, and build operations.
- Use `Using the FlashSDK projects to create a custom algorithm` from the S32 Flash Tool User Guide for complementary information.

## Preconditions

Before starting, ensure:

1. The S32FlashTool installation folder is known.
2. An S32 Design Studio is installed and either its installation folder or a running instance (usually through an RPC server) is known.
3. A Reference Manual / datasheet for the flash memory is accessible by the AI agent (a PDF is
   fine; see `## Datasheet extraction technique` below for how to mine it for the values this
   skill needs).
4. The target processor (platform) is known.
5. The flash memory type (NOR, SD or EMMC) is known or can be identified from the Reference Manual.
6. A dedicated, empty S32 Design Studio workspace folder (not the user's normal workspace) is
   available or can be created. Never reuse a workspace the user is actively working in, and never
   silently launch S32DS into its last-used workspace - confirm or create a scratch workspace first.
7. Whether the new device is a **variant of an already-supported chip in the same family**
   (e.g. same command set/LUT structure, different density) or a genuinely new memory. This
   determines the starting point for source selection (see `## Steps`, step 3).

## Required inputs

Collect or confirm the following before starting:

- `s32flashtool_folder` (installation root)
- `s32ds_folder` (installation root) or a running S32DS instance
- `target_platform` (e.g. `S32N79`, `S32G2xx`)
- `flash_memory_type` (`NOR` / `SD` / `EMMC`) and, for NOR, the bus protocol (`SPI` / `QSPI` / `OctalSPI` / `hyperbus`)
- the new flash device's part number and reference manual/datasheet
- a dedicated scratch S32DS workspace path (do not default to the user's existing workspace)

### Optional inputs
- the part number of a closely-related, already-supported sibling device whose `Algo/<chip>/`
  sources should be used as the starting point

## Datasheet extraction technique

Reference manuals/datasheets are typically large PDFs; do not try to read them with `read_file`
directly for anything beyond a quick skim. Use this technique instead (validated against a
~750 KB extracted text file):

1. Convert the PDF to text with layout preserved, for example in <out>.txt.
2. Locate the sections of interest: useful terms: `hybrid`, `uniform sector`, `sector architecture`, `latency`, the specific
   mode-register/configuration-register names used by the sibling algorithm's LUT tables.
3. Record, at minimum: sector map(s) (uniform / top-hybrid / bottom-hybrid / complex-hybrid, with
   byte offsets), total density, read-latency / dummy-cycle tables for every command the sibling
   algorithm's LUT uses (array read, status/config register reads, RSFDP, unique ID, CRC, etc.),
   and the device ID bytes (density byte, family byte).

## Steps

1. Confirm the target processor.
2. Confirm the flash memory type (NOR, SD or EMMC) either from the user or from the Reference Manual.
3. Select the appropriate project to open, and identify the closest existing chip to use as a starting point:
    - for `EMMC` use `FlashSDK_Ext\eMMC`
    - for `SD` use `FlashSDK_Ext\SD`
    - for `NOR`:
      - if target platform (processor) is S32N, use `FlashSDK_Ext\xSPI`.
      - if target platform (processor) is NOT S32N, use `FlashSDK_Ext\qSPI` when standard SPI or Quad or Octal SPI are to be used. Use `FlashSDK_Ext\qSPI_hyperbus` for hyperbus (hyperflash) protocols.
    - List the project's `Algo/` subfolder; if a sibling device in the same family (same vendor, same command set, different density) already has an `Algo/<chip>/` folder, prefer cloning that one over the project's default configuration - it minimizes the LUT/command rework in step 9.
4. Import the project in S32 Design Studio into a **dedicated scratch workspace** (new or empty
   folder you created or confirmed with the user). Preferable, use or launch S32 Design Studio as a **GUI
   instance** (not headless) and drive it via its **MCP** actions (e.g. `start_tool`-style action
   with the GUI/RPC bridge). Do not let a `start_tool`-style action default to the
   IDE's last-used/"recent" workspace - if it does, stop, close that instance, and relaunch with
   the scratch workspace path explicit. Record the workspace path; this skill might restart the IDE
   more than once.

   > **Optional:** If `git` is available, this is a good point to propose initializing a repository
   > and committing the baseline configuration before any edits. This makes all subsequent source
   > and registry changes reviewable as diffs. This step is not required to proceed.

5. Identify an appropriate existing build configuration to use as the pristine baseline (avoid
   `debug`; prefer the sibling chip's release configuration identified in step 3).
6. Build that baseline configuration first, purely to validate the toolchain/installation before
   touching any source. Confirm 0 errors (-> Failure Mode 1 if this check fails). Then locate the
   produced artifact: do not assume its name matches the chip id - project settings commonly name
   it differently (e.g. a chip `S28HS01GT` producing `fsdk_xSpi_s28hs01gt.bin`). Search the build
   output folder (e.g. `dir /s /b *.bin *.elf`) rather than guessing the filename.
7. Create a new build configuration cloned from the baseline, for the new flash memory. If the
   live IDE action surface has no direct "duplicate configuration" RPC action, clone it by
   programmatically duplicating the relevant `<configuration>` block(s) in the project's
   `.cproject` file (new config id, new artifact/output name, any config-specific `-D<CHIP>`
   preprocessor define). Do this with a small script rather than hand-editing raw XML in place, so
   the edit is reproducible and reviewable.
8. The running IDE instance caches project configuration lists. After editing `.cproject`
   externally (step 7) or any other external file edit while S32DS is running, a live
   `getProjectInfo`-style query may still show the old configuration list (-> Failure Mode 3 if
   this happens). Restart the S32DS instance (same workspace) before continuing, then re-query
   project info and confirm the new configuration is visible before building it.
9. Locate the flash identity struct - typically `struct_init.c`, but confirm by searching for
   `FlashInfo` in the project sources if the file name differs. Update `FlashInfo` and `MatchInfo`
   (the flash identity strings). `MatchInfo` helps identifying the currently loaded algorithm and
   is a subset of `FlashInfo`.
10. Update all remaining flash geometry and timing parameters. Compare the new flash memory's
    sector sizes and sector architecture (from `## Datasheet extraction technique`) with the ones
    used in the opened project, and cross-check every value against the datasheet extraction from
    step 3 of the preconditions / `## Datasheet extraction technique` - do not copy sibling values
    without explicit datasheet confirmation (-> Failure Mode 2 if values are wrong). Among others,
    pay attention to `NUMBER_OF_SECTORS`, `BYTES_PER_PAGE`, `BYTES_PER_SECTOR`,
    `FLASH_TOTAL_SIZE`/density, device-ID matching, commands, and dummy/latency cycles for every
    command the algorithm issues (not only the array-read command - status register,
    volatile-register, RSFDP, unique-ID and CRC reads commonly have different dummy cycle counts
    from the array-read path and are easy to miss). Depending on the target processor, the QSPI
    module might require modifications to the module access functions (for example use of FSM,
    etc). This step covers every parameter other than the identity strings updated in step 9.
11. Build the new flash memory algorithm configuration.
12. Verify the new binary (-> Failure Mode 5 if this check fails) is actually distinct from the
    baseline and correctly tagged before installing it: compare file sizes, and
    `strings`/`findstr`-search both binaries for the device-name string embedded by
    `struct_init.c` (e.g. `Device: <Vendor> <NewPartNumber>` vs. the baseline's string). Do not
    proceed to install a binary that is byte-identical to the baseline or still reports the old
    device name.
13. Before copying, check whether `flash/<name>.bin` already exists in the S32 Flash Tool
    installation. If so, copy it to `<scratch_backup_dir>/flash/<name>.bin.bak` (the same scratch
    location used in step 14, outside the installation's active folders). Then copy the new flash
    memory algorithm binary into the installation's `flash` subfolder.
14. Go to subfolder `configs` of the S32 Flash Tool installation and create a backup copy of the
    `flash_devices.xml` file (e.g. `flash_devices.xml.old`), in a scratch location outside the
    installation so it is not mistaken for an active config.
15. Add the algorithm info to the `<algorithms>` section in `flash_devices.xml` with the
    appropriate `<id>`, `<name>` and `<path>`. If XSPI or QSPI, also add `<qspi>true</qspi>`. For
    example, a QSPI NOR device entry looks like:

    ```xml
    <!-- Example entry for a QSPI NOR device -->
    <algorithm>
      <id>fsdk_xSpi_newchip</id>
      <name>New Chip (256 MB, OctalSPI)</name>
      <path>flash/fsdk_xSpi_newchip.bin</path>
      <qspi>true</qspi>
    </algorithm>
    ```

    Save the file.
16. Still in the subfolder `configs` of the S32 Flash Tool installation, create a backup copy of
    the target platform file (like `S32N7x.xml`, `S32G2xx.xml`).
17. If the section `<algorithms><includes>` exists in the platform file, add the new algorithm id
    as a new element `<include>`.
18. Optionally, the new algorithm might need to be "excluded" in other platform files where it
    does not apply.
19. Restart (or start) the S32 Flash Tool GUI. The GUI reads `flash_devices.xml` and the platform
    XML only at startup; an already-running GUI/RPC session will not pick up the registry edits
    from steps 15-18 without a restart, even though its RPC session (`hello`) still responds
    (-> Failure Mode 7 if the new algorithm does not appear).
20. In GUI, select the appropriate target and the new algorithm to validate the correct
    configuration (see `## Validation loop`).

## Validation loop

After building the new flash algorithm binary and configuring the S32 Flash Tool GUI, validate in
this order, preferring steps that do not require hardware or a destructive action:

1. **Static/no-hardware checks** (always do these first):
   - the new binary's embedded device-name string matches the new part number (see step 12).
   - `flash_devices.xml` and the platform XML are well-formed and contain exactly the intended
     `<algorithm>`/`<include>` additions (diff against the backups from steps 14/16).
   - the GUI (after restart) lists the new algorithm as selectable for the target platform.
2. **Hardware checks** (only if a board is connected and the user wants to go further than
   registering the algorithm):
   - load target and algorithm -> the flash algorithm name is correctly returned in the console /
     `gui.getOperationStatus` output.
   - read a portion of the flash memory via `s32flashtool-read-flash` or `s32flashtool-get-flash-id`.
   - program a test blob via `s32flashtool-upload-file-to-flash` (follow that skill's own
     confirmation contract) and verify the known content afterward.
3. Do not claim the new algorithm "works" based only on step 1. Hardware validation (step 2)
   requires an explicit user request and the board physically present and in serial boot mode;
   if it was not performed, say so explicitly rather than implying it was.

## Failure modes

Recognize these failures from tool output and respond accordingly. Never auto-retry a destructive operation. On any failure, report the exact tool output before proposing next steps.

| # | Failure | Symptom | Interpretation | Response | Relevant Steps |
|---|---|---|---|---|---|
| 1 | Build error on pristine example | The initial build (on the FlashSDK baseline, before any edits) failed | The correct GCC/toolchain might not be installed, or the project was imported into the wrong workspace | Report as error; do not proceed to edit sources. Verify toolchain via `s32ds-analyze-project`. | 6 |
| 2 | Target / algorithm mismatch | Algorithm does not match device; flash not detected; device ID mismatch | Wrong `target` and/or `algorithm` for the board or flash device, or sector/density values copied from the wrong sibling | Stop. Re-check the datasheet values from `## Datasheet extraction technique` against the values actually compiled into the binary. | 9, 10 |
| 3 | Stale configuration list in the IDE | A newly cloned build configuration does not appear in `getProjectInfo`/equivalent after editing `.cproject` externally | The running IDE instance cached the old project model | Restart the S32DS instance on the same workspace, then re-query before building. | 8 |
| 4 | Workspace launched into the wrong location | `start_tool`-style action reports a workspace path the user did not request (e.g. a "recent"/default workspace) | The launch call omitted an explicit workspace parameter | Stop, terminate that instance, relaunch with the scratch workspace path explicit. Never continue working in an unintended workspace. | 4 |
| 5 | New binary indistinguishable from baseline | Same file size as baseline, or device-name string still reports the old part number | Edits did not take effect, wrong build configuration was built, or stale object files were reused | Do not install this binary. Rebuild (consider a clean build) and re-verify. | 12 |
| 6 | Datasheet text search returns nothing | A semantic/content search over the extracted datasheet text yields 0 results for terms known to exist | The search tool used does not reliably index this kind of layout-preserved table text | Fall back to a line-numbered literal search (e.g. `findstr /n`) over the extracted `.txt`, per `## Datasheet extraction technique`. | N/A (datasheet extraction technique) |
| 7 | Registry edit not reflected in GUI | New algorithm does not appear as selectable after editing `flash_devices.xml`/platform XML | The GUI/RPC session was reused instead of restarted, or the wrong platform file (or wrong `<includes>` section) was edited | Restart the GUI; confirm the edited platform file matches `target_platform`; diff against the backup to confirm the edit was saved. | 14, 16, 19 |
| 8 | GUI `model.get` unavailable | Attempting to read back a GUI model key after `model.setFullConfig...` returns `UNKNOWN_ACTION` or similar | This build's RPC surface does not expose a generic model readback action | Do not block on readback; trust the `{"updated": true}`-style response from `model.setFullConfig...`, and confirm behavior via the next `flash.click*`/`gui.getOperationStatus` result instead. | N/A |

## Rollback

If the GUI fails to start or behaves incorrectly after registry edits:

1. Restore `flash_devices.xml` from the backup created in step 14.
2. Restore the platform XML from the backup created in step 16.
3. Remove the binary copied in step 13 (or restore the previous file from the `.bak` backup made
   in that same step).
4. Restart the GUI and confirm it returns to the pre-edit state.

## Guardrails

**Scope**
- Only build a new flash algorithm binary from the delivered FlashSDK example projects (via
  S32 Design Studio import/build, CLI headless build, or live IDE actions) and register it in the S32 Flash Tool installation's `flash_devices.xml` / platform XML files.
- Do not program files to a real device, erase flash, write RCON, or execute SRAM images from this skill. Recovery: hand off to the correct sibling skill (`s32flashtool-upload-file-to-flash`,
  `s32flashtool-erase-flash`, `s32flashtool-write-rcon`, `s32flashtool-sram`) and follow that
  skill's own confirmation contract.

**Destructive actions (confirmation contract)**
- Editing `flash_devices.xml` or a platform XML file in the S32 Flash Tool installation is a
  persistent, shared-state change (it affects every future GUI/CLI session using that
  installation), and copying a binary into the installation's `flash` folder may silently
  overwrite an existing algorithm file. Treat both as destructive to the installation's
  configuration, even though no target hardware is touched.
- Always create a backup of every file you are about to modify or overwrite (`flash_devices.xml`, the platform XML, and any existing `flash/<name>.bin`) before changing it, and keep the backups outside the installation's active `configs`/`flash` folders.
- Require an explicit user confirmation phrase (e.g. "yes, update registry") before writing to
  `flash_devices.xml`, the platform XML, or overwriting an existing file in `flash/`. Preview the exact diff/content to be written first.
- Never perform the optional hardware validation step (`## Validation loop`, step 2) without the confirmation contract of the specific operation skill being invoked (`s32flashtool-upload-file-to-flash`,
  etc.) - this skill does not carry its own hardware-programming confirmation.
- If a registry edit corrupts the installation or the GUI misbehaves afterward, follow `## Rollback` immediately rather than attempting further live edits.

**Refuse-and-escalate**
- Missing/ambiguous installation folder, S32DS location, target platform, flash memory type, or
  reference manual: stop and ask.
- If the datasheet does not clearly state a value needed for a safe algorithm (sector layout,
  dummy cycles, device ID), stop and ask the user rather than guessing or copying a sibling's value without confirming it applies.
- If the IDE launches into an unexpected/default workspace, stop and ask before continuing (see
  Failure mode 4).

**Output contract**
- Report, for every registry file touched: the backup path created, the exact lines added, and
  confirmation that the GUI was restarted afterward.
- Report the final build result (binary name, size, embedded device-name string) before it is
  copied into the installation.
- State explicitly whether hardware validation was performed; never imply it happened if it did
  not.

## Out of scope

- Writing a flash algorithm from scratch without any existing FlashSDK example or sibling device to start from - escalate to the user for a vendor-supplied algorithm or template.
- Programming, erasing, or reading a real device, or executing SRAM images - see the sibling
  operation skills.
- Deciding which S32DS toolchain/SDK to install - see `s32ds-install-tools`.
- Parsing/validating arbitrary datasheet content unrelated to sector layout, timing, or device ID needed for the algorithm.
