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

"""Error taxonomy for the S32Debugger MCP server.

The taxonomy is a packaged YAML resource (resources/error_taxonomy.yaml) and is
the single source of truth for error classification. This module loads and
validates it, classifies error inputs against it, renders the suggested checks
and next actions, and computes stable fingerprints for unknown errors.

Everything here is advisory and side-effect free: nothing touches processes,
probes, targets or files other than reading the packaged YAML resource.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources as importlib_resources
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml

_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TAXONOMY_RESOURCE_PACKAGE = "nxp.mcp.s32debugger.resources"
TAXONOMY_RESOURCE_NAME = "error_taxonomy.yaml"
SUPPORTED_SCHEMA_VERSIONS = frozenset({1})

PREFIX_BY_CATEGORY: dict[str, str] = {
    "networking": "NET",
    "initialization": "INIT",
    "ordering": "ORD",
    "environment": "ENV",
    "session": "SES",
}
CATEGORY_BY_PREFIX: dict[str, str] = {prefix: cat for cat, prefix in PREFIX_BY_CATEGORY.items()}
CATEGORY_TITLES: dict[str, str] = {
    "networking": "Networking / connectivity",
    "initialization": "Target initialization",
    "ordering": "Process start ordering / lifecycle",
    "environment": "Environment / installation / missing files",
    "session": "Live session / bridge interaction",
}

ID_RE = re.compile(r"^(NET|INIT|ORD|ENV|SES)-(\d{2})$")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
LAYER_RE = re.compile(r"^(?:H|L[0-5])(?:\s*[-/]\s*(?:H|L[0-5]))*$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

FEASIBILITY = ("AUTO", "GUARDED", "DIAGNOSE", "NONE")
STEP_KINDS = ("mcp_action", "skill", "user")
# verified    - signal text confirmed in MCP source or in recorded transcripts
# provisional - expected debugger / GTA wording, not yet confirmed
# none        - no textual signal; reachable by error_id, label or action only
PATTERN_STATUS = ("verified", "provisional", "none")
PLACEHOLDERS = ("gdb_client_id", "port", "action_name")

# Checks must be read-only: inspect.* plus the two transcript readers.
READ_ONLY_CONTROL_ACTIONS = frozenset({"control.transcript", "control.ccs_transcript"})
# Actions that work without a configured installation path. Entries with
# assumes_installation_path=false may only suggest these.
PATH_FREE_ACTIONS = frozenset(
    {
        "inspect.installation_path",
        "inspect.compatible_version",
        "inspect.diagnose_error",
        "control.set_installation_path",
        "tool.install_offers",
        "tool.install_status",
    }
)
# Steps using these actions must carry ask_user_first or confirm_when, because
# stopping the last GDB client also stops a possibly shared GTA (ORD-10).
CONFIRM_REQUIRED_ACTIONS = frozenset({"control.stop_gdb"})

# Matching weights and thresholds (tunable).
W_ERROR_ID = 1.0
W_PATTERN = 0.6
W_LABEL = 0.25
W_ACTION = 0.15
MATCH_THRESHOLD = 0.4
MIN_LEAD = 0.1

# One initial diagnosis plus two re-diagnose rounds.
MAX_ATTEMPTS = 3
DEFAULT_MAX_ALTERNATIVES = 2
MAX_ALTERNATIVES_LIMIT = 5
# Only the tail of very long transcripts is matched (errors are usually last).
MAX_TEXT_CHARS = 65536
QUERY_TEXT_PREVIEW_CHARS = 300

FEASIBILITY_POLICY: dict[str, dict[str, str]] = {
    "AUTO": {
        "meaning": "Recovery is safe, non-destructive and retry-safe.",
        "agent_may": (
            "Run the checks, then the next_actions in order. They act only on GDB "
            "clients, the CCS bridge and configuration owned by this MCP session. "
            "Ask the user first when a step's confirm_when condition holds or a "
            "missing_params value is not known."
        ),
        "agent_must_not": (
            "Exceed the attempt limit (max_attempts), or act on processes or "
            "sessions this MCP session did not start."
        ),
    },
    "GUARDED": {
        "meaning": "Recovery is possible but has side effects (stop processes, reset target).",
        "agent_may": (
            "Run the checks. Run next_actions; steps with ask_user_first=true only "
            "after explicit user confirmation."
        ),
        "agent_must_not": "Stop external processes or reset the target silently.",
    },
    "DIAGNOSE": {
        "meaning": "The cause can be identified, but the fix needs a person.",
        "agent_may": "Run the checks, report the findings and the recommended user action.",
        "agent_must_not": "Retry the failing action blindly.",
    },
    "NONE": {
        "meaning": "Not recoverable, or informational only.",
        "agent_may": "Report it; continue the workflow when blocking=false.",
        "agent_must_not": "Attempt any recovery.",
    },
}

ESCALATION_INSTRUCTION = (
    "Stop automatic recovery and report to the user: the entry ID (if any), the "
    "evidence, the checks already run with their results, and the fingerprint."
)
REPORT_HINT = "Include the fingerprint when reporting this error so a taxonomy entry can be added."
AMBIGUITY_HINT = (
    "Several entries match equally well. Look up the top alternatives with error_id, "
    "or call again with error_label, action_name or more error text."
)

_PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)\}")
_UNRESOLVED_RE = re.compile(r"<[^<>]+>")
_STEP_TEXT_KEYS = ("description", "purpose", "look_for", "if_true", "if_false", "confirm_when")
_REQUIRED_ENTRY_KEYS = (
    "id",
    "name",
    "category",
    "title",
    "layer",
    "feasibility",
    "since",
    "detection_signal",
    "root_causes",
    "checks",
    "next_actions",
    "success_criteria",
)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class TaxonomyError(ValueError):
    """The taxonomy document violates the schema or the stability rules."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = list(problems)
        super().__init__("Invalid error taxonomy:\n- " + "\n- ".join(self.problems))


