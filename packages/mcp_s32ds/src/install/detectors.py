# Copyright 2026 NXP
#
# NXP Proprietary. This software is owned or controlled by NXP and may
# only be used strictly in accordance with the applicable license terms.
# By expressly accepting such terms or by downloading, installing,
# activating and/or otherwise using the software, you are agreeing that
# you have read, and that you agree to comply with and are bound by,
# such license terms.  If you do not agree to be bound by the applicable
# license terms, then you may not retain, install, activate or otherwise
# use the software.

"""Filesystem detector for S32 Design Studio."""

from __future__ import annotations

from pathlib import Path

from nxp.mcp.shared.detect import S32DS_COMPONENT, DetectorSpec, parse_s32ds_version
from nxp.mcp.shared.detect import scan


def _nxp_roots() -> list[Path]:
    # Resolved through the module rather than a captured reference so the roots
    # can be redirected (tests, a non-standard install location) after import.
    return scan.default_scan_roots()


# Installs land in a version-named folder under an NXP root, e.g.
# C:/NXP/S32DS.3.6.10. Both launcher names are listed - s32ds.exe/s32dsc.exe on
# Windows, s32ds on Linux - so whichever exists proves the install without the
# spec having to branch on the platform.
S32DS_DETECTOR = DetectorSpec(
    component=S32DS_COMPONENT,
    display_name="S32 Design Studio",
    roots=_nxp_roots,
    dir_pattern=r"^S32DS\.\d+\.\d+(?:\.\d+)?$",
    version_from=parse_s32ds_version,
    executables=("s32ds.exe", "s32dsc.exe", "s32ds"),
    # The launchers sit in the installation root in current releases and under
    # eclipse/ in older ones.
    exe_subdirs=("", "eclipse"),
    notes="Hosts Eclipse p2 installs; required before any update site can be installed.",
)
