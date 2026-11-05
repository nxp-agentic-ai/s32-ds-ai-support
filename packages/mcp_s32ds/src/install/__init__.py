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

"""S32DS install providers and detector, registered into the shared registries.

Registration happens here at import time so the set of providers is
deterministic, mirroring the hand-written ``STATIC_ACTIONS`` tuple.

S32 Design Studio is the only product that can host Eclipse p2 installs, so
this package also owns the p2 providers for anything delivered into an existing
installation.
"""

from nxp.mcp.shared.detect import register_detector
from nxp.mcp.shared.install import INSTALL_PROVIDERS

from .detectors import S32DS_DETECTOR
from .p2_providers import UPDATE_SITE_COMPONENT, S32dsP2Provider
from .s32ds_provider import S32dsProvider

register_detector(S32DS_DETECTOR, replace=True)
for _provider in (S32dsProvider(), S32dsP2Provider()):
    INSTALL_PROVIDERS.register(_provider, replace=True)

__all__ = ["S32DS_DETECTOR", "S32dsProvider", "S32dsP2Provider", "UPDATE_SITE_COMPONENT"]



