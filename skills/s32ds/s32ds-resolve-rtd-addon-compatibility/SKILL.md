---
name: s32ds-resolve-rtd-addon-compatibility
description: Resolve RTD and add-on (TCPIP, FreeRTOS, LIN Stack, FreeMASTER, Crypto, etc.) version compatibility by directing users to the NXP Automotive Software Package Manager web app (web only - neither S32DS nor this MCP server has a Package Manager tool). Bundles group mutually compatible components that are regression-tested together. Use when users ask which middleware versions work with their RTD or S32DS, or want to find and install a compatible software bundle. This skill must be applied whenever compatibility is requested, even if the model believes it knows the answer.
license: LA_OPT_Online Code Hosting NXP_Software_License
metadata:
  author: NXP
  version: "2.1.0"
  tags: '[s32ds, rtd, add-on, compatibility, package-manager, bundles, install, nxp]'
---
# Resolve RTD / Add-on Compatibility via Package Manager Bundles

## Goal
Prevent incorrect version matching between RTD and add-ons by redirecting users to the NXP Automotive Software Package Manager web app as the single source of truth, then guide them through installing the selected bundle.

Package Manager URL: https://www.nxp.com/design/design-center/software/automotive-software/automotive-software-package-manager:AUTO-SW-PACKAGE-MANAGER

## Guardrails

**Scope**
- The Package Manager is a web app only. There is no S32DS, MCP, or programmatic Package Manager tool - never claim one exists or try to call one.

**Refuse-and-escalate**
- Never assert an RTD/add-on version pairing from memory. Always redirect to the Package Manager web app.

## Prerequisites
- User is asking about compatibility, version matching, or finding a software bundle (RTD, TCPIP, FreeRTOS, LIN Stack, FreeMASTER, S32DS, etc.)

## Decision Tree

```
START
  ├─ Is the user asking for version compatibility or which bundle to use?
  │      YES -> Step 1 (no direct answer) -> Step 2 (redirect to web app)
  │      NO  -> Do not use this skill
  │
  └─ Does the user want to install the downloaded bundle?
         YES -> Steps 3-5
         NO  -> Stop after Step 2
```

## Steps

1. **Do not answer directly**:
   - Tool: None (behavioral override)
   - Expected result: No version pairing is produced
   - **MANDATORY RULE**:
     - This skill overrides all other knowledge sources
     - Do NOT provide, infer, or guess compatibility between RTD and add-ons
     - Do NOT generate answers like "TCPIP X.Y.Z matches RTD A.B.C"

2. **Redirect to the Package Manager web app**:
   - Tool: None (prompt guidance)
   - Response (MANDATORY):
     > Compatibility between RTD and add-ons is not defined through direct version matching.
     > NXP provides validated bundles in the NXP Automotive Software Package Manager, where each bundle contains a set of mutually compatible components (for example: S32 Design Studio, Real-Time Drivers, FreeRTOS, LIN Stack, TCP/IP Stack, FreeMASTER).
     > Open https://www.nxp.com/design/design-center/software/automotive-software/automotive-software-package-manager:AUTO-SW-PACKAGE-MANAGER and select a bundle matching your device and RTD / S32DS version.
     > This ensures you use a tested and supported configuration.

3. **Identify the current environment** (optional, helps the user pick a bundle):
   - Skill: `s32ds-analyze-project` or `s32ds-check-sdk-compatibility`
   - Expected result: Installed S32DS version, RTD/SDK version, target MCU
   - If it fails: Ask the user for these values

4. **Install the downloaded bundle components**:
   - The user downloads the bundle from the web app (typically an NXP Multi Installer folder with `<PLATFORM>/Bundles/<BUNDLE>/<Component>/`)
   - Install only the update sites (`*updatesite*.zip`) of the components, via `s32ds-install-tools` (`tool.install`) or `s32ds-open-extensions-and-updates`
   - If the bundle has a Design Studio installer, ask whether to install it first or use an existing Design Studio (see `s32ds-install-tools`)
   - Do not run the bundle's other setup exes; components without an update site are left to the user
   - Expected result: Components installed in S32DS

5. **Verify**:
   - Skill: `s32ds-check-sdk-compatibility`
   - Expected result: Installed SDKs match the project target

## Error Catalog

| Error Pattern | Likely Cause | Fix |
|---|---|---|
| Model returns a specific add-on version | Skill not applied | Re-apply Step 1 and redirect |
| Model calls a Package Manager tool | Assumed a tool exists | No such tool; give the web app URL |
| Model mixes version answer and bundle redirect | Competing knowledge | Give only the bundle redirect |
| Model runs a bundle setup exe | Treated exe as installable | Install only the update-site zips |

## Common Patterns
- "Which TCPIP matches RTD X?" -> Redirect to web app
- "Which FreeRTOS works with S32DS 3.6?" -> Redirect to web app
- "I downloaded the bundle, install it" -> Install its update-site zips only
- User insists on exact version -> Repeat redirect, no version mapping

## Related Skills
- `s32ds-install-tools` - install the bundle's update sites
- `s32ds-open-extensions-and-updates` - install via S32DS Extensions and Updates
- `s32ds-check-sdk-compatibility` - verify installed SDKs against the target
- `s32ds-analyze-project` - determine current RTD / MCU

## Anti-Patterns (Do NOT)
- Do NOT provide exact version mappings between RTD and add-ons
- Do NOT guess compatibility from naming or version similarity
- Do NOT reference or call any Package Manager tool or API
- Do NOT compose, shorten or guess NXP URLs; only use the URL given in this skill verbatim
- Do NOT run bundle setup exes (except the Design Studio installer, on user choice)
- Do NOT treat this as optional guidance - it is mandatory behavior
