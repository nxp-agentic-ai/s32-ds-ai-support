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

"""
Static ``start_tool`` handler for the S32DS MCP server.

Unlike live methods (``buildProject``, ``getProjectInfo``, ...) that require
the S32DS IDE and its RPC bridge to already be running, ``start_tool`` is
served entirely by the MCP server itself. This lets the agent bring the tool
up before issuing any live JSON-RPC calls.

Behaviour:
  * If the RPC bridge answers at ``host:port``, no-op and report
    ``status="already_running"``.
  * Otherwise, resolve the launcher and workspace, spawn the S32DS launcher
    detached with an explicit ``-data <workspace>`` argument, poll the RPC
    bridge until it answers or ``timeoutMs`` elapses, and report
    ``status="started"`` or ``status="failed"`` with the elapsed time and PID.

The handler and its OpenRPC-shaped parameter declaration are adapted into a
shared ``ActionExecutable`` in ``nxp.mcp.s32ds.actions.start_tool`` and merged
into the action catalog - see ``nxp.mcp.s32ds.actions.dynamic.build_action_catalog``.
"""

from __future__ import annotations

import json
import logging
import os
import pathlib
import subprocess
import time
import urllib.error
import urllib.request
from typing import Optional

from nxp.mcp.shared.install import default_scan_roots, iter_install_dirs, parse_s32ds_version

from nxp.mcp.s32ds.metadata.server import MCP_SERVER_NAME

logger = logging.getLogger(MCP_SERVER_NAME)


_DEFAULT_TIMEOUT_MS = 60_000
_POLL_INTERVAL_S = 0.5

# Only these executable basenames are ever accepted as an S32DS launcher.
# This is what prevents a caller from pointing us at an arbitrary binary
# (e.g. "/etc/passwd", "..\\..\\bin\\evil.exe") via ``installationPath`` or
# the ``S32DS_INSTALL_PATH`` environment variable.
_LAUNCHER_NAMES = ("s32ds.exe", "s32ds")
_SAFE_LAUNCHER_NAMES = frozenset(_LAUNCHER_NAMES)

# Relative folders probed under a given install directory, in priority order.
# S32DS ships its launcher inside <install>/eclipse; the empty entry keeps
# support for a path that already points at the launcher folder.
_LAUNCHER_SUBDIRS = ("eclipse", "")

# Environment variable consulted when the caller does not pass an explicit
# 'installationPath'.
_INSTALL_ENV_VAR = "S32DS_INSTALL_PATH"

# Environment variable consulted when the caller does not pass an explicit
# 'workspacePath'. Mirrors the existing S32DS_INSTALL_PATH fallback used by
# _resolve_launcher so both inputs behave the same way.
_WORKSPACE_ENV_VAR = "S32DS_WORKSPACE"

# Eclipse marks an initialized workspace with this directory. Its presence is
# the only cheap, reliable signal that a path is a real workspace and not an
# unrelated (or mistyped) folder that Eclipse would silently initialize.
_WORKSPACE_MARKER_DIR = ".metadata"

# Install-level Eclipse IDE preferences, relative to the launcher directory.
# RECENT_WORKSPACES here is the most-recently-used workspace list; the first
# entry is what the workspace chooser would have preselected for the user.
_IDE_PREFS_RELATIVE = pathlib.PurePath(
	"configuration", ".settings", "org.eclipse.ui.ide.prefs"
)
_RECENT_WORKSPACES_KEY = "RECENT_WORKSPACES"

# Key in s32ds.ini holding the fallback workspace for a clean installation,
# e.g. "-Dosgi.instance.area.default=@user.home/workspaceS32DS.3.6.9".
_INI_RELATIVE = pathlib.PurePath("s32ds.ini")
_INI_DEFAULT_WORKSPACE_KEY = "-Dosgi.instance.area.default="
_ECLIPSE_USER_HOME_TOKEN = "@user.home"


def _probe_launcher_dir(folder: pathlib.Path) -> Optional[pathlib.Path]:
	"""Return the first existing launcher under ``folder`` or its eclipse subdir."""
	for subdir in _LAUNCHER_SUBDIRS:
		base = folder / subdir if subdir else folder
		for name in _LAUNCHER_NAMES:
			candidate = base / name
			if candidate.is_file():
				return candidate
	return None


