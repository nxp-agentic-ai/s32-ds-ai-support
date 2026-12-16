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

from nxp.mcp.shared import ActionContract, ActionExecutable
from nxp.mcp.s32trace.handlers.action_handlers import capture_status


CAPTURE_STATUS_ACTION = ActionExecutable(
    contract=ActionContract(
        name="capture.status",
        description=(
            "Return the current in-memory capture state tracked by this server: "
            "whether a capture is active, the last config_path used, start/stop "
            "timestamps, and the last recorded error (if any). This is a local "
            "state report only -- it does not poll the target -- so it reflects "
            "what this server process has done, not necessarily live target state."
        ),
        params=(),
        category="capture",
        related_actions=(
            "capture.start",
            "capture.stop",
        ),
    ),
    handler=capture_status,
)
