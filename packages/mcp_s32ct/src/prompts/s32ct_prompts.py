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

"""Reusable MCP prompts for the S32 Configuration Tools server.

These prompts exist to cut token cost and raise answer quality on the S32CT
surface. The action catalog is large (the headless-CLI actions alone carry a
~50-parameter generic dispatcher, and a live instance adds ~45 JSON-RPC
methods), so an agent that explores it by dumping schemas burns context fast
and still picks the wrong execution mode.

Each prompt encodes one decision that would otherwise be rediscovered by
trial and error on every session:

* ``orchestration_policy``  - the standing search/execute discipline: narrow
  queries, small limits, JSON-RPC preferred over CLI.
* ``pick_execution_mode``   - live session vs headless CLI for one task.
* ``plan_change``           - plan a configuration change as a minimal,
  verifiable call sequence before executing anything.
* ``diagnose_failure``      - triage a failed action and decide whether
  falling back to the other execution mode is the right move.

Names are intentionally unprefixed: the gateway already namespaces every
prompt with the mount name, so these surface as ``nxp_s32ct_<name>`` without
stuttering, matching how this component's tools are named.


The prompts deliberately describe *policy*, not per-action schemas: schemas
already travel with each action from ``search_actions``, so repeating them here
would duplicate the very tokens these prompts are meant to save.
"""

import logging

from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME

_logger = logging.getLogger(MCP_SERVER_NAME)

__all__ = ["register_s32ct_prompts"]


# Shared vocabulary reused by several prompts. Kept in one place so the two
# execution-mode names never drift between prompts.
_MODES = (
    "Execution modes (every action reports one in its 'execution_mode' field, "
    "and repeats it as a '[LIVE JSON-RPC ...]' / '[HEADLESS CLI ...]' "
    "description prefix):\n"
    "- jsonrpc_live: forwarded to a RUNNING S32CT instance over JSON-RPC. "
    "Acts on the currently open configuration. Fast, no process spawn, but "
    "requires a reachable instance. PREFERRED when available.\n"
    "- cli_headless: served by the MCP server, which spawns the S32CT headless "
    "launcher or parses files on disk. Works with no running instance, but a "
    "launcher run can take minutes. FALLBACK.\n"
)


