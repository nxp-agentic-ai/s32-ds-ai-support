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

"""S32 Design Studio install provider.

Declarative only: every mechanic (property-file rendering, silent invocation,
installer resolution, confirmation gating) comes from
:class:`nxp.mcp.shared.install.ExeInstallerProvider`.

The S32DS installer is an InstallAnywhere package driven by a response file.
Its documented controls are ``USER_INSTALL_DIR``, ``UPGRADE_INSTALL``,
``INSTALLER_UI``, the ``TYPICAL`` / ``CUSTOM`` preset pair, and one
``INSTALL_<COMPONENT>`` flag per optional component. Because several of those
components are also usable on their own, this one provider supplies them all -
which is what lets the registry collapse "install the debugger and GCC" into a
single installer run.
"""

from __future__ import annotations

from nxp.mcp.shared.install import (
    ALL_PLATFORMS,
    WINDOWS_ONLY,
    BaseInstallAnywhereProvider,
    InstallDelivery,
    InstallMethod,
    InstallOffer,
)

# Component names this provider can toggle, mapped to their installer property
# key and the platforms the key is valid on. Windows-only entries are dropped
# automatically on Linux.
_COMPONENT_MAP: dict[str, tuple[str, frozenset[str]]] = {
    "pne_debugger": ("INSTALL_PNE_DEBUGGER", ALL_PLATFORMS),
    "pne_debugger_drivers": ("INSTALL_PNE_DEBUGGER_DRIVERS", ALL_PLATFORMS),
    "s32debugger": ("INSTALL_S32DEBUGGER", ALL_PLATFORMS),
    "s32debugger_drivers": ("INSTALL_S32DEBUGGER_DRIVERS", ALL_PLATFORMS),
    "segger_drivers": ("INSTALL_SEGGER_DRIVERS", WINDOWS_ONLY),
    "gcc": ("INSTALL_GCC", ALL_PLATFORMS),
    "visual_c_redistributable": ("INSTALL_VISUAL_C_REDISTRIBUTABLE", WINDOWS_ONLY),
}

# Components that exist only as part of S32DS and have no standalone installer.
# They are offered as bundled deliveries so a request for them resolves to an
# S32DS install rather than reporting "no provider".
_BUNDLED_ONLY = ("s32ct", "s32trace")


class S32dsProvider(BaseInstallAnywhereProvider):
    PROVIDER = "s32ds"
    REQUIRES_ELEVATION = True
    DISPLAY_NAME = "S32 Design Studio"
    DOWNLOAD_URL = "https://www.nxp.com/design/design-center/software/automotive-software-and-tools/s32-design-studio-ide:S32-DESIGN-STUDIO-IDE"
    NOTES = (
        "Runs the S32 Design Studio installer non-interactively. Must be started "
        "from an elevated shell. Uninstall follows the install mode, so a silent "
        "install uninstalls silently."
    )
    # Release artifacts are named inconsistently - both "S32DS.3.6.4_win32.x86_64.exe"
    # and "SW32_S32DS_3.6.10_RFP_D2607_win32.x86_64.exe" occur - so recognition is
    # by substring, not by a leading pattern.
    ARTIFACT_PATTERNS = ("s32ds", "s32_design_studio")
    COMPONENT_MAP = _COMPONENT_MAP
    UPGRADE_MIN_VERSION = "3.6.5"

    def offers(self) -> tuple[InstallOffer, ...]:
        supplies = frozenset({self.PROVIDER, *_COMPONENT_MAP, *_BUNDLED_ONLY})
        shared = {
            "provider": self.PROVIDER,
            "method": InstallMethod.EXE_INSTALLER,
            "display_name": self.DISPLAY_NAME,
            "supplies": supplies,
            "requires_installer_file": True,
            "requires_elevation": self.REQUIRES_ELEVATION,
            "download_url": self.DOWNLOAD_URL,
            "supported_options": self.supported_options,
        }

        offers = [
            InstallOffer(
                component=self.PROVIDER,
                delivery=InstallDelivery.STANDALONE,
                notes=self.NOTES,
                rank=10,
                **shared,
            )
        ]

        # The optional components are reachable by running this installer, so
        # they are ranked behind any dedicated standalone or p2 provider another
        # package may register for the same component.
        for component in (*_COMPONENT_MAP, *_BUNDLED_ONLY):
            offers.append(
                InstallOffer(
                    component=component,
                    delivery=InstallDelivery.INTO_S32DS,
                    notes=(
                        f"Delivered by the {self.DISPLAY_NAME} installer. Selecting this "
                        "installs S32 Design Studio as well."
                    ),
                    rank=50,
                    **shared,
                )
            )
        return tuple(offers)
