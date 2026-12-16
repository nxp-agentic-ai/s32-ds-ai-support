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

from nxp.mcp.shared.install import OptionalStandaloneProvider


class S32FlashToolStandaloneProvider(OptionalStandaloneProvider):
    PROVIDER = "s32flashtool_standalone"
    COMPONENT = "s32flashtool"
    DISPLAY_NAME = "S32 Flash Tool"
    ARTIFACT_PATTERNS = ("s32flashtool", "s32ft")



__all__ = ["S32FlashToolStandaloneProvider"]
