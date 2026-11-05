---
name: s32ds-install-tools
description: >-
  Install, upgrade, reinstall or provision an NXP tool from a local installer,
  setup exe, folder of installers or Eclipse p2 update-site zip, and detect or
  repair a tool that is missing. Covers S32 Design Studio (DS, S32DS) and
  anything delivered as an Eclipse p2 update site - RTD, Platform SDK,
  add-ons, MCP server repository zips. Triggers on "install DS", "install
  S32DS from <path>", "install this exe", "silent install", "unattended
  install", "set up Design Studio on this machine", "add RTD to my S32DS",
  "install this update site zip", "upgrade S32DS", "the tool is not
  installed", or any task blocked by an absent tool. This skill owns the
  install - it selects the installer flags and renders the installer
  properties. Never hand-write an installer command line in a shell instead
  of using this skill.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.0.0"
  tags: '[install, detection, provisioning, s32ds, update-site, p2, package-manager]'
---

# Install an NXP tool

## When this skill applies

Any request to install, upgrade, reinstall or provision an NXP tool - whether
the tool is missing or not. "Install DS from `<path>`" is the central case, not
an edge case: the user has already supplied the artifact and is asking for the
install to happen.

**A supplied path short-circuits discovery.** When the user names a file,
folder, exe or zip, go straight to `tool.install_from_artifact` with that path.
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
| `tool.install` | install a named component |
| `tool.install_from_artifact` | install whatever a given file or folder is |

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
  `https://www.nxp.com/app-autopackagemgr/automotive-software-package-manager:AUTO-SW-PACKAGE-MANAGER`
  Append `?currentTab=0&selectedDevices=<FAMILY>` to pre-filter it, e.g.
  `selectedDevices=S32K3`.
- S32 Design Studio product page (offered for `s32ds` only):
  `https://www.nxp.com/design/software/development-software/s32-design-studio-ide`

The generic software-catalog URL is still to be filled in. When a `url` is
empty, say the location has not been recorded yet and ask the user to use the
download page they know.

Both recorded pages need NXP sign-in and licence acceptance, so the download is
always the user's to perform.

### 4. Ask for the artifact

Once the user has downloaded it, call either:

- `tool.install_from_artifact` with `path` - preferred when the user names a
  file. The artifact's shape picks the method and its filename picks the
  product, so nothing else has to be stated.
- `tool.install` with `component` and `installerPath` - when the component is
  known and the file is just an input.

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
| `requires_existing_s32ds` | which Design Studio to install into (`s32dsPath`) |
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
- Do not retry a `requires_*` status unchanged. It will return the same thing;
  something has to be answered first.
- Do not retry a failed p2 install yourself, with fewer `iuIds` or otherwise,
  without asking the user. The tool already made its one missing-only retry.