def _discover_launcher() -> Optional[pathlib.Path]:
	"""Find the newest S32DS launcher under the standard NXP install roots.

	Only directories named like ``S32DS.<major>.<minor>[.<patch>]`` are
	considered, so unrelated NXP products are never launched.
	"""
	candidates: list[tuple[tuple[int, ...], pathlib.Path]] = []
	for install in iter_install_dirs():
		version, _ = parse_s32ds_version(install.name)
		if not version:
			continue
		launcher = _probe_launcher_dir(install)
		if launcher is not None:
			candidates.append((version, launcher))
	if not candidates:
		return None
	candidates.sort(key=lambda item: item[0], reverse=True)
	return candidates[0][1]

def _is_rpc_bridge_up(host: str, port: int, timeout_s: float = 1.0) -> bool:
	"""
	Return ``True`` if the S32DS RPC bridge answers ``rpc.discover`` at
	``host:port``. Any transport or JSON-RPC error is treated as "not up".
	"""
	url = f"http://{host}:{port}/rpc"
	body = json.dumps({
		"jsonrpc": "2.0",
		"method": "rpc.discover",
		"id": 0,
	}).encode("utf-8")
	req = urllib.request.Request(
		url, data=body, headers={"Content-Type": "application/json"}, method="POST",
	)
	try:
		with urllib.request.urlopen(req, timeout=timeout_s) as resp:
			resp.read()
		return True
	except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
		return False


def _resolve_launcher(installation_path: Optional[str]) -> Optional[str]:
	"""
	Best-effort *and* safety-checked resolution of the S32DS launcher.

	Order:
	  1. Explicit ``installation_path`` argument: the S32DS install root
	     (e.g. ``C:\\NXP\\S32DS.3.6.10``), its ``eclipse`` subfolder, or a
	     direct path to ``s32ds.exe`` / ``s32ds``.
	  2. ``S32DS_INSTALL_PATH`` environment variable, interpreted the same way.
	  3. Auto-discovery of the newest ``S32DS.*`` install under the standard
	     NXP scan roots.
	  4. ``None`` - caller must fail with a clear error.

	Security:
	  * The input is canonicalised with ``pathlib.Path.resolve`` so any
	    ``..`` traversal is collapsed before we inspect the result.
	  * We refuse to execute anything whose basename is not in
	    :data:`_SAFE_LAUNCHER_NAMES` - a caller cannot coerce us into
	    spawning an arbitrary binary (e.g. ``/etc/passwd``, ``cmd.exe``,
	    ``malicious.exe``) by pointing ``installationPath`` at it.
	"""
	for candidate in (installation_path, os.environ.get(_INSTALL_ENV_VAR)):
		if not candidate:
			continue

		# Canonicalise first so any ``..`` segments are collapsed *before*
		# we look at the basename. ``strict=False`` lets us handle paths
		# whose final component may not yet exist (we check below).
		try:
			resolved = pathlib.Path(candidate).resolve(strict=False)
		except (ValueError, OSError) as e:
			logger.debug("start_tool: cannot resolve %r: %s", candidate, e)
			continue
		if resolved.is_file():
			# Caller pointed straight at a file. Accept it only if its
			# basename is a known S32DS launcher.
			if resolved.name in _SAFE_LAUNCHER_NAMES:
				return str(resolved)
			logger.warning(
				"start_tool: refusing to execute non-launcher path %s "
				"(basename must be one of %s)",
				resolved, sorted(_SAFE_LAUNCHER_NAMES),
			)
			continue

		# Caller pointed at a folder. Look for a known launcher name
		# inside the resolved folder or its eclipse subfolder (joining
		# after resolve keeps us inside the intended directory).
		launcher = _probe_launcher_dir(resolved)
		if launcher is not None:
			return str(launcher)
		logger.debug(
			"start_tool: no launcher under %s or %s",
			resolved, resolved / "eclipse",
		)

	discovered = _discover_launcher()
	if discovered is not None:
		logger.debug("start_tool: auto-discovered launcher %s", discovered)
		return str(discovered)
	return None


def _unescape_java_properties_value(raw: str) -> str:
	"""
	Decode a value read from a java.util.Properties file.

	Eclipse writes these files with ':', '=' and '\\' escaped, so a Windows
	path appears on disk as "C\\:\\\\Users\\\\me\\\\workspace". A plain string
	split would leave those backslashes in place and produce a path that does
	not exist, so the escapes have to be undone before the value is usable.
	"""
	result: list[str] = []
	index = 0
	while index < len(raw):
		char = raw[index]
		if char == "\\" and index + 1 < len(raw):
			nxt = raw[index + 1]
			# Eclipse escapes the structural characters plus the separator
			# itself; 'n' is kept because RECENT_WORKSPACES is newline joined.
			if nxt == "n":
				result.append("\n")
			else:
				result.append(nxt)
			index += 2
			continue
		result.append(char)
		index += 1
	return "".join(result)


