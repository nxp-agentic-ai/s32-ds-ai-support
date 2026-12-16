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

"""Installing an Eclipse update site into an existing S32 Design Studio.

One provider covers every product, because nothing in the operation is
product-specific. The command is fully determined by three inputs:

* the S32 Design Studio path, which yields ``s32dsc.exe``
* the update site - a zip, a folder, or a URL
* the installable units, which are discovered from the site itself

So there is no need for a class per product, and having one would be harmful: it
would require guessing the product from the artifact's filename, and refuse any
site whose name we failed to anticipate.

S32 Design Studio is the only product that can host a p2 install, which is why
this lives in ``mcp_s32ds`` regardless of what is being installed.
"""

from __future__ import annotations

from nxp.mcp.shared.install import (
    InstallDelivery,
    InstallMethod,
    InstallOffer,
    P2UpdateSiteProvider,
)

# The component name used when the caller has not named one. The units actually
# installed are reported in the result, taken from the site's own metadata.
UPDATE_SITE_COMPONENT = "s32ds_update_site"

# Tools that also ship as standalone installers but are installed into S32DS
# through their update site by default.
P2_DEFAULT_COMPONENTS = ("s32debugger", "s32flashtool")


class S32dsP2Provider(P2UpdateSiteProvider):
    """Install any Eclipse update site into an existing S32 Design Studio."""

    PROVIDER = "s32ds_p2"
    DISPLAY_NAME = "S32 Design Studio update site"
    NOTES = (
        "Installs an Eclipse update site (RTD, add-ons, SDKs) into an existing "
        "S32 Design Studio using the p2 director. Accepts a zip, an unpacked "
        "site, or a URL. The installable units are read from the site, so no "
        "product-specific configuration is needed."
    )
    # Deliberately empty: any update site is accepted. Artifact routing uses the
    # shape of the artifact - only a p2 site can be installed this way - rather
    # than trying to infer a product from the filename.
    ARTIFACT_PATTERNS = ()

    @classmethod
    def recognises(cls, filename: str) -> bool:
        return True

    def offers(self) -> tuple[InstallOffer, ...]:
        return tuple(
            InstallOffer(
                component=component,
                provider=self.PROVIDER,
                method=InstallMethod.P2_UPDATE_SITE,
                delivery=InstallDelivery.INTO_S32DS,
                display_name=self.DISPLAY_NAME,
                requires_existing_s32ds=True,
                notes=self.NOTES,
                # The generic site offer wins when an artifact is routed by shape.
                rank=10 if component == UPDATE_SITE_COMPONENT else 11,
            )
            for component in (UPDATE_SITE_COMPONENT, *P2_DEFAULT_COMPONENTS)
        )
