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
from nxp.mcp.s32debugger.handlers.action_handlers import control_start_ccs


CONTROL_START_CCS_ACTION = ActionExecutable(
    contract=ActionContract(
        name='control.start_ccs',
        description='Start a persistent, interactive CCS session by launching the CCS executable once with the resident JSON-RPC bridge (ccs_bridge.tcl) via the sanctioned "ccs -script" invocation, kept alive in the background. After it is ready, drive it with control.ccs_command (one JSON-RPC round-trip per command) exactly like the GDB bridge. Readiness is detected by connecting to the TCP port (ccs.exe is a GUI-subsystem binary whose stdout is swallowed).',
        params=(
            ActionParameter(
                name='port',
                required=False,
                schema={'description': 'TCP port for the CCS JSON-RPC bridge (loopback only). Defaults to 8768.',
                         'minimum': 1024,
                         'maximum': 65535,
                         'type': 'integer'},
            ),
        ),
        preconditions=(
            'An effective installation path must be configured.',
        ),
        workflow_hints=(
            'Typical flow: control.start_ccs -> control.ccs_command -> control.stop_ccs.',
        ),
        related_actions=(
            'control.ccs_command',
            'control.stop_ccs',
            'control.run_ccs_tcl',
        ),
        category='control',
    ),
    handler=control_start_ccs,
)