class TaxonomyQueryError(ValueError):
    """A diagnose query carries an invalid parameter value."""


class UnknownTaxonomyKeyError(LookupError):
    """An error_id lookup did not resolve to any entry."""

    def __init__(self, key: str, close_matches: Iterable[str] = ()) -> None:
        self.key = key
        self.close_matches = list(close_matches)
        super().__init__(f"Unknown taxonomy ID or name '{key}'")


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True, eq=False)
class Entry:
    id: str
    name: str
    category: str
    title: str
    layer: str
    feasibility: str
    retry_safe: bool
    destructive: bool
    blocking: bool
    since: str
    labels: tuple[str, ...]
    actions: tuple[str, ...]
    patterns: tuple[re.Pattern[str], ...]
    pattern_status: str
    detection_signal: tuple[str, ...]
    root_causes: tuple[str, ...]
    checks: tuple[dict[str, Any], ...]
    next_actions: tuple[dict[str, Any], ...]
    success_criteria: str
    if_still_failing: dict[str, Any]
    assumes_installation_path: bool = True
    notes: str = ""
    deprecated: bool = False
    replaced_by: tuple[str, ...] = ()

    @property
    def prefix(self) -> str:
        return self.id.split("-", 1)[0]

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "title": self.title,
            "layer": self.layer,
            "feasibility": self.feasibility,
        }

    def to_public_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "title": self.title,
            "layer": self.layer,
            "feasibility": self.feasibility,
            "retry_safe": self.retry_safe,
            "destructive": self.destructive,
            "blocking": self.blocking,
            "since": self.since,
            "pattern_status": self.pattern_status,
            "detection_signal": list(self.detection_signal),
            "root_causes": list(self.root_causes),
        }
        if self.notes:
            data["notes"] = self.notes
        if self.deprecated:
            data["deprecated"] = True
            data["replaced_by"] = list(self.replaced_by)
        return data


@dataclass
class Match:
    entry: Entry
    score: float
    evidence: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parsing and validation
# ---------------------------------------------------------------------------


def _as_str_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, Iterable):
        return tuple(str(item) for item in value)
    return (str(value),)


def _parse_steps(ref: str, key: str, value: Any, problems: list[str]) -> tuple[dict[str, Any], ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        problems.append(f"{ref}: '{key}' must be a list")
        return ()
    steps: list[dict[str, Any]] = []
    for index, step in enumerate(value):
        if not isinstance(step, Mapping):
            problems.append(f"{ref}: {key}[{index}] is not a mapping")
            continue
        steps.append(copy.deepcopy(dict(step)))
    return tuple(steps)


def _parse_entry(item: Any, index: int, problems: list[str]) -> Entry | None:
    if not isinstance(item, Mapping):
        problems.append(f"entries[{index}]: entry is not a mapping")
        return None
    ref = str(item.get("id") or f"entries[{index}]")
    missing = [key for key in _REQUIRED_ENTRY_KEYS if key not in item]
    if missing:
        problems.append(f"{ref}: missing required keys {missing}")
        return None

    match = item.get("match") or {}
    if not isinstance(match, Mapping):
        problems.append(f"{ref}: 'match' must be a mapping")
        match = {}

    patterns: list[re.Pattern[str]] = []
    for raw_pattern in _as_str_tuple(match.get("patterns")):
        try:
            patterns.append(re.compile(raw_pattern, re.IGNORECASE))
        except re.error as exc:
            problems.append(f"{ref}: invalid pattern {raw_pattern!r}: {exc}")

    if_still_failing = item.get("if_still_failing") or {}
    if not isinstance(if_still_failing, Mapping):
        problems.append(f"{ref}: 'if_still_failing' must be a mapping")
        if_still_failing = {}

    return Entry(
        id=str(item["id"]),
        name=str(item["name"]),
        category=str(item["category"]),
        title=str(item["title"]),
        layer=str(item["layer"]),
        feasibility=str(item["feasibility"]),
        retry_safe=bool(item.get("retry_safe", False)),
        destructive=bool(item.get("destructive", False)),
        blocking=bool(item.get("blocking", True)),
        since=str(item.get("since", "")),
        labels=tuple(label.upper() for label in _as_str_tuple(match.get("labels"))),
        actions=_as_str_tuple(match.get("actions")),
        patterns=tuple(patterns),
        pattern_status=str(item.get("pattern_status", "verified" if patterns else "none")),
        detection_signal=_as_str_tuple(item.get("detection_signal")),
        root_causes=_as_str_tuple(item.get("root_causes")),
        checks=_parse_steps(ref, "checks", item.get("checks"), problems),
        next_actions=_parse_steps(ref, "next_actions", item.get("next_actions"), problems),
        success_criteria=str(item.get("success_criteria") or ""),
        if_still_failing=copy.deepcopy(dict(if_still_failing)),
        assumes_installation_path=bool(item.get("assumes_installation_path", True)),
        notes=str(item.get("notes") or ""),
        deprecated=bool(item.get("deprecated", False)),
        replaced_by=_as_str_tuple(item.get("replaced_by")),
    )


def _iter_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item)


