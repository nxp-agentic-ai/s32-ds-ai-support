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

from nxp.mcp.shared import ActionContract, ActionParameter
from nxp.mcp.shared import ActionExecutable
from nxp.mcp.s32debugger.handlers.action_handlers import control_ccs_command


CONTROL_CCS_COMMAND_ACTION = ActionExecutable(
    contract=ActionContract(
        name='control.ccs_command',
        description='Execute a CCS Tcl command on the running resident CCS session through its interactive JSON-RPC bridge and return the response (result plus captured puts/display console output). A command of "exit"/"quit"/"q" stops the resident CCS session instead of being sent over the bridge.',
        params=(
            ActionParameter(
                name='command',
                required=True,
                schema={'description': 'CCS Tcl command to execute through the bridge.',
                        'minLength': 1,
                        'type': 'string'},
            ),
        ),
        preconditions=(
            'An effective installation path must be configured.',
            'A resident CCS session must be running (control.start_ccs).',
        ),
        related_actions=(
            'control.start_ccs',
            'control.ccs_transcript',
            'control.stop_ccs',
        ),
        category='control',
    ),
    handler=control_ccs_command,
)
