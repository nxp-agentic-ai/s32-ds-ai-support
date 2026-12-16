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
from nxp.mcp.s32trace.handlers.action_handlers import capture_start


CAPTURE_START_ACTION = ActionExecutable(
    contract=ActionContract(
        name="capture.start",
        description=(
            "Arm and start a trace capture on the live target using the native "
            "tc2.config tool (equivalent to the S32Trace GUI's 'Start Trace' button). "
            "Configures the trace generators, funnels, and sinks described in an "
            "existing config XML (produced by configurator.create_from_template plus "
            "configurator.configure_* edits) over the Target Access block's GTA/CCS "
            "connection, and begins collection for any core with "
            "'Start Trace On Launch' enabled. Run your program (e.g. via mcp_s32debugger) "
            "after this call, then use capture.probe to read the buffer and "
            "capture.stop to disable the generators."
        ),
        params=(
            ActionParameter(
                name="config_path",
                required=True,
                schema={
                    "type": "string",
                    "description": "Absolute path to the S32Trace config XML to apply.",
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
            "A target must be connected and reachable via the Target Access "
            "block's GTA/CCS endpoint configured in config_path.",
        ),
        workflow_hints=(
            "Typical flow: configurator.create_from_template -> configure_* edits "
            "-> capture.start -> run program via mcp_s32debugger -> capture.probe "
            "-> capture.stop -> capture.decode -> analysis.load_trace.",
        ),
        related_actions=(
            "capture.stop",
            "capture.probe",
            "capture.decode",
            "capture.status",
            "configurator.create_from_template",
        ),
    ),
    handler=capture_start,
)