def _read_recent_workspace(launcher_dir: pathlib.Path) -> Optional[str]:
	"""
	Return the most recently used workspace recorded by the IDE, if any.

	Reads RECENT_WORKSPACES from the install-level Eclipse IDE preferences.
	The list is newline separated and ordered most-recent-first, so the first
	entry is exactly what the workspace chooser would have preselected. This
	is a read-only probe: the preferences file is never modified, so manual
	launches keep behaving as the user configured them.
	"""
	prefs_path = launcher_dir / _IDE_PREFS_RELATIVE
	try:
		content = prefs_path.read_text(encoding="utf-8", errors="replace")
	except OSError as e:
		logger.debug("start_tool: cannot read IDE prefs %s: %s", prefs_path, e)
		return None

	for line in content.splitlines():
		stripped = line.strip()
		if not stripped.startswith(f"{_RECENT_WORKSPACES_KEY}="):
			continue
		raw_value = stripped.split("=", 1)[1]
		decoded = _unescape_java_properties_value(raw_value)
		for entry in decoded.split("\n"):
			entry = entry.strip()
			if entry:
				return entry
		return None
	return None


def _read_ini_default_workspace(launcher_dir: pathlib.Path) -> Optional[str]:
	"""
	Return the default workspace declared in s32ds.ini, if any.

	Used on a clean installation where the IDE has never run and therefore has
	no RECENT_WORKSPACES entry yet. The value is read from the installation
	instead of being hardcoded, because it embeds the product version
	(e.g. "@user.home/workspaceS32DS.3.6.9") and would otherwise silently go
	stale on every S32DS release.
	"""
	ini_path = launcher_dir / _INI_RELATIVE
	try:
		content = ini_path.read_text(encoding="utf-8", errors="replace")
	except OSError as e:
		logger.debug("start_tool: cannot read %s: %s", ini_path, e)
		return None

	for line in content.splitlines():
		stripped = line.strip()
		if not stripped.startswith(_INI_DEFAULT_WORKSPACE_KEY):
			continue
		value = stripped[len(_INI_DEFAULT_WORKSPACE_KEY):].strip()
		if not value:
			return None
		if value.startswith(_ECLIPSE_USER_HOME_TOKEN):
			remainder = value[len(_ECLIPSE_USER_HOME_TOKEN):].lstrip("/\\")
			return str(pathlib.Path.home() / remainder) if remainder else str(pathlib.Path.home())
		return value
	return None


def _resolve_workspace(
	workspace_path: Optional[str],
	launcher: str,
) -> tuple[Optional[str], str]:
	"""
	Resolve which workspace the IDE should open, and where that value came from.

	Order (first hit wins):
	  1. Explicit ``workspace_path`` argument.
	  2. ``S32DS_WORKSPACE`` environment variable.
	  3. RECENT_WORKSPACES from the install-level IDE preferences - the
	     workspace the chooser would have preselected.
	  4. ``-Dosgi.instance.area.default`` from s32ds.ini - the clean-install
	     default.

	Returns a ``(path, source)`` pair where ``source`` is one of
	``"explicit"``, ``"env"``, ``"recent"``, ``"ini-default"`` or ``"none"``.
	The source is reported back to the caller so an agent can tell whether it
	is operating on a workspace it chose or one that was inferred for it.
	"""
	launcher_dir = pathlib.Path(launcher).parent

	env_value = os.environ.get(_WORKSPACE_ENV_VAR)
	ordered: tuple[tuple[Optional[str], str], ...] = (
		(workspace_path, "explicit"),
		(env_value, "env"),
		(_read_recent_workspace(launcher_dir), "recent"),
		(_read_ini_default_workspace(launcher_dir), "ini-default"),
	)

	for candidate, source in ordered:
		if not candidate:
			continue
		try:
			resolved = pathlib.Path(candidate).resolve(strict=False)
		except (ValueError, OSError) as e:
			logger.debug("start_tool: cannot resolve workspace %r: %s", candidate, e)
			continue
		return str(resolved), source

	return None, "none"


