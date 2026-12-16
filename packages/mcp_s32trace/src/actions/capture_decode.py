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
from nxp.mcp.s32trace.handlers.action_handlers import capture_decode


CAPTURE_DECODE_ACTION = ActionExecutable(
    contract=ActionContract(
        name="capture.decode",
        description=(
            "Decode a raw trace capture into the Trace-view CSV using the native "
            "tc2.decoder tool. input_file is the raw capture produced by "
            "capture.probe; tc2_xml is the same platform configuration XML used "
            "for capture.start. Place output_file at "
            "'<Results Output Folder>/<name>/<name>.csv' so the result lines up "
            "with the layout analysis.load_trace expects, then call "
            "analysis.load_trace with this csv_path and the matching ELF."
        ),
        params=(
            ActionParameter(
                name="input_file",
                required=True,
                schema={
                    "type": "string",
                    "description": "Absolute path to the raw capture produced by capture.probe.",
                },
            ),
            ActionParameter(
                name="output_file",
                required=True,
                schema={
                    "type": "string",
                    "description": "Absolute path to write the decoded Trace-view CSV to.",
                },
            ),
            ActionParameter(
                name="tc2_xml",
                required=True,
                schema={
                    "type": "string",
                    "description": (
                        "Absolute path to the TC2 platform configuration XML "
                        "(the same config used for capture.start / capture.probe)."
                    ),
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
            "capture.probe must have produced input_file first.",
        ),
        workflow_hints=(
            "After this call succeeds, use analysis.load_trace (or performance.load / "
            "timeline.load, depending on the scenario) with the produced CSV and "
            "the matching ELF to start querying the trace.",
        ),
        related_actions=(
            "capture.probe",
            "analysis.load_trace",
        ),
    ),
    handler=capture_decode,
)
