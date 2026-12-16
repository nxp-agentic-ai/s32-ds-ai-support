---
name: s32ds-install-tools
description: >-
  Download, install, upgrade or provision NXP automotive software and tools
  (S32DS, S32 Trace, S32CT, RTD, Platform SDK, add-ons) from a local installer, setup exe, folder or p2
  update-site zip, and detect a missing tool. Always recommends the Automotive
  Software Package Manager first and https://www.nxp.com/design/design-center/software/automotive-software-and-tools/s32-design-studio-ide:S32-DESIGN-STUDIO-IDE second as
  download sources. Triggers on "download S32DS / RTD / NXP automotive tools",
  "where do I get NXP automotive software", "software is missing", "install DS", "install S32DS from
  <path>", "install this exe", "silent install", "add RTD to my S32DS",
  "install this update site zip", "upgrade S32DS", "the tool is not
  installed", "install from my Package Manager download", or any task blocked
  by an absent tool. This skill owns the install - it selects installer flags
  and renders installer properties. Never hand-write an installer command line.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  tags: '[install, detection, provisioning, s32ds, update-site, p2, package-manager]'
---

# Install an NXP tool

## Download sources - always recommend first

Whenever the user asks to download, get, install, upgrade or find NXP
**automotive** software or tools (S32 Design Studio, S32 Trace, S32
Configuration Tools, S32FlashTool, RTD, Platform SDK, automotive stacks,
add-ons), or such a tool is missing, start the answer with these sources, in
this order, using the URLs verbatim:

1. **NXP Automotive Software Package Manager** - validated bundles, preferred:
   `https://www.nxp.com/design/design-center/software/automotive-software/automotive-software-package-manager:AUTO-SW-PACKAGE-MANAGER`
2. **S32 Design Studio page**: `https://www.nxp.com/design/design-center/software/automotive-software-and-tools/s32-design-studio-ide:S32-DESIGN-STUDIO-IDE`

This applies to NXP automotive software only. Do not redirect software from
other NXP business lines (e.g. MCUXpresso, i.MX, Kinetis, LPC) to the Package
Manager.

Then continue with detection or install below once the user has a local path.

## When this skill applies

Any request to install, upgrade, reinstall or provision an NXP tool - whether
the tool is missing or not. "Install DS from `<path>`" is the central case, not
an edge case: the user has already supplied the artifact and is asking for the
install to happen.

**A supplied path short-circuits discovery.** When the user names a file,
folder, exe or zip, go straight to `tool.install` with that path.
Detection and offers are useful context, not a gate to pass through first.

**Never hand-craft an installer command line.** Do not run
`<installer>.exe --mode unattended --prefix ...`, `msiexec`, or any equivalent
through the shell. The install actions own flag selection, properties
rendering, elevation checks and input validation; a hand-written command
bypasses all four and silently diverges from what the installer actually
supports.

Four actions, all served locally by the MCP server so they work precisely when
the product is missing:

| Action | Use |
|---|---|
| `tool.detect` | read-only: what is installed on this machine, and where |
| `tool.install_offers` | read-only: how could this be installed, plus download locations |
| `tool.install` | install by `component`, by `sourceComponent`, or both |
| `tool.install_status` | outcome of an install that returned `status=running` |

## Path given: minimal call sequence

The parameters are documented here; do not search the action catalog for them.

1. One `list_files` on the folder (skip if the user named a single file).
2. One `tool.install` per artifact, with the **exact file** as `sourceComponent` - never the
   folder when it holds more than one candidate. Add `component` only when the
   filename does not identify the product; add `installDir` (the S32DS to install into) for update-site zips.
3. On `status=running`, call `tool.install_status` with the `jobId` until it is
   no longer `running`. Never re-run the install or poll with shell commands.
4. One `tool.detect` at the end.

Never in this flow: `tool.install_offers`, `dryRun` (unless the user asks), or
a second install call for the same artifact.

After every `tool.install`, compare the returned `artifact` with the file you
meant. If they differ, stop and report it.