def _describe_workspace_state(workspace: str) -> tuple[bool, Optional[str]]:
	"""
	Classify a resolved workspace path.

	Returns ``(is_initialized, warning)``. Eclipse silently creates a brand-new
	empty workspace when handed a path that does not exist, so a typo in
	'workspacePath' would otherwise look like a clean success while leaving the
	agent with no projects. Surfacing that as a warning keeps the launch
	working while making the situation visible in the response.
	"""
	path = pathlib.Path(workspace)
	if (path / _WORKSPACE_MARKER_DIR).is_dir():
		return True, None
	if not path.exists():
		return False, (
			f"Workspace '{workspace}' does not exist yet; S32DS will create and "
			f"initialize it. Verify the path if you expected existing projects."
		)
	return False, (
		f"Workspace '{workspace}' exists but has no '{_WORKSPACE_MARKER_DIR}' "
		f"directory, so it is not an initialized S32DS workspace. S32DS will "
		f"initialize it. Verify the path if you expected existing projects."
	)


def start_tool(
	*,
	installationPath: Optional[str] = None,
	workspacePath: Optional[str] = None,
	timeoutMs: int = _DEFAULT_TIMEOUT_MS,
	host: str = "localhost",
	port: int = 8088,
) -> dict:
	"""
	Launch the S32DS IDE if its RPC bridge is not already answering.

	The launcher is always started with an explicit ``-data <workspace>``
	argument. Without it the IDE shows its interactive workspace chooser and
	stops before loading the plugin that serves the RPC bridge, which an agent
	cannot dismiss - the call would spin until ``timeoutMs`` and report a
	failure even though the process started correctly.

	Args:
		installationPath: Optional S32DS install root (e.g.
			``C:\\NXP\\S32DS.3.6.10``), its ``eclipse`` subfolder, or the
			launcher executable itself. When omitted, falls back to the
			``S32DS_INSTALL_PATH`` environment variable, then to
			auto-discovery of the newest install under the standard NXP roots.
		workspacePath: Optional workspace to open. When omitted, resolved from
			the ``S32DS_WORKSPACE`` environment variable, then the IDE's
			most-recently-used workspace, then the installation default - see
			:func:`_resolve_workspace`.
		timeoutMs: Maximum time to wait for the RPC bridge to come up after
			spawning the launcher. Defaults to 60 s.
		host: RPC bridge host to probe. Rarely changed.
		port: RPC bridge port to probe. Rarely changed.

	Returns:
		Dict with ``status`` in ``{"already_running", "started", "failed"}``,
		plus ``host``, ``port``, ``elapsedMs``, and (when applicable) ``pid``,
		``workspacePath``, ``workspaceSource``, ``warning`` or ``error``.
	"""
	start = time.monotonic()

	# 1. Fast path - already up.
	if _is_rpc_bridge_up(host, port):
		return {
			"status": "already_running",
			"host": host,
			"port": port,
			"elapsedMs": int((time.monotonic() - start) * 1000),
		}

	# 2. Resolve the launcher.
	launcher = _resolve_launcher(installationPath)
	if launcher is None:
		return {
			"status": "failed",
			"host": host,
			"port": port,
			"elapsedMs": int((time.monotonic() - start) * 1000),
			"error": (
				"Could not locate the S32DS launcher. Pass 'installationPath' "
				"pointing at the S32DS install root (e.g. C:\\NXP\\S32DS.3.6.10), "
				"its 'eclipse' subfolder, or the launcher executable, or set the "
				"S32DS_INSTALL_PATH environment variable. Auto-discovery found no "
				f"S32DS.* install under: {[str(r) for r in default_scan_roots()]}"
			),
		}

	# 3. Resolve the workspace. Required: launching without '-data' leaves the
	#    IDE waiting on its workspace chooser, which no agent can dismiss.
	workspace, workspace_source = _resolve_workspace(workspacePath, launcher)
	if workspace is None:
		return {
			"status": "failed",
			"host": host,
			"port": port,
			"launcher": launcher,
			"workspaceSource": workspace_source,
			"elapsedMs": int((time.monotonic() - start) * 1000),
			"error": (
				"Could not determine which workspace to open, so S32DS would "
				"stop at its interactive workspace chooser. Pass "
				"'workspacePath', or set the S32DS_WORKSPACE environment "
				"variable."
			),
		}

	_, workspace_warning = _describe_workspace_state(workspace)
	if workspace_warning:
		logger.warning("start_tool: %s", workspace_warning)

	# 4. Spawn detached so the MCP server does not block on the IDE process.
	#    '-nosplash' keeps an automated launch from flashing a splash screen.
	#    Passing a list (never a string) keeps shell=False, so nothing in the
	#    resolved paths can be interpreted as shell syntax.
	command = [launcher, "-nosplash", "-data", workspace]
	try:
		# On Windows we want the IDE fully detached from our console. On
		# POSIX, start_new_session gives us the same effect.
		popen_kwargs: dict = {"close_fds": True}
		if os.name == "nt":
			# CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS
			popen_kwargs["creationflags"] = 0x00000200 | 0x00000008
		else:
			popen_kwargs["start_new_session"] = True
		proc = subprocess.Popen(command, **popen_kwargs)
	except OSError as e:
		return {
			"status": "failed",
			"host": host,
			"port": port,
			"launcher": launcher,
			"workspacePath": workspace,
			"workspaceSource": workspace_source,
			"elapsedMs": int((time.monotonic() - start) * 1000),
			"error": f"Failed to spawn S32DS launcher: {e}",
		}

	# 5. Poll the RPC bridge until it answers or we time out.
	deadline = start + max(0, int(timeoutMs)) / 1000.0
	while time.monotonic() < deadline:
		if _is_rpc_bridge_up(host, port):
			started_result = {
				"status": "started",
				"host": host,
				"port": port,
				"pid": proc.pid,
				"launcher": launcher,
				"workspacePath": workspace,
				"workspaceSource": workspace_source,
				"elapsedMs": int((time.monotonic() - start) * 1000),
			}
			if workspace_warning:
				started_result["warning"] = workspace_warning
			return started_result
		time.sleep(_POLL_INTERVAL_S)

	timeout_result = {
		"status": "failed",
		"host": host,
		"port": port,
		"pid": proc.pid,
		"launcher": launcher,
		"workspacePath": workspace,
		"workspaceSource": workspace_source,
		"elapsedMs": int((time.monotonic() - start) * 1000),
		"error": (
			f"S32DS launcher spawned (pid={proc.pid}) but its RPC bridge did not "
			f"start answering on {host}:{port} within {timeoutMs} ms. The IDE may "
			f"be waiting on a UI prompt (for example a workspace migration or "
			f"upgrade dialog for '{workspace}'), or may still be initializing - "
			f"a first launch on a new workspace can exceed the timeout."
		),
	}
	if workspace_warning:
		timeout_result["warning"] = workspace_warning
	return timeout_result