def _validate_step(
    ref: str,
    where: str,
    step: Mapping[str, Any],
    *,
    is_check: bool,
    problems: list[str],
    known_actions: frozenset[str] | None,
    known_skills: frozenset[str] | None,
) -> None:
    kind = step.get("kind")
    if kind not in STEP_KINDS:
        problems.append(f"{ref}: {where} has unknown step kind '{kind}'")
        return
    if kind == "mcp_action":
        action = step.get("action")
        if not isinstance(action, str) or not action:
            problems.append(f"{ref}: {where} (mcp_action) needs an 'action'")
        else:
            if is_check and not (action.startswith("inspect.") or action in READ_ONLY_CONTROL_ACTIONS):
                problems.append(f"{ref}: {where} check action '{action}' is not read-only")
            if known_actions is not None and action not in known_actions:
                problems.append(f"{ref}: {where} references unknown action '{action}'")
        params = step.get("params", {})
        if params is not None and not isinstance(params, Mapping):
            problems.append(f"{ref}: {where} 'params' must be a mapping")
    elif kind == "skill":
        skill = step.get("skill")
        if not isinstance(skill, str) or not skill:
            problems.append(f"{ref}: {where} (skill) needs a 'skill'")
        elif known_skills is not None and skill not in known_skills:
            problems.append(f"{ref}: {where} references unknown skill '{skill}'")
    elif kind == "user":
        if not (step.get("description") or step.get("purpose")):
            problems.append(f"{ref}: {where} (user) needs a 'description' or 'purpose'")

    for text in _iter_strings(step):
        for name in _PLACEHOLDER_RE.findall(text):
            if name not in PLACEHOLDERS:
                problems.append(f"{ref}: {where} uses unknown placeholder '{{{name}}}'")


def next_free_id(entries: Iterable[Entry], category: str) -> str:
    """Return the next free ID for a category (gaps are never reused)."""
    prefix = PREFIX_BY_CATEGORY[category]
    used = []
    for entry in entries:
        found = ID_RE.match(entry.id)
        if found and found.group(1) == prefix:
            used.append(int(found.group(2)))
    return f"{prefix}-{max(used, default=0) + 1:02d}"


