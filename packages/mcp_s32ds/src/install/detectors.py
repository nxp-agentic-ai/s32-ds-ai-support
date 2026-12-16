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

from nxp.mcp.shared.detect import S32DS_COMPONENT, DetectorSpec, read_s32ds_version
from nxp.mcp.shared.detect import scan


def _nxp_roots() -> list[Path]:
    # Resolved through the module rather than a captured reference so the roots
    # can be redirected (tests, a non-standard install location) after import.
    return scan.default_scan_roots()


# Install folder names vary (S32DS.3.6.10_Release, S32DS_3.6.11_demo, ...), so any
# first-level folder under an NXP root qualifies if it has eclipse/s32ds[.exe].
# The version comes from Welcome.txt in the install root.
S32DS_DETECTOR = DetectorSpec(
    component=S32DS_COMPONENT,
    display_name="S32 Design Studio",
    roots=_nxp_roots,
    dir_pattern=r".+",
    version_from_path=read_s32ds_version,
    executables=("s32ds.exe", "s32ds"),
    exe_subdirs=("eclipse",),
    notes="Hosts Eclipse p2 installs; required before any update site can be installed.",
)
