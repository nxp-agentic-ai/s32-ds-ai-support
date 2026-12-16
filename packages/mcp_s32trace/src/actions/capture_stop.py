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

from nxp.mcp.shared import ActionContract, ActionExecutable, ActionParameter
from nxp.mcp.s32trace.handlers.action_handlers import capture_stop


CAPTURE_STOP_ACTION = ActionExecutable(
    contract=ActionContract(
        name="capture.stop",
        description=(
            "Disable all trace generators on the live target using the native "
            "tc2.config tool (equivalent to the S32Trace GUI's 'Stop Trace' button). "
            "Idempotent -- safe to call even when no capture is currently active. "
            "Call capture.probe BEFORE this action if you still need to read the "
            "raw trace buffer, since stopping disables the generators."
        ),
        params=(
            ActionParameter(
                name="s32ds_installation_path",
                required=False,
                schema={
                    "type": "string",
                    "description": (
                        "Absolute path to the S32 Design Studio installation root. "
                        "Optional -- when omitted the server uses the path resolved "
                        "at startup from the YAML config or from auto-discovery."
                    ),
                },
            ),
            ActionParameter(
                name="timeout_s",
                required=False,
                schema={
                    "type": "number",
                    "description": "Subprocess timeout in seconds. Defaults to 60.",
                },
            ),
        ),
        category="capture",
        workflow_hints=(
            "Call capture.probe before capture.stop if you still need the raw "
            "buffer -- stopping disables the generators.",
        ),
        related_actions=(
            "capture.start",
            "capture.probe",
            "capture.decode",
            "capture.status",
        ),
    ),
    handler=capture_stop,
)
