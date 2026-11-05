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

from nxp.mcp.shared import ActionContract
from nxp.mcp.shared import ActionExecutable
from nxp.mcp.s32debugger.handlers.action_handlers import control_ccs_transcript


CONTROL_CCS_TRANSCRIPT_ACTION = ActionExecutable(
    contract=ActionContract(
        name='control.ccs_transcript',
        description='Retrieve the accumulated command/output transcript from the running resident CCS session JSON-RPC bridge.',
        params=(),
        preconditions=(
            'An effective installation path must be configured.',
            'A resident CCS session must be running (control.start_ccs).',
        ),
        related_actions=(
            'control.ccs_command',
            'control.start_ccs',
        ),
        category='control',
    ),
    handler=control_ccs_transcript,
)