def validate(
    entries: list[Entry],
    triage: Iterable[Mapping[str, Any]] = (),
    *,
    known_actions: Iterable[str] | None = None,
    known_skills: Iterable[str] | None = None,
) -> list[str]:
    """Return every rule violation (an empty list means the taxonomy is valid)."""
    actions_set = frozenset(known_actions) if known_actions is not None else None
    skills_set = frozenset(known_skills) if known_skills is not None else None
    problems: list[str] = []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()

    for entry in entries:
        ref = entry.id
        found = ID_RE.match(entry.id)
        if not found:
            problems.append(f"{ref}: bad ID format (expected <PREFIX>-<NN>)")
        category_prefix = PREFIX_BY_CATEGORY.get(entry.category)
        if category_prefix is None:
            problems.append(f"{ref}: unknown category '{entry.category}'")
        elif found and found.group(1) != category_prefix:
            problems.append(f"{ref}: prefix does not match category '{entry.category}' (expected {category_prefix})")
        if entry.id in seen_ids:
            hint = next_free_id(entries, entry.category) if category_prefix else "?"
            problems.append(f"{ref}: duplicate ID (next free: {hint})")
        seen_ids.add(entry.id)
        if not NAME_RE.match(entry.name):
            problems.append(f"{ref}: invalid name '{entry.name}' (lowercase snake_case)")
        if entry.name in seen_names:
            problems.append(f"{ref}: duplicate name '{entry.name}'")
        seen_names.add(entry.name)

        if entry.feasibility not in FEASIBILITY:
            problems.append(f"{ref}: unknown feasibility '{entry.feasibility}'")
        if not LAYER_RE.match(entry.layer):
            problems.append(f"{ref}: invalid layer '{entry.layer}'")
        if not VERSION_RE.match(entry.since):
            problems.append(f"{ref}: 'since' must look like X.Y.Z, got '{entry.since}'")
        if entry.pattern_status not in PATTERN_STATUS:
            problems.append(f"{ref}: unknown pattern_status '{entry.pattern_status}'")
        elif entry.pattern_status == "none" and entry.patterns:
            problems.append(f"{ref}: pattern_status 'none' but patterns are defined")
        elif entry.pattern_status != "none" and not entry.patterns and not entry.deprecated:
            problems.append(f"{ref}: pattern_status '{entry.pattern_status}' requires at least one pattern")

        if not entry.deprecated:
            if not entry.root_causes:
                problems.append(f"{ref}: at least one root cause is required")
            if not entry.detection_signal:
                problems.append(f"{ref}: at least one detection signal is required")
            if not entry.checks:
                problems.append(f"{ref}: at least one check is required")
            if not entry.next_actions:
                problems.append(f"{ref}: at least one next action is required")
            if not entry.success_criteria.strip():
                problems.append(f"{ref}: success_criteria must not be empty")

        check_ids: set[str] = set()
        for index, step in enumerate(entry.checks):
            where = f"checks[{index}]"
            step_id = step.get("id")
            if not isinstance(step_id, str) or not step_id:
                problems.append(f"{ref}: {where} needs an 'id'")
            elif step_id in check_ids:
                problems.append(f"{ref}: duplicate check id '{step_id}'")
            else:
                check_ids.add(step_id)
            _validate_step(
                ref, where, step, is_check=True, problems=problems,
                known_actions=actions_set, known_skills=skills_set,
            )

        last_order = 0
        for index, step in enumerate(entry.next_actions):
            where = f"next_actions[{index}]"
            order = step.get("order")
            if not isinstance(order, int) or isinstance(order, bool) or order <= last_order:
                problems.append(f"{ref}: {where} 'order' must be an increasing positive integer")
            else:
                last_order = order
            if not step.get("purpose"):
                problems.append(f"{ref}: {where} needs a 'purpose'")
            if "ask_user_first" in step and not isinstance(step["ask_user_first"], bool):
                problems.append(f"{ref}: {where} 'ask_user_first' must be a boolean")
            _validate_step(
                ref, where, step, is_check=False, problems=problems,
                known_actions=actions_set, known_skills=skills_set,
            )
            if step.get("action") in CONFIRM_REQUIRED_ACTIONS and not (
                step.get("ask_user_first") is True or step.get("confirm_when")
            ):
                problems.append(f"{ref}: {where} '{step.get('action')}' needs ask_user_first or confirm_when")

        # Feasibility policy rules.
        asks_user = any(step.get("ask_user_first") is True for step in entry.next_actions)
        if entry.feasibility == "AUTO":
            if entry.destructive:
                problems.append(f"{ref}: AUTO entries must not be destructive")
            if asks_user:
                problems.append(f"{ref}: AUTO entries must not have ask_user_first steps (use GUARDED)")
        if entry.feasibility == "GUARDED" and not asks_user and not entry.deprecated:
            problems.append(f"{ref}: GUARDED entries need at least one ask_user_first step")
        if entry.feasibility == "DIAGNOSE" and entry.retry_safe:
            problems.append(f"{ref}: DIAGNOSE entries must not be retry_safe")
        if entry.feasibility == "NONE" and any(step.get("kind") == "mcp_action" for step in entry.next_actions):
            problems.append(f"{ref}: NONE entries must not suggest mcp_action recovery steps")
        if not entry.blocking and entry.feasibility != "NONE":
            problems.append(f"{ref}: non-blocking entries must use feasibility NONE")
        if entry.destructive and not asks_user:
            problems.append(f"{ref}: destructive entries need at least one ask_user_first step")
        if not entry.assumes_installation_path:
            for step in (*entry.checks, *entry.next_actions):
                action = step.get("action")
                if step.get("kind") == "mcp_action" and action not in PATH_FREE_ACTIONS:
                    problems.append(
                        f"{ref}: '{action}' requires an installation path but the entry "
                        f"declares assumes_installation_path=false"
                    )

        skill = entry.if_still_failing.get("skill")
        if skill is not None and skills_set is not None and skill not in skills_set:
            problems.append(f"{ref}: if_still_failing references unknown skill '{skill}'")
        if entry.deprecated and not entry.replaced_by:
            problems.append(f"{ref}: deprecated entries need 'replaced_by'")

    by_id = {entry.id: entry for entry in entries}
    for entry in entries:
        diagnose_next = _as_str_tuple(entry.if_still_failing.get("diagnose_next"))
        for target in (*entry.replaced_by, *diagnose_next):
            if target not in by_id:
                problems.append(f"{entry.id}: reference to unknown ID '{target}'")
            elif target == entry.id:
                problems.append(f"{entry.id}: entry references itself")
        for target in entry.replaced_by:
            if target in by_id and by_id[target].deprecated:
                problems.append(f"{entry.id}: replaced_by target '{target}' is itself deprecated")

    for index, step in enumerate(triage):
        if not isinstance(step, Mapping):
            problems.append(f"triage[{index}] is not a mapping")
            continue
        if not step.get("purpose"):
            problems.append(f"triage[{index}] needs a 'purpose'")
        _validate_step(
            "triage", f"triage[{index}]", step, is_check=False, problems=problems,
            known_actions=actions_set, known_skills=skills_set,
        )
    return problems