def register_s32ct_prompts(server, config=None) -> None:
    """Register the S32CT orchestration prompts on *server*."""

    @server.prompt(
        name="orchestration_policy",
        description=(
            "Standing policy for driving the S32CT MCP efficiently: how to "
            "search the action catalog without wasting context, and when to "
            "prefer live JSON-RPC actions over the headless-CLI fallback. Load "
            "this once before the first S32CT call in a session."
        ),
    )
    def orchestration_policy():
        _logger.debug("s32ct_orchestration_policy prompt requested")
        return (
            "You are about to drive NXP S32 Configuration Tools (S32CT) through "
            "two MCP tools: search_actions (discover) and execute_action (run). "
            "Follow this policy.\n\n"
            f"{_MODES}\n"
            "Discovery discipline - this is where context is won or lost:\n"
            "1. Call search_actions ONCE with a narrow, task-specific query and "
            "a small limit (3-5). Do not enumerate the catalog; it is large and "
            "each entry carries a full JSON schema.\n"
            "2. If you already know the action name, pass that exact name as the "
            "query with limit=1 - an exact-name query short-circuits to a single "
            "result instead of ranked alternatives.\n"
            "3. Use strategy='regex' with an anchored pattern (for example "
            "'^clocks\\.' or '^s32ct\\.inspect_') to list one family; use the "
            "default strategy='bm25' for natural-language intent.\n"
            "4. Do not re-search for an action you have already retrieved. Reuse "
            "the schema you were given.\n\n"
            "Execution discipline:\n"
            "5. Read the 'jsonrpc_available' flag on the search response. If it "
            "is true, prefer the jsonrpc_live action whenever one covers the "
            "task; only fall back to the s32ct.* CLI action when no live method "
            "does, or when the task is genuinely offline (inspecting a .mex on "
            "disk, probing the installation, enumerating MCU data).\n"
            "6. If jsonrpc_available is false, no instance answered. Use the "
            "cli_headless actions, and mention to the user that opening an S32CT "
            "instance would enable the faster live path.\n"
            "7. Send only parameters present in the action's input_schema - it "
            "sets additionalProperties=false, so a typo is rejected before "
            "anything runs. Never invent parameter names.\n"
            "8. Prefer read-only discovery actions (list*/get*/inspect_*/"
            "lookup_*) over guessing a value, but batch your reasoning: one "
            "targeted read beats three speculative ones.\n\n"
            "Quality discipline:\n"
            "9. A headless launcher run exits 0 even when the Problems View "
            "contains errors. After any CLI configure/generate step, verify with "
            "s32ct.validate; in a live session use the matching *.listProblems "
            "method instead (ffc.validate for the FFC tool).\n"
            "10. State which execution mode you used when reporting results, so "
            "the user knows whether their open session was modified or a "
            "headless run produced files on disk."
        )

    @server.prompt(
        name="pick_execution_mode",
        description=(
            "Decide whether one S32CT task should run as a live JSON-RPC action "
            "against a running instance, or as a headless-CLI fallback action, "
            "and name the concrete action to call."
        ),
    )
    def pick_execution_mode(task: str) -> str:
        _logger.debug("s32ct_pick_execution_mode prompt requested")
        return (
            "Decide how the S32CT task below should be executed, then "
            "name the single action to call.\n\n"
            f"{_MODES}\n"
            "Decision rules:\n"
            "- Task mutates or reads the configuration the user has OPEN "
            "right now (route a pin, change a clock setting, add a "
            "peripheral instance, create an FFC cohort or allocate "
            "resources to it, read a live value, export from the "
            "open project) -> jsonrpc_live.\n"
            "- Task operates on a .mex FILE on disk without needing a "
            "session (structural inspection, cross-reference repair, "
            "batch/CI-style generation, validation gate) -> cli_headless.\n"
            "- Task asks about the environment itself (which install, "
            "which version, which MCUs or SDKs are available) -> "
            "cli_headless (the s32ct.env_* / s32ct.lookup_* actions).\n"
            "- Task needs a configuration that does not exist yet: "
            "create it live with framework.createConfiguration if an "
            "instance is up, otherwise bootstrap it headlessly with an "
            "empty-config CLI action.\n"
            "- If both modes could do it and an instance is reachable, "
            "choose jsonrpc_live.\n\n"
            "Before answering, confirm availability: run search_actions "
            "with a narrow query for this task and read 'jsonrpc_available' "
            "plus the 'execution_mode' of the candidates. Do not assume an "
            "instance is running.\n\n"
            "Return, briefly:\n"
            "- chosen execution mode\n"
            "- exact action name to call\n"
            "- the parameters you will pass, and where each value came "
            "from (user input, a prior discovery call, or a documented "
            "default)\n"
            "- any missing value that blocks the call\n"
            "- the fallback action to use if the chosen mode fails\n\n"
            f"Task:\n{task}"
        )


    @server.prompt(
        name="plan_change",
        description=(
            "Turn a requested S32CT configuration change into a minimal, "
            "verifiable sequence of action calls before executing any of them. "
            "Use for multi-step pin / clock / peripheral work."
        ),
    )
    def plan_change(request: str) -> str:
        _logger.debug("s32ct_plan_change prompt requested")
        return (
            "Plan the S32CT configuration change below as an ordered list of "
            "action calls. Plan first, execute after - do not call anything "
            "while drafting the plan.\n\n"
            f"{_MODES}\n"
            "Optimize the plan for the fewest calls that still prove the "
            "change is correct:\n"
            "- Resolve unknown identifiers with ONE targeted discovery call "
            "each (list*/lookup_*/inspect_*), not by trial and error against "
            "the write action.\n"
            "- Group edits that the same action can express in one call "
            "instead of issuing one call per field.\n"
            "- Keep the whole plan in a single execution mode where possible; "
            "mixing a live session with headless launcher runs on the same "
            "project can produce conflicting state, because the launcher "
            "writes files the open session does not know about.\n"
            "- Place exactly one verification step at the end (a "
            "*.listProblems method - or ffc.validate for FFC - for live "
            "work, s32ct.validate for headless "
            "work). Do not re-validate after every edit unless an edit is "
            "expected to be risky.\n\n"
            "Call out explicitly:\n"
            "- any step that overwrites files (exports overwrite the output "
            "directory) or mutates the user's open configuration, so it can "
            "be confirmed first\n"
            "- any step that needs a value you do not yet have\n\n"
            "Return:\n"
            "- the ordered steps, each as action name + purpose\n"
            "- the execution mode for the plan and why\n"
            "- the verification step and the signal that means success\n"
            "- what you will do if verification reports problems\n\n"
            f"Requested change:\n{request}"
        )


    @server.prompt(
        name="diagnose_failure",
        description=(
            "Triage a failed or empty S32CT action result and decide the next "
            "move, including whether switching execution mode is the correct "
            "fallback."
        ),
    )
    def diagnose_failure(action_name: str, error_or_output: str) -> str:
        _logger.debug("s32ct_diagnose_failure prompt requested")
        return (
            "Diagnose the failed S32CT call below and decide the single best "
            "next step. Do not retry blindly.\n\n"
            f"{_MODES}\n"
            "Map the failure to its cause before acting:\n"
            "- Unreachable / retryable dependency error on a jsonrpc_live "
            "action -> the instance is not running or is on a different port. "
            "Either retry with the correct 'port', or switch to the equivalent "
            "s32ct.* cli_headless action. Do not keep retrying the same port.\n"
            "- Invalid-params error -> your parameters did not match the "
            "input_schema (unknown key, wrong type, value outside an enum). "
            "Re-read the schema you already have; fetch legal values with a "
            "lookup_*/list* action rather than guessing again.\n"
            "- Precondition failure on a CLI action -> no S32CT install was "
            "resolved. Run s32ct.env_status and report what is missing; "
            "switching mode will not help.\n"
            "- Unknown-action error -> the name is wrong or that action is not "
            "in the current catalog (a live method disappears when the "
            "instance closes). Re-search with the exact name.\n"
            "- Launcher exited 0 but the outcome looks wrong -> this is "
            "expected: the launcher does not report Problems-View errors "
            "through its exit code. Run the validation step before concluding "
            "anything.\n"
            "- Empty result from a read-only query -> usually a valid answer "
            "('nothing configured'), not an error. Confirm the scope was right "
            "before treating it as a failure.\n\n"
            "Return:\n"
            "- most likely cause, in one sentence\n"
            "- the single next call to make (action + parameters), or a "
            "specific question for the user if you are blocked\n"
            "- whether switching execution mode is justified, and why\n"
            "- what you will NOT do (the tempting but wrong retry)\n\n"
            f"Failed action:\n{action_name}\n\n"
            f"Error or unexpected output:\n{error_or_output}"
        )