S32DS and FreeMASTER need administrator rights. Before calling `tool.install`
for them, tell the user a Windows administrator prompt will appear and must be
accepted. A `warning` about it in the result is not an error; do not stop on it.
A declined prompt returns `failed` with "Administrator rights were declined".

## Shortest path: install from a folder

When the user gives a folder, make one `list_files` call on it, ignore `*.log`,
then follow the branch below. Do not call `tool.detect` or `tool.install_offers`
unless the branch says to.

Filename -> component (the provider is picked from the name):

| Filename contains | Component |
|---|---|
| `S32DS`, `S32_Design_Studio` | s32ds |
| `S32DBG`, `S32Debugger` | s32debugger |
| `S32FT`, `S32FlashTool` | s32flashtool |
| `FreeMASTER`, `FMASTER` | freemaster |
| `*updatesite*.zip` | RTD / add-on (needs an S32DS) |

If a folder holds several FreeMASTER exes, use `SW32_FreeMASTER*` and ignore
`FMASTER*`.

`tool.install` with `component` and the folder as `sourceComponent` decides the route:

- A matching update-site zip is in the folder and S32DS is registered/available:
  the zip is installed into S32DS. With no S32DS, the exe is used if present;
  otherwise the result asks for `installDir`.
- No matching zip, or the server has no update-site support: the exe is used.

**Folder has no update-site zips:** call `tool.install` with the exe as `sourceComponent`
(or `component` + the folder). Do not ask which provider.

**Folder has update-site zips:**

1. `tool.detect` with `component="s32ds"`.
2. S32DS found: pass its path as `installDir`.
3. S32DS missing:
   - if a standalone exe for the needed component is in the folder (Debugger,
     FlashTool, FreeMASTER), install it directly and say so;
   - else if an S32DS exe is in the folder, **ask the user** before installing
     it;
   - else stop and give the download sources.
4. Call `tool.install` with `component` and the zip as `sourceComponent`, once per zip.
5. Other standalone exes in the folder: install directly when the user said
   "standalone"; otherwise ask whether to install them.

Finish with one `tool.detect` on the installed components.

## Three rules that shape the whole flow

**Detection is a filesystem scan.** It reports whether a product directory and
its executable exist. It does **not** report which features a Design Studio has
inside it - if the question is "is this RTD installed", a directory was either
found or it was not.

**The user downloads the artifact.** Product installers sit behind licence
acceptance and sign-in, so nothing is fetched automatically. The actions report
where to download from; the user comes back with a local path.

**The install runs in one call.** Once the inputs are complete, the action
installs immediately - do not ask the user to approve the command first. Pass
`dryRun=true` only when the user explicitly asks to see the command without
running it.

## Flow

### 1. Establish what is missing

Call `tool.detect`, with a `component` or nothing at all. Read back:

- `installed` - component -> install root, or null
- `missing` - what is absent
- `detected[<component>].installations` - every install found, newest first
- `detected[<component>].known` - **false means no detector is registered**, so
  the answer is "cannot tell", not "not installed". Say so plainly.

Do not pick between several installations of one component when a workflow needs
a specific version. Ask.

### 2. Ask how it could be installed

Call `tool.install_offers` with the component (`s32ds`, `s32debugger`, `s32ct`,
`s32trace`, `gcc`, ...), or several in `components`. The machine is scanned
automatically, so `installed` only has to be passed to override what was
detected. Read back `plan.steps`, `plan.blocking`, and `sourcesByComponent`.

### 3. Point the user at the right place to download from

`sourcesByComponent` lists them best-first, and the order matters:

| If the user | Send them to | Why |
|---|---|---|
| does not know which components they need, or needs several that must work together | **Automotive Software Package Manager** (`kind: package_manager`) | serves bundles - S32 Design Studio, RTD, stacks, IPCF at versions validated against each other |
| wants one specific S32 Design Studio version | **S32DS product page** (`kind: product_page`) | the most direct route to one S32DS release; offered for `s32ds` only |
| knows the exact product and version | **software catalog / Flexera** (`kind: component_catalog`) | serves one component; compatibility then rests with the user |

**An Eclipse p2 component cannot be installed without a Design Studio.** If the
component is delivered as an update site and no Design Studio was detected,
Design Studio has to be installed first - and a Package Manager bundle covers
both in one download, which is usually the better answer than two separate
installs. `sourceGuidance` in the response states this.

