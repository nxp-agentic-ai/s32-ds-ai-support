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
from nxp.mcp.s32debugger.handlers.action_handlers import inspect_diagnose_error
from nxp.mcp.s32debugger.server.error_taxonomy import (
    MAX_ALTERNATIVES_LIMIT,
    PREFIX_BY_CATEGORY,
)

# Upper bound for pasted transcripts; the taxonomy itself only matches the
# trailing 64 KiB, this limit just keeps a single request bounded.
_MAX_ERROR_TEXT_CHARS = 1024 * 1024


INSPECT_DIAGNOSE_ERROR_ACTION = ActionExecutable(
    contract=ActionContract(
        name='inspect.diagnose_error',
        description=(
            'Diagnose a failed S32Debugger action or error message and suggest recovery. '
            'Classifies the error text, error label and failing action against the packaged '
            'S32Debugger error taxonomy (NET / INIT / ORD / ENV / SES) and returns the matched '
            'entry with its root cause, recovery feasibility (AUTO / GUARDED / DIAGNOSE / NONE), '
            'read-only checks, ordered next actions, success criteria and escalation path. '
            'Use it to troubleshoot any failure, timeout or connection error. Read-only and '
            'advisory: it never starts, stops or resets anything and works without an '
            'installation path.'
        ),
        params=(
            ActionParameter(
                name='error_id',
                required=False,
                schema={
                    'description': (
                        'Taxonomy entry ID (for example NET-07) or entry name to look up directly. '
                        'Takes precedence over error_text / error_label / action_name.'
                    ),
                    'minLength': 1,
                    'type': 'string',
                },
            ),
            ActionParameter(
                name='error_text',
                required=False,
                schema={
                    'description': (
                        'Error message, error.details.message or transcript excerpt of the failure. '
                        'Only the last 64 KiB are matched.'
                    ),
                    'maxLength': _MAX_ERROR_TEXT_CHARS,
                    'type': 'string',
                },
            ),
            ActionParameter(
                name='error_label',
                required=False,
                schema={
                    'description': (
                        'error.message label of the failed action, for example ACTION_FAILED, '
                        'BRIDGE_REQUEST_FAILED, GDB_BUSY or PRECONDITION_FAILED.'
                    ),
                    'type': 'string',
                },
            ),
            ActionParameter(
                name='action_name',
                required=False,
                schema={
                    'description': 'Name of the action that failed, for example control.start_gdb.',
                    'type': 'string',
                },
            ),
            ActionParameter(
                name='gdb_client_id',
                required=False,
                schema={
                    'description': (
                        'GDB client the failure belongs to; used to fill the suggested steps. '
                        'Defaults to the active GDB client when one exists.'
                    ),
                    'minLength': 1,
                    'type': 'string',
                },
            ),
            ActionParameter(
                name='port',
                required=False,
                schema={
                    'description': 'Bridge port involved in the failure; used to fill the suggested steps.',
                    'maximum': 65535,
                    'minimum': 1024,
                    'type': 'integer',
                },
            ),
            ActionParameter(
                name='category',
                required=False,
                schema={
                    'description': (
                        'Restrict matching to one category. Without error data it lists the '
                        'entries of that category.'
                    ),
                    'enum': sorted(PREFIX_BY_CATEGORY),
                    'type': 'string',
                },
            ),
            ActionParameter(
                name='max_alternatives',
                required=False,
                schema={
                    'description': 'Maximum number of alternative candidate entries to return (default 2).',
                    'maximum': MAX_ALTERNATIVES_LIMIT,
                    'minimum': 0,
                    'type': 'integer',
                },
            ),
            ActionParameter(
                name='attempt',
                required=False,
                schema={
                    'description': (
                        'Diagnosis round for the same failure (1 = first diagnosis). After the '
                        'limit the response sets stop_recovery and returns an escalation instead '
                        'of next actions.'
                    ),
                    'minimum': 1,
                    'type': 'integer',
                },
            ),
        ),
        example={
            'params': {
                'error_text': "JSON-RPC bridge request failed: [WinError 10061] No connection could be made",
                'error_label': 'BRIDGE_REQUEST_FAILED',
                'action_name': 'control.command',
                'gdb_client_id': 'm7_0',
            },
        },
        workflow_hints=(
            'Call it after any failed action: pass error.details.message as error_text, '
            'error.message as error_label and the failed action as action_name. When the error '
            'carries error.details.taxonomy_hint, pass its id as error_id.',
            'Run the returned checks first, then the next_actions in order. Steps with '
            'ask_user_first=true, or whose confirm_when condition holds, need user confirmation.',
            'Re-diagnose with attempt+1 if the error persists; when stop_recovery is true, stop '
            'and report to the user.',
            'Call it without parameters for a taxonomy overview, or with only category to list '
            'the entries of one category.',
        ),
        related_actions=(
            'inspect.gdb_client_status',
            'inspect.debug_processes',
            'inspect.gdb_server',
            'inspect.ccs_bridge',
        ),
        category='inspect',
    ),
    handler=inspect_diagnose_error,
)
