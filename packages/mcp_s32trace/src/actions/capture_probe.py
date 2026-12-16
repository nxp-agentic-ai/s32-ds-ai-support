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
from nxp.mcp.s32trace.handlers.action_handlers import capture_probe


CAPTURE_PROBE_ACTION = ActionExecutable(
    contract=ActionContract(
        name="capture.probe",
        description=(
            "Read the raw trace buffer off the target using the native "
            "tmc.probe.armv8 tool. Call this after capture.start and after the "
            "program under test has run to completion or hit a breakpoint "
            "(via mcp_s32debugger), and before capture.stop. Writes the raw "
            "(undecoded) capture to output_file -- pass this path as input_file "
            "to capture.decode next."
        ),
        params=(
            ActionParameter(
                name="config_path",
                required=True,
                schema={
                    "type": "string",
                    "description": "Absolute path to the same S32Trace config XML used for capture.start.",
                },
            ),
            ActionParameter(
                name="output_file",
                required=True,
                schema={
                    "type": "string",
                    "description": "Absolute path to write the raw captured trace buffer to.",
                },
            ),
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
        preconditions=(
            "capture.start must have been called first with the same config_path.",
        ),
        related_actions=(
            "capture.start",
            "capture.stop",
            "capture.decode",
        ),
    ),
    handler=capture_probe,
)