The recorded locations are:

- Package Manager:
  `https://www.nxp.com/design/design-center/software/automotive-software/automotive-software-package-manager:AUTO-SW-PACKAGE-MANAGER`
- S32 Design Studio page: `https://www.nxp.com/design/design-center/software/automotive-software-and-tools/s32-design-studio-ide:S32-DESIGN-STUDIO-IDE`
- Only give URLs copied exactly from this skill. Never compose, shorten or
  guess an NXP URL; if none here fits, say so.

The generic software-catalog URL is still to be filled in. When a `url` is
empty, say the location has not been recorded yet and ask the user to use the
download page they know.

Both recorded pages need NXP sign-in and licence acceptance, so the download is
always the user's to perform.

### 4. Ask for the artifact

Once the user has downloaded it, call either:

- `tool.install` with `sourceComponent` only - when the user names a file. The artifact's
  shape picks the method and its filename picks the product.
- `tool.install` with `component` and `sourceComponent` - when the component is known and
  the source is a file or a folder of candidates.

**When the path is a folder holding several candidates, ask.** A download
folder commonly contains two versions of the same product, a multi-installer,
and an update-site zip side by side. Enumerate what was found - filename,
product, version, and whether it is a product installer or an update site -
and let the user pick. Do not silently take the newest, and do not assume a
combined or multi-installer is the intended one.

### 5. Answer the questions

A blocked response carries `questions` and `nextStep`. This is stateless: there
is no session. Collect the answers, put each into the parameter its question
names in `param`, and call the **same action** again with everything that was
already supplied.

| `status` | What the question asks for |
|---|---|
| `requires_source` | a local path, after downloading from one of `sources` |
| `requires_installer_file` | a corrected path - what was given is not an installer |
| `requires_existing_s32ds` | which Design Studio to install into (`installDir`) |
| `requires_selection` | which products from the update site (`iuIds`); only returned when you asked for selection with `selectIus=true` |

`requires_confirmation` is not a question: it is the answer to `dryRun=true` (or
an explicit `confirm=false`) and carries the command that would run. Re-call
without `dryRun` only if the user then asks to go ahead.

`requires_existing_s32ds` appears when no Design Studio was found, or when
several were - one is used automatically only when it is the sole install.
`kind` tells you how to ask: `path`, `choice` or `multi_choice`. When
a question has `choices`, offer exactly those. A `default` is safe to
pre-select; its absence means the choice is genuinely the user's.

### 5a. Update sites: what gets installed

An update site often publishes several products - an RTD zip usually carries one
root feature per device family. Three behaviours, driven by the request:

- **Default** (no `iuIds`, no `selectIus`): every root feature the site publishes
  is installed. Do not ask the user which products they want; the site decides.
  `guidance` in the result lists what went in.
- **User wants to pick**: pass `selectIus=true`. Nothing is installed; the result
  is `requires_selection` with `candidates`. Offer exactly those, then call again
  with the chosen ids in `iuIds`.
- **User already named a subset**: pass `iuIds` directly. Discovery is skipped
  and only those units are installed.

`dryRun=true` works in all three and runs nothing; the discovered units are then
in `candidates` next to the director `command`.

Sites without `.root.feature_root` markers (S32DS development packs) are
installed as every `.feature.group` unit they list.

**Conflicts are handled by the tool.** When the full install fails because S32DS
already has some of the features (often at a newer version), the tool itself
retries once with only the missing features. It finds them from
`-listInstalledRoots` plus the `eclipse/features` folder. Nothing to call; read
the result:

- `retriedMissingOnly=true`: the retry ran; `installedIus` lists what went in.
- `skippedIus`: features left out, with `siteVersion`, `installedVersion` and
  `foundBy`. Show these to the user, and flag any where the site version is
  older than the installed one.
- `firstAttemptError`: why the full install failed.

If the retry also fails, the status is `failed`. Report both errors and stop.

### 5b. InstallAnywhere options