# --- OpenRPC-shaped param declaration ---------------------------------------
#
# Same shape as items in a live method's ``params`` list. Consumed by the
# shared ``RpcClient._validate_params_from_list``.


START_TOOL_PARAMS: list[dict] = [
	{
		"name": "installationPath",
		"required": False,
		"schema": {
			"type": "string",
			"description": (
				"Optional S32DS install root (e.g. C:\\NXP\\S32DS.3.6.10), its "
				"'eclipse' subfolder, or the launcher executable. When omitted, "
				"falls back to the S32DS_INSTALL_PATH environment variable, "
				"then to auto-discovery of the newest install under the "
				"standard NXP roots."
			),
		},
		"summary": "S32DS install root, eclipse folder, or launcher executable.",
	},
	{
		"name": "workspacePath",
		"required": False,
		"schema": {
			"type": "string",
			"description": (
				"Optional workspace folder to open. The IDE is always launched "
				"with '-data <workspace>' so it never stops at the interactive "
				"workspace chooser. When omitted, falls back to the "
				"S32DS_WORKSPACE environment variable, then the IDE's "
				"most-recently-used workspace, then the installation default. "
				"Pass this only to open a workspace other than the last one "
				"used. A path that is not an initialized workspace is still "
				"launched, but the response carries a 'warning' and the IDE "
				"will create an empty workspace there."
			),
		},
		"summary": "Workspace folder to open; defaults to the last one used.",
	},
	{
		"name": "timeoutMs",
		"required": False,
		"schema": {
			"type": "integer",
			"minimum": 0,
			"description": (
				"Maximum time to wait for the RPC bridge to answer after "
				"spawning the launcher. Default 60000 ms."
			),
		},
		"summary": "Max wait for RPC bridge readiness, in milliseconds.",
	},
	{
		"name": "host",
		"required": False,
		"schema": {
			"type": "string",
			"description": "RPC bridge host to probe. Default 'localhost'.",
		},
		"summary": "RPC bridge host.",
	},
	{
		"name": "port",
		"required": False,
		"schema": {
			"type": "integer",
			"minimum": 1,
			"description": "RPC bridge port to probe. Default 8088.",
		},
		"summary": "RPC bridge port.",
	},
]