# ---------------------------------------------------------------------------
# Rendering and fingerprints
# ---------------------------------------------------------------------------


def render_text(value: str, context: Mapping[str, Any]) -> str:
    """Fill {placeholders}; unresolved ones become <name>."""

    def _sub(found: re.Match[str]) -> str:
        name = found.group(1)
        if name not in PLACEHOLDERS:
            return found.group(0)
        resolved = context.get(name)
        return str(resolved) if resolved is not None else f"<{name}>"

    return _PLACEHOLDER_RE.sub(_sub, value)


def render_params(params: Mapping[str, Any] | None, context: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Fill placeholders in params; return (rendered, names still unresolved)."""
    rendered: dict[str, Any] = {}
    missing: list[str] = []
    for key, value in (params or {}).items():
        if isinstance(value, str):
            single = _PLACEHOLDER_RE.fullmatch(value)
            if single and single.group(1) in PLACEHOLDERS and context.get(single.group(1)) is not None:
                # Keep the native type (port stays an integer).
                value = context[single.group(1)]
            else:
                value = render_text(value, context)
                if _UNRESOLVED_RE.search(value):
                    missing.append(key)
        rendered[key] = value
    return rendered, missing


def render_steps(steps: Iterable[Mapping[str, Any]], context: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    rendered_steps: list[dict[str, Any]] = []
    missing: list[str] = []
    for step in steps:
        rendered = copy.deepcopy(dict(step))
        for key in _STEP_TEXT_KEYS:
            if isinstance(rendered.get(key), str):
                rendered[key] = render_text(rendered[key], context)
        if rendered.get("kind") == "mcp_action":
            rendered["params"], step_missing = render_params(rendered.get("params"), context)
            missing.extend(step_missing)
        if "ask_user_first" not in rendered and "order" in rendered:
            rendered["ask_user_first"] = False
        rendered_steps.append(rendered)
    return rendered_steps, missing


def _dedupe(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


_HEX_RE = re.compile(r"0x[0-9a-f]+")
_IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b")
_PATH_RE = re.compile(r"(?:\b[a-z]:[\\/]|(?<![\w.<>/])/)[^\s'\"<>]*")
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?(?:ms|s)?\b")


def normalize_error_text(text: str) -> str:
    """Normalize volatile parts (hex, IPs, paths, numbers, durations) away."""
    norm = " ".join(str(text).lower().split())
    norm = _HEX_RE.sub("<hex>", norm)
    norm = _IP_RE.sub("<ip>", norm)
    norm = _PATH_RE.sub("<path>", norm)
    norm = _NUMBER_RE.sub("<n>", norm)
    return norm


def fingerprint(text: str) -> tuple[str, str]:
    """Return (fingerprint, normalized_text); the fingerprint is 12 hex digits of SHA-1."""
    norm = normalize_error_text(text)
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12], norm


def _clip_text(text: str | None) -> str | None:
    if not text:
        return None
    return text[-MAX_TEXT_CHARS:] if len(text) > MAX_TEXT_CHARS else text


def select(matches: list[Match]) -> tuple[Match | None, bool]:
    """Apply threshold and lead rules. Returns (selected, ambiguous)."""
    if not matches or matches[0].score < MATCH_THRESHOLD:
        return None, False
    if len(matches) > 1 and round(matches[0].score - matches[1].score, 4) < MIN_LEAD:
        return None, True
    return matches[0], False


# ---------------------------------------------------------------------------
# Taxonomy
# ---------------------------------------------------------------------------


class Taxonomy:
    def __init__(
        self,
        entries: Iterable[Entry],
        triage: Iterable[Mapping[str, Any]] = (),
        schema_version: int = 1,
    ) -> None:
        self.entries: tuple[Entry, ...] = tuple(entries)
        self.triage: tuple[dict[str, Any], ...] = tuple(copy.deepcopy(dict(step)) for step in triage)
        self.schema_version = schema_version
        self._order = {entry.id: index for index, entry in enumerate(self.entries)}
        self._by_key: dict[str, Entry] = {}
        self._display: dict[str, str] = {}
        for entry in self.entries:
            for key in (entry.id, entry.name):
                self._by_key[key.lower()] = entry
                self._display[key.lower()] = key

    # -- lookup ------------------------------------------------------------

    @property
    def active_entries(self) -> tuple[Entry, ...]:
        return tuple(entry for entry in self.entries if not entry.deprecated)

    def ids(self) -> list[str]:
        return [entry.id for entry in self.entries]

    def get(self, key: Any) -> Entry | None:
        """Look up an entry by ID or name (case-insensitive)."""
        if not isinstance(key, str):
            return None
        return self._by_key.get(key.strip().lower())

    def resolve(self, key: str) -> tuple[Entry, dict[str, Any] | None]:
        """Resolve an ID or name, following deprecated redirects."""
        entry = self.get(key)
        if entry is None:
            close = difflib.get_close_matches(str(key).strip().lower(), list(self._by_key), n=3, cutoff=0.6)
            raise UnknownTaxonomyKeyError(str(key), [self._display[item] for item in close])
        redirect = None
        if entry.deprecated and entry.replaced_by:
            target = self.get(entry.replaced_by[0])
            if target is not None:
                redirect = {"from": entry.id, "replaced_by": list(entry.replaced_by)}
                entry = target
        return entry, redirect

    def by_category(self, category: str) -> list[Entry]:
        return [entry for entry in self.active_entries if entry.category == category]

    # -- matching ----------------------------------------------------------

    def match(
        self,
        *,
        error_text: str | None = None,
        error_label: str | None = None,
        action_name: str | None = None,
        category: str | None = None,
    ) -> list[Match]:
        """Score every active entry and return candidates sorted by score."""
        text = _clip_text(error_text)
        label = error_label.strip().upper() if isinstance(error_label, str) and error_label.strip() else None
        action = action_name.strip() if isinstance(action_name, str) and action_name.strip() else None
        results: list[Match] = []
        for entry in self.active_entries:
            if category and entry.category != category:
                continue
            score = 0.0
            evidence: list[str] = []
            if text:
                for pattern in entry.patterns:
                    if pattern.search(text):
                        score += W_PATTERN
                        evidence.append(f"pattern: {pattern.pattern}")
                        break
            if label and label in entry.labels:
                score += W_LABEL
                evidence.append(f"label: {label}")
            if action and action in entry.actions:
                score += W_ACTION
                evidence.append(f"action: {action}")
            if score > 0:
                results.append(Match(entry, round(min(score, 1.0), 4), evidence))
        results.sort(key=lambda found: (-found.score, self._order[found.entry.id]))
        return results

    def hint_for(
        self,
        *,
        error_text: str | None = None,
        error_label: str | None = None,
        action_name: str | None = None,
        require_pattern: bool = True,
    ) -> dict[str, Any] | None:
        """Return a compact taxonomy hint for an error, or None when nothing fits.

        By default only candidates backed by an error-text pattern are considered:
        a label plus an action name alone is too weak to attach a hint to an
        existing error response.
        """
        matches = self.match(error_text=error_text, error_label=error_label, action_name=action_name)
        if require_pattern:
            matches = [
                found for found in matches
                if any(item.startswith("pattern:") for item in found.evidence)
            ]
        selected, ambiguous = select(matches)
        if selected is not None:
            return {
                "id": selected.entry.id,
                "name": selected.entry.name,
                "feasibility": selected.entry.feasibility,
                "suggest": "inspect.diagnose_error",
            }
        if ambiguous:
            top = matches[0].score
            candidates = [found.entry.id for found in matches if round(top - found.score, 4) < MIN_LEAD]
            return {
                "ambiguous": True,
                "candidates": candidates[:MAX_ALTERNATIVES_LIMIT],
                "suggest": "inspect.diagnose_error",
            }
        return None

    # -- diagnose ----------------------------------------------------------

    def diagnose(
        self,
        params: Mapping[str, Any] | None,
        *,
        default_gdb_client_id: str | None = None,
    ) -> dict[str, Any]:
        """Build the full inspect.diagnose_error response for a query."""
        query = _normalize_query(params or {})
        context = {
            "gdb_client_id": query.get("gdb_client_id") or default_gdb_client_id,
            "port": query.get("port"),
            "action_name": query.get("action_name"),
        }
        attempt = query.get("attempt", 1)
        max_alternatives = query.get("max_alternatives", DEFAULT_MAX_ALTERNATIVES)
        echo = _query_echo(query)
        text = query.get("error_text")

        if query.get("error_id"):
            entry, redirect = self.resolve(query["error_id"])
            return self._entry_response(
                entry, W_ERROR_ID, [f"error_id: {query['error_id']}"], context, echo, [], redirect, text, attempt,
            )

        has_error_data = any(query.get(key) for key in ("error_text", "error_label", "action_name"))
        if not has_error_data:
            if query.get("category"):
                return self.category_index(query["category"])
            return self.overview()

        matches = self.match(
            error_text=text,
            error_label=query.get("error_label"),
            action_name=query.get("action_name"),
            category=query.get("category"),
        )
        selected, ambiguous = select(matches)
        limit = max_alternatives
        if ambiguous:
            top = matches[0].score
            tied = sum(1 for found in matches if round(top - found.score, 4) < MIN_LEAD)
            limit = min(max(max_alternatives, tied), MAX_ALTERNATIVES_LIMIT)
        alternatives = [
            {"id": found.entry.id, "title": found.entry.title, "score": round(found.score, 2)}
            for found in matches
            if selected is None or found.entry.id != selected.entry.id
        ][:limit]

        if selected is not None:
            return self._entry_response(
                selected.entry, selected.score, selected.evidence, context, echo, alternatives, None, text, attempt,
            )
        return self._unmatched_response(echo, context, alternatives, ambiguous, text, attempt)

    def category_index(self, category: str) -> dict[str, Any]:
        if category not in PREFIX_BY_CATEGORY:
            raise TaxonomyQueryError(
                f"Unknown category '{category}'; expected one of {sorted(PREFIX_BY_CATEGORY)}"
            )
        return {
            "advisory_only": True,
            "category": category,
            "prefix": PREFIX_BY_CATEGORY[category],
            "title": CATEGORY_TITLES[category],
            "entries": [entry.summary() for entry in self.by_category(category)],
        }

    def overview(self) -> dict[str, Any]:
        active = self.active_entries
        return {
            "advisory_only": True,
            "schema_version": self.schema_version,
            "entry_count": len(active),
            "categories": [
                {
                    "category": category,
                    "prefix": prefix,
                    "title": CATEGORY_TITLES[category],
                    "entries": sum(1 for entry in active if entry.category == category),
                }
                for category, prefix in PREFIX_BY_CATEGORY.items()
            ],
            "feasibility": {name: policy["meaning"] for name, policy in FEASIBILITY_POLICY.items()},
            "usage": (
                "Pass error_text, error_label and action_name from a failed action to classify it, "
                "error_id to look up an entry, or category to list the entries of one category."
            ),
        }

    def _entry_response(
        self,
        entry: Entry,
        score: float,
        evidence: list[str],
        context: Mapping[str, Any],
        echo: dict[str, Any],
        alternatives: list[dict[str, Any]],
        redirect: dict[str, Any] | None,
        text: str | None,
        attempt: int,
    ) -> dict[str, Any]:
        checks, missing_checks = render_steps(entry.checks, context)
        next_actions, missing_next = render_steps(entry.next_actions, context)
        response: dict[str, Any] = {
            "advisory_only": True,
            "matched": True,
            "ambiguous": False,
            "query": echo,
            "entry": entry.to_public_dict(),
            "score": round(score, 2),
            "evidence": list(evidence),
            "agent_policy": dict(FEASIBILITY_POLICY[entry.feasibility]),
            "checks": checks,
            "next_actions": next_actions,
            "success_criteria": entry.success_criteria,
            "if_still_failing": copy.deepcopy(entry.if_still_failing),
            "alternatives": list(alternatives),
            "attempt": attempt,
            "max_attempts": MAX_ATTEMPTS,
        }
        if text:
            response["fingerprint"] = fingerprint(text)[0]
        missing = _dedupe([*missing_checks, *missing_next])
        if missing:
            response["missing_params"] = missing
        if redirect:
            response["deprecated_redirect"] = redirect
        if attempt > MAX_ATTEMPTS:
            _apply_escalation(response, attempt)
        return response

    def _unmatched_response(
        self,
        echo: dict[str, Any],
        context: Mapping[str, Any],
        alternatives: list[dict[str, Any]],
        ambiguous: bool,
        text: str | None,
        attempt: int,
    ) -> dict[str, Any]:
        triage, missing = render_steps(self.triage, context)
        response: dict[str, Any] = {
            "advisory_only": True,
            "matched": False,
            "ambiguous": ambiguous,
            "query": echo,
            "entry": None,
            "alternatives": alternatives,
            "triage": triage,
            "attempt": attempt,
            "max_attempts": MAX_ATTEMPTS,
            "report_hint": REPORT_HINT,
        }
        if ambiguous:
            response["ambiguity_hint"] = AMBIGUITY_HINT
        if text:
            response["fingerprint"], response["normalized_text"] = fingerprint(text)
        missing = _dedupe(missing)
        if missing:
            response["missing_params"] = missing
        if attempt > MAX_ATTEMPTS:
            response["triage"] = []
            _apply_escalation(response, attempt)
        return response


def _apply_escalation(response: dict[str, Any], attempt: int) -> None:
    response["next_actions"] = []
    response["stop_recovery"] = True
    response["escalation"] = {
        "reason": (
            f"Attempt {attempt} exceeds the limit of {MAX_ATTEMPTS} diagnosis rounds "
            f"(1 initial diagnosis + {MAX_ATTEMPTS - 1} re-diagnose rounds)."
        ),
        "instruction": ESCALATION_INSTRUCTION,
    }


# ---------------------------------------------------------------------------
# Query normalization
# ---------------------------------------------------------------------------


def _clean_str(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TaxonomyQueryError(f"'{name}' must be a string")
    stripped = value.strip()
    return stripped or None


def _clean_int(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise TaxonomyQueryError(f"'{name}' must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    raise TaxonomyQueryError(f"'{name}' must be an integer")


def _normalize_query(params: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(params, Mapping):
        raise TaxonomyQueryError("params must be an object")
    query: dict[str, Any] = {}
    for key in ("error_id", "error_text", "action_name", "gdb_client_id", "category"):
        value = _clean_str(params.get(key), key)
        if value is not None:
            query[key] = value
    label = _clean_str(params.get("error_label"), "error_label")
    if label is not None:
        query["error_label"] = label.upper()
    if "category" in query:
        query["category"] = query["category"].lower()
        if query["category"] not in PREFIX_BY_CATEGORY:
            raise TaxonomyQueryError(
                f"Unknown category '{query['category']}'; expected one of {sorted(PREFIX_BY_CATEGORY)}"
            )
    port = _clean_int(params.get("port"), "port")
    if port is not None:
        query["port"] = port
    max_alternatives = _clean_int(params.get("max_alternatives"), "max_alternatives")
    if max_alternatives is not None:
        query["max_alternatives"] = max(0, min(max_alternatives, MAX_ALTERNATIVES_LIMIT))
    attempt = _clean_int(params.get("attempt"), "attempt")
    if attempt is not None:
        query["attempt"] = max(1, attempt)
    return query


def _query_echo(query: Mapping[str, Any]) -> dict[str, Any]:
    echo = dict(query)
    text = echo.get("error_text")
    if isinstance(text, str) and len(text) > QUERY_TEXT_PREVIEW_CHARS:
        echo["error_text"] = text[:QUERY_TEXT_PREVIEW_CHARS] + "..."
    return echo


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def parse_taxonomy(
    raw: Any,
    *,
    known_actions: Iterable[str] | None = None,
    known_skills: Iterable[str] | None = None,
) -> Taxonomy:
    """Build a Taxonomy from a decoded YAML document; raise TaxonomyError on violations."""
    if not isinstance(raw, Mapping):
        raise TaxonomyError(["taxonomy document is not a mapping"])
    problems: list[str] = []
    version = raw.get("schema_version")
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        problems.append(f"unsupported schema_version {version!r}")
    raw_entries = raw.get("entries")
    if not isinstance(raw_entries, list) or not raw_entries:
        problems.append("'entries' must be a non-empty list")
        raw_entries = []
    entries: list[Entry] = []
    for index, item in enumerate(raw_entries):
        parsed = _parse_entry(item, index, problems)
        if parsed is not None:
            entries.append(parsed)
    triage = raw.get("triage") or []
    if not isinstance(triage, list):
        problems.append("'triage' must be a list")
        triage = []
    problems.extend(validate(entries, triage, known_actions=known_actions, known_skills=known_skills))
    if problems:
        raise TaxonomyError(problems)
    return Taxonomy(entries, triage, int(version))


def load_taxonomy_from_text(text: str, **kwargs: Any) -> Taxonomy:
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise TaxonomyError([f"YAML error: {exc}"]) from exc
    return parse_taxonomy(raw, **kwargs)


def read_packaged_taxonomy_text() -> str:
    """Read the packaged YAML (importlib.resources first, source tree as fallback)."""
    try:
        return (
            importlib_resources.files(TAXONOMY_RESOURCE_PACKAGE)
            .joinpath(TAXONOMY_RESOURCE_NAME)
            .read_text(encoding="utf-8")
        )
    except (ModuleNotFoundError, FileNotFoundError, AttributeError):
        path = Path(__file__).resolve().parent.parent / "resources" / TAXONOMY_RESOURCE_NAME
        return path.read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def load_taxonomy() -> Taxonomy:
    """Load and validate the packaged taxonomy once per process."""
    return load_taxonomy_from_text(read_packaged_taxonomy_text())


def safe_hint(
    *,
    error_text: str | None = None,
    error_label: str | None = None,
    action_name: str | None = None,
) -> dict[str, Any] | None:
    """Best-effort hint for existing error paths. Never raises."""
    try:
        if not isinstance(error_text, str) or not error_text.strip():
            return None
        return load_taxonomy().hint_for(error_text=error_text, error_label=error_label, action_name=action_name)
    except Exception:  # noqa: BLE001 - a taxonomy problem must never break the error path
        _logger.debug("Error taxonomy hint unavailable", exc_info=True)
        return None


__all__ = [
    "CATEGORY_TITLES",
    "Entry",
    "FEASIBILITY",
    "FEASIBILITY_POLICY",
    "MATCH_THRESHOLD",
    "MAX_ATTEMPTS",
    "MIN_LEAD",
    "Match",
    "PATH_FREE_ACTIONS",
    "PREFIX_BY_CATEGORY",
    "Taxonomy",
    "TaxonomyError",
    "TaxonomyQueryError",
    "UnknownTaxonomyKeyError",
    "fingerprint",
    "load_taxonomy",
    "load_taxonomy_from_text",
    "next_free_id",
    "normalize_error_text",
    "parse_taxonomy",
    "read_packaged_taxonomy_text",
    "render_params",
    "render_steps",
    "render_text",
    "safe_hint",
    "select",
    "validate",
]