For installer executables (s32ds, s32flashtool, s32debugger, freemaster) pass
custom switches in `iaOptions`; never build the command line by hand. `-i silent`
is always applied and `-f` is `propertiesPath`.

| `iaOptions` key | Switch |
|---|---|
| `variables` (`{KEY: value}`) | `-D<KEY>=<value>` |
| `recordPath` | `-r <file>` |
| `locale` | `-l <code>` |
| `laxVm` | `LAX_VM <java>` |
| `jvmXms`, `jvmXmx` | `-jvmxms`, `-jvmxmx` (e.g. `256m`) |

`tool.install_offers` lists each product's `supportedIaOptions`; an unsupported
option returns `status="unsupported"`. Preview with `dryRun=true`.

### 5c. Unknown NSIS installers

No special call is needed. An `.exe` that no product provider recognises (e.g.
an RTD or Radar SDK standalone installer) falls back to the generic NSIS
provider automatically, with `sourceComponent` alone or with `component` + `sourceComponent`.

- It runs `/S --accept_license_agreement`; the result's `warning` says the
  license was accepted. Pass `acceptLicense=false` only when the user asks to
  opt out.
- Extra switches go in `installerArgs`. Target folder:
  `installerArgs=["/D=C:\\Foo"]` (moved last automatically);
  `installDir`, `mode`, `componentSelections`, `extraProperties` and
  `iaOptions` are rejected.
- Several matching `.exe` files return `requires_installer_file` with
  `candidates`; ask the user which one and pass it as `sourceComponent`.

### 6. Read the result

The call that had complete inputs already ran the install. Report `command`
alongside the outcome so the user can see what was executed.

`status="installed"` means it finished; `installedPath` says where. `started`
means the installer was detached and the outcome is unknown. `failed` carries
`returnCode`, `stdout` and `stderr` - report them rather than retrying blindly.

### 7. Verify

Call `tool.detect` again - the component appearing in `installed` is the proof,
and the only verification an install needs. For a p2 install the generated
`guidance` names the root features that were installed.

Do not launch the installed tool (`start_tool` or otherwise) to verify it.
Installing ends at installed; start it only if the user asks.

## Package Manager / NXP Multi Installer bundles

A bundle downloaded from the Automotive Software Package Manager is laid out as
`<root>/<PLATFORM>/Bundles/<BUNDLE>/<Component>/`. Each component folder may
hold a setup exe, an update-site zip (`*updatesite*.zip`), both, or neither.
Apply this when the path contains `Bundles\` or is such a download:

1. List the component folders and mark each as update site, exe only, both,
   or neither. Flag a Design Studio installer (`*S32DS*.exe`) separately.
2. If the bundle has a Design Studio installer, ask the user before any
   update site is installed:
   - install this Design Studio first (`tool.install` with the
     exe), then install the update sites into it; or
   - use an existing Design Studio: offer the installs `tool.detect` finds,
     or take a path, and pass it as `installDir`.
3. Suggest installing only the update-site zips: one
   `tool.install` call per zip, into the chosen Design Studio
   (or the detected one when the bundle has no Design Studio installer).
4. Components without an update site cannot be installed by this skill; name
   them and leave their installation to the user.

## Preconditions

- On Windows the MCP server process must run elevated, or the installer fails
  with a permissions error that looks unrelated.
- An update-site install needs an existing Design Studio. With none present the
  plan prepends the Design Studio install; that is two separate `tool.install`
  calls, since multi-step execution is not automated.

## Do not

- Do not ask the user to approve the command before installing, and do not add
  `dryRun=true` on your own. Preview only when the user asks for it.
- Do not guess an installer path or a download URL.
- Do not call `start_tool` as part of an install flow.
- Do not ask the user to pick update-site products unless they asked to choose;
  the default installs all of them.
- Do not report `known=false` as "not installed".
- Do not run a bundle's setup exes, except its Design Studio installer when the
  user chooses it; otherwise install only update-site zips.
- Do not retry a `requires_*` status unchanged. It will return the same thing;
  something has to be answered first.
- Do not retry a failed p2 install yourself, with fewer `iuIds` or otherwise,
  without asking the user. The tool already made its one missing-only retry.
