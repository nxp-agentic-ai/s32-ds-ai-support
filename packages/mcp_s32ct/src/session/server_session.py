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

"""Lifecycle manager for a single headless S32CT ``-serverMode`` session.

A running S32 Configuration Tools instance started with ``-serverMode`` keeps
its process alive and serves JSON-RPC over an embedded HTTP server
(``http://<host>:<port>/jsonrpc``). This module lets the MCP own exactly one
such instance and reuse it for every live call, so commands run without the
multi-minute launcher startup cost on each invocation.

Design constraints (from the feature requirements):

* The MCP NEVER launches S32CT silently. In the default ``ask`` mode a missing
  session is reported as an explicit decision for the user (start managed,
  start manually, or use the CLI fallback). Only ``managed`` mode may
  auto-launch, and only an MCP-launched (managed) process is ever auto-relaunched
  on failure; an externally attached instance is never resurrected. An explicit
  ``s32ct.server_start`` is remembered as consent, so a session the user asked
  for is restarted after an unexpected death even in ``ask`` mode.
* Readiness is confirmed by polling ``rpc.discover`` after spawn, before the
  session is advertised as usable.
* A single shared :class:`RpcClient` is reused across calls (its OpenRPC
  discovery cache therefore lives for the whole session).
* The live OpenRPC surface discovered for the session is CACHED on it. The MCP
  action catalog is rebuilt on every tool call, so without that cache an
  instance that died between two calls would make every live action name
  disappear from the catalog and the dispatcher would answer UNKNOWN_ACTION -
  "no such action" - to what is really "the session died, restart it". With the
  cache the live actions stay addressable and the next live call goes through
  the normal recovery path.
* Graceful shutdown goes through ``framework.exit`` (optionally saving), then
  waits for the port to free and the process to exit, escalating to
  ``terminate()`` and finally ``kill()`` so no orphan process survives. An
  explicit shutdown also clears the cached surface and the launch consent: the
  user stopped the session on purpose, so nothing may silently restart it.


The class is deliberately free of any MCP/tool imports so it can be unit-tested
with a fake ``Popen`` factory and a fake client factory.
"""

from __future__ import annotations

import enum
import logging
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from nxp.mcp.s32ct.client.rpc_client import RpcClient, RpcError, RpcTimeoutError
from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME

from .surface_cache import SurfaceCache


logger = logging.getLogger(MCP_SERVER_NAME)

# Factory types kept injectable so tests can substitute fakes without patching.
PopenFactory = Callable[[list[str]], "subprocess.Popen[Any]"]
ClientFactory = Callable[[int, str, int], RpcClient]

# Eclipse application id of the S32 Configuration Tools framework. Duplicated
# here (small constant) rather than imported from ``tools.launcher`` to keep
# this module import-light and launcher-independent.
S32CT_APPLICATION = "com.nxp.swtools.framework.application"


class ServerMode(enum.StrEnum):
    """What the MCP is allowed to do when a live session is needed."""

    ASK = "ask"
    MANAGED = "managed"
    ATTACH = "attach"
    OFF = "off"

    @classmethod
    def parse(cls, value: str) -> "ServerMode":
        """Parse a config string, falling back to ASK on an unknown value."""

        try:
            return cls(str(value).strip().lower())
        except ValueError:
            logger.warning(
                "Unknown server_mode %r; defaulting to 'ask'.", value
            )
            return cls.ASK


class SessionState(enum.StrEnum):
    """Observable lifecycle state of the managed session."""

    STOPPED = "stopped"           # nothing running that we own
    STARTING = "starting"         # launched, waiting for readiness
    READY = "ready"               # answering rpc.discover
    ATTACHED = "attached"         # reachable instance we did NOT launch
    FAILED = "failed"             # launch or readiness failed
    STOPPING = "stopping"         # graceful shutdown in progress
    # Launched fine but never served JSON-RPC: this install does not support
    # -serverMode. Distinct from FAILED because the remedy is different (use
    # another install / the headless CLI, not "retry with a longer timeout").
    UNSUPPORTED = "unsupported"


class SessionError(Exception):
    """Raised for lifecycle failures (launch, readiness, shutdown)."""


class ServerModeUnsupportedError(SessionError):
    """The launched S32CT install does not serve JSON-RPC in ``-serverMode``.

    Not every S32CT release implements ``-serverMode``. The ones that do not
    accept the flag **silently**: the process starts, never opens the JSON-RPC
    port, and never prints a diagnostic. The only usable signal is therefore
    negative - no response on the expected port within the startup budget - so
    this is raised once the process has been reaped, to distinguish "this
    install cannot do server mode" (switch install, or use the headless CLI)
    from a generic readiness timeout (retry, raise the timeout).
    """


class SessionClientProxy:
    """Client-shaped facade that forwards every call through a session.

    :func:`nxp.mcp.shared.action.openrpc_method_to_executable_action` only ever
    needs ``.call(method, **params)`` from the client it is handed, so routing
    the synthesized live handlers through this proxy - instead of a bare
    :class:`RpcClient` - is what makes the live JSON-RPC surface honour the
    session's shared connection, its ``call_timeout_s`` and its bounded
    reconnect logic. Without it each discovered method would talk to its own
    short-lived client and none of the lifecycle guarantees would apply.

    ``list_methods`` / ``discover`` are delegated too so catalog building can
    reuse the session's already-warm OpenRPC discovery cache.
    """

    __slots__ = ("_session",)

    def __init__(self, session: "S32CTServerSession") -> None:
        self._session = session

    def call(self, method: str, **params: Any) -> Any:
        # A lifecycle failure is translated into ConnectionError on purpose.
        # The synthesized live handlers (nxp.mcp.shared.action.synthesis) map
        # ConnectionError onto a RETRYABLE dependency error, which is exactly
        # what "the S32CT instance went away" is. Letting SessionError escape
        # would surface as an opaque INTERNAL_ERROR instead, hiding both the
        # cause and the fact that retrying (after a restart) can succeed.
        #
        # RpcTimeoutError is NOT a SessionError, so it passes through as-is:
        # the instance is alive but slow, which the live handlers report as an
        # ACTION_TIMEOUT that may still complete, not as "unreachable".
        try:
            return self._session.call(method, **params)
        except SessionError as exc:
            raise ConnectionError(str(exc)) from exc

    def list_methods(self) -> list[dict[str, Any]]:
        return self._session.list_methods()

    def discover(self) -> Any:
        return self._session.discover()


    def is_ready(self) -> bool:
        return self._session.state in (SessionState.READY, SessionState.ATTACHED)


@dataclass(slots=True)
class S32CTServerSession:

    """Owns at most one headless S32CT instance and its shared RPC client.

    Thread-safe: launch / reconnect / shutdown are serialized under a single
    reentrant lock because MCP tool calls run concurrently.
    """

    # --- configuration (captured once, from S32CTSettings) ---
    launcher: Path
    launcher_ini: Path
    distribution: str
    host: str = "127.0.0.1"
    port: int = 11001
    mode: ServerMode = ServerMode.ASK
    startup_timeout_s: int = 60
    call_timeout_s: int = 30
    reconnect_attempts: int = 1
    shutdown_timeout_s: int = 20
    workspace: Optional[Path] = None
    preload_mex: Optional[Path] = None
    save_on_exit: bool = False

    # Which install this session launches. Informational only (the launcher
    # pair above is what actually gets spawned), but reported through
    # ``status()`` so an agent juggling several installs can tell the sessions
    # apart without re-deriving the install from the launcher path.
    install_path: Optional[Path] = None
    version_label: str = ""


    # --- injectable seams for testing ---
    popen_factory: Optional[PopenFactory] = None
    client_factory: Optional[ClientFactory] = None
    port_probe: Optional[Callable[[], bool]] = None
    # Where the persisted JSON-RPC surface lives. Injected by tests so they
    # never read or write the real per-user cache; None means the default
    # per-user location.
    surface_cache_dir: Optional[Path] = None


    # --- runtime state (not set by the caller) ---

    _state: SessionState = field(default=SessionState.STOPPED, init=False)
    _proc: Optional["subprocess.Popen[Any]"] = field(default=None, init=False)
    _client: Optional[RpcClient] = field(default=None, init=False)
    _managed: bool = field(default=False, init=False)
    _lock: threading.RLock = field(default_factory=threading.RLock, init=False)
    _last_error: str = field(default="", init=False)
    # The OpenRPC document from this session's single ``rpc.discover``. Cached
    # here because :meth:`RpcClient.discover` re-sends the request every time it
    # is called (only its internal ``_ensure_discovered`` consults the cache),
    # so without this a caller asking for the spec would pay for a round-trip.
    _spec: Optional[dict[str, Any]] = field(default=None, init=False)
    # Last known live OpenRPC method objects, kept across an instance death.
    #
    # The MCP rebuilds its action catalog on EVERY tool call, and it builds it
    # from whatever ``list_methods`` returns. If the instance is gone at that
    # moment the list is empty, every live action name vanishes from the
    # catalog, and the dispatcher rejects the next live call with
    # UNKNOWN_ACTION - a "that action does not exist" answer to what is really
    # "the session died". Remembering the surface keeps those actions
    # addressable, so the call reaches the session and the normal recovery /
    # relaunch path runs instead.
    _method_cache: Optional[list[dict[str, Any]]] = field(default=None, init=False)
    # Whether the user explicitly asked for this session (s32ct.server_start).
    #
    # ``ask`` mode forbids launching without consent, but that consent was
    # already given for a session started this way. Remembering it is what lets
    # an unexpectedly killed instance be restarted on the next live call, while
    # still never spawning anything for a session nobody asked for.
    _launch_consent: bool = field(default=False, init=False)
    # True when ``_method_cache`` was restored from disk and has not yet been
    # confirmed against a running instance. It means "these names are known to
    # belong to this install", NOT "an instance is up": the actions are
    # listable and searchable, but executing one still needs a live session.
    # Kept separate from the in-memory cache so the two cannot be confused -
    # see :meth:`has_recoverable_surface`, which must not treat a restored
    # surface as a session it may silently relaunch.
    _surface_from_disk: bool = field(default=False, init=False)
    # Which configuration the live instance has open, as far as the MCP can
    # tell. Updated after every successful live call (see _track_config_state)
    # so a launcher-backed action routed over JSON-RPC can decide whether
    # loading its own project_path would replace the user's work. Only changes
    # made through the MCP are seen; edits made in the S32CT GUI are not.
    _open_mex: Optional[Path] = field(default=None, init=False)
    _unsaved_changes: bool = field(default=False, init=False)
    # False when the MCP attached to an instance it did not start: it then has
    # no idea what is open, and callers must treat the state as unknown.
    _open_state_known: bool = field(default=False, init=False)


    def __post_init__(self) -> None:
        """Clamp the timing settings, then prime the surface from disk.

        A ``0`` or negative ``startup_timeout_s`` would make the readiness loop
        body never execute, so every launch would "time out" immediately with a
        confusing 'no response' diagnostic. Rather than fail opaquely at the
        first launch, coerce the obviously-wrong values to a sane floor and say
        so once, at construction time.
        """

        for name, floor in (
            ("startup_timeout_s", 1),
            ("call_timeout_s", 1),
            ("shutdown_timeout_s", 1),
            ("reconnect_attempts", 0),
        ):
            value = int(getattr(self, name))
            if value < floor:
                logger.warning(
                    "s32ct.settings.%s=%s is invalid; using %d instead.",
                    name, value, floor,
                )
                setattr(self, name, floor)

        # Load the surface this install advertised the last time an instance
        # ran. The method set belongs to the installation, not to a process, so
        # it is still valid - and it is the only way search_actions can list
        # the live actions on a cold MCP start, before anything is running.
        restored = self._surface_cache().load()
        if restored:
            self._method_cache = restored
            self._surface_from_disk = True
            logger.info(
                "Restored %d cached S32CT JSON-RPC method(s) for port %s from "
                "disk. They are searchable now; executing one still requires a "
                "live instance.",
                len(restored), self.port,
            )

    def _surface_cache(self) -> SurfaceCache:
        """Return the on-disk surface cache for this session's installation."""

        return SurfaceCache(
            install_path=self.install_path,
            distribution=self.distribution,
            version_label=self.version_label,
            cache_dir=self.surface_cache_dir,
        )


    # ------------------------------------------------------------------ seams
    def _new_client(self) -> RpcClient:
        if self.client_factory is not None:
            return self.client_factory(self.port, self.host, self.call_timeout_s)
        return RpcClient(port=self.port, host=self.host, timeout=self.call_timeout_s)

    def _spawn(self, cmd: list[str]) -> "subprocess.Popen[Any]":
        if self.popen_factory is not None:
            return self.popen_factory(cmd)
        # Detach stdout/stderr to pipes we never read would risk a full-pipe
        # deadlock on a long-lived process, so discard them. The JSON-RPC
        # channel - not stdout - is how we talk to the instance.
        return subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )

    # ------------------------------------------------------------- properties
    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def is_managed(self) -> bool:
        return self._managed

    @property
    def open_mex(self) -> Optional[Path]:
        """The .mex the live instance has open, or None (nothing / unsaved)."""

        return self._open_mex

    @property
    def has_unsaved_changes(self) -> bool:
        """Whether changes were made through the MCP since the last load/save."""

        return self._unsaved_changes

    @property
    def open_state_known(self) -> bool:
        """False when the open configuration cannot be known (external attach)."""

        return self._open_state_known

    def _note_external_attach(self) -> None:
        """Forget the open-config state: an instance we did not start may hold anything."""

        self._open_mex = None
        self._unsaved_changes = False
        self._open_state_known = False

    @staticmethod
    def _is_read_only(method: str) -> bool:
        """Whether *method* leaves the open configuration untouched.

        Single source of truth for both :meth:`_track_config_state` (after a
        successful call) and :meth:`_note_unanswered_call` (after a timeout),
        so the two can never disagree about what counts as an edit. An unknown
        method is treated as an edit - the safe direction, because it only
        ever causes an extra confirmation.
        """

        local = method.rsplit(".", 1)[-1]
        return local.startswith(("list", "get")) or local in (
            "exportCode", "updateCode", "discover", "exit",
        )

    def _track_config_state(self, method: str, params: dict[str, Any]) -> None:
        """Update the open-config state after a successful live call. Lock held.

        Read-only calls (list*/get*, exportCode, updateCode, rpc.discover)
        change nothing. Anything else is treated as an edit, so an unknown
        method errs on the side of "there are unsaved changes" - the safe
        direction, because it only ever causes an extra confirmation.
        """

        if method == "framework.loadMex":
            path = params.get("path") or params.get("file") or params.get("mexPath")
            self._open_mex = Path(path).resolve() if path else None
            self._unsaved_changes = False
            self._open_state_known = True
        elif method == "framework.saveMex":
            path = params.get("path")
            if path:
                self._open_mex = Path(path).resolve()
            self._unsaved_changes = False
        elif method == "framework.createConfiguration":
            self._open_mex = None
            self._unsaved_changes = True
            self._open_state_known = True
        elif self._is_read_only(method):
            return
        else:
            self._unsaved_changes = True

    def _note_unanswered_call(self, method: str) -> None:
        """Record that *method* got no answer in time. Lock held.

        S32CT may still complete the call after the timeout - in a live run
        both framework.createConfiguration and framework.getMex finished
        seconds after the MCP had reported them as timed out. For a call that
        may edit the configuration the MCP therefore no longer knows what is
        open, so the state is marked unknown. That makes open_project ask
        before a later live action replaces whatever the timed-out call
        produced. A read-only call cannot have changed anything and leaves
        the state untouched.
        """

        if self._is_read_only(method):
            return
        self._open_mex = None
        self._unsaved_changes = False
        self._open_state_known = False

    # ---------------------------------------------------------- command build
    def _build_command(self) -> list[str]:
        """Assemble the documented ``-serverMode`` launcher command line."""

        cmd = [
            str(self.launcher),
            "-noSplash",
            "--launcher.ini", str(self.launcher_ini),
            "-application", S32CT_APPLICATION,
            "-consoleLog",
        ]
        # The integrated S32DS launcher blocks on the workspace-selection
        # dialog unless -data is supplied; the standalone product manages its
        # own workspace.
        if self.distribution == "integrated_s32ds" and self.workspace is not None:
            cmd += ["-data", str(self.workspace)]
        cmd += ["-serverMode", "-serverPort", str(self.port)]
        if self.preload_mex is not None:
            cmd += ["-Load", str(self.preload_mex)]
        return cmd

    # --------------------------------------------------------------- probing
    def _port_is_open(self) -> bool:
        """Cheap TCP connect probe: is anything listening on host:port?

        A ``port_probe`` seam may be injected (tests) to make the state machine
        deterministic without real sockets; otherwise a short TCP connect is
        attempted against ``host:port``.
        """

        if self.port_probe is not None:
            return self.port_probe()
        try:
            with socket.create_connection((self.host, self.port), timeout=1.0):
                return True
        except OSError:
            return False


    def _probe_ready(self) -> bool:
        """Return True when a JSON-RPC server answers ``rpc.discover``.

        Reuses an already-discovered client instead of building a new one, so a
        session performs exactly one ``rpc.discover`` for its lifetime: that
        single call is both the readiness check and the warm-up of the OpenRPC
        cache every later call validates against.
        """

        existing = self._client
        if existing is not None and existing.is_ready():
            return True
        try:
            client = existing if existing is not None else self._new_client()
            self._spec = client.discover()
            self._client = client
            # Remember the live method surface the moment discovery succeeds,
            # not only when search_actions later calls list_methods(). Readiness
            # is reached here by BOTH the attach path and the launch path, so a
            # caller that goes straight from s32ct.server_start to a live action
            # - with no search_actions in between - still has a cached surface.
            # Without this, has_recoverable_surface() sees an empty cache after
            # an external kill, the live actions drop out of the rebuilt
            # catalog, and the next call is rejected as UNKNOWN_ACTION instead
            # of relaunching the session.
            self._remember_live_surface(client)
            return True
        except (ConnectionError, RpcError, OSError) as exc:
            self._last_error = str(exc)
            # Never leave a half-initialized client behind: the next attempt
            # has to start from a clean one.
            self._client = None
            self._spec = None
            return False

    def _remember_live_surface(self, client: Any) -> None:
        """Cache the live OpenRPC surface from *client*, persisting on change.

        Shared by the readiness probe and :meth:`list_methods` so the surface
        is remembered through exactly one code path regardless of which call
        first reaches a running instance. Best-effort: a discovery that yields
        nothing leaves any existing cache untouched (an empty result must never
        erase a known-good surface), and a client that cannot list methods is
        simply not cached rather than raising into the readiness check.
        """

        try:
            methods = client.list_methods()
        except (ConnectionError, RpcError, OSError):
            return
        if not methods:
            return
        changed = methods != self._method_cache
        self._method_cache = methods
        # Confirmed against a running instance, not merely restored from disk.
        self._surface_from_disk = False
        if changed:
            self._surface_cache().store(methods)


    # ------------------------------------------------------------- public API
    def ensure_ready(self, *, allow_launch: Optional[bool] = None) -> SessionState:
        """Return a usable session, launching one only when permitted.

        Resolution order:
          1. If we already hold a READY/ATTACHED client that still answers,
             reuse it.
          2. If an instance is reachable on the port, attach to it (never
             launched by us -> ATTACHED).
          3. Otherwise launch one, but only when launching is permitted:
             ``allow_launch`` overrides; when it is None the decision follows
             the configured mode (only MANAGED may auto-launch).

        Raises :class:`SessionError` when a session is needed but launching is
        not permitted (the caller turns this into the ``ask`` decision prompt),
        or when a launch attempt fails readiness.

        ``allow_launch=True`` is recorded as standing consent for this session:
        a session the user explicitly started is restarted if its instance
        later dies, instead of leaving every live action permanently broken
        until the user notices and repeats ``s32ct.server_start``.
        """

        with self._lock:
            if allow_launch:
                self._launch_consent = True

            if self.mode is ServerMode.OFF:
                raise SessionError("server_mode=off: live JSON-RPC is disabled.")

            # 1. Reuse a client we already validated, if it still responds.
            if self._client is not None and self._state in (
                SessionState.READY,
                SessionState.ATTACHED,
            ):
                if self._client_alive():
                    return self._state
                # Lost it; fall through to recovery below.
                logger.info("S32CT session lost; attempting to recover.")

            # 2. Attach to an already-running instance (ours or external).
            if self._port_is_open() and self._probe_ready():
                # If we have no process handle, this is an external instance.
                if self._proc is None:
                    self._managed = False
                    if self._state is not SessionState.ATTACHED:
                        self._note_external_attach()
                    self._state = SessionState.ATTACHED
                else:
                    self._state = SessionState.READY
                return self._state

            # 3. Need to launch. Is that permitted?
            #
            # ``attach`` and ``off`` never launch, by definition - not even on
            # an explicit request, otherwise ``s32ct.server_start`` would
            # silently contradict the documented contract of those modes. For
            # the modes that MAY launch, ``allow_launch`` decides: ``managed``
            # auto-launches on demand, while ``ask`` launches only when the
            # caller explicitly opted in (allow_launch=True).
            if self.mode is ServerMode.ATTACH:
                raise SessionError(
                    "server_mode=attach only connects to an externally started "
                    "S32CT instance and never launches one. Start S32CT "
                    f"manually with -serverMode -serverPort {self.port}, or set "
                    "server_mode to 'ask'/'managed' to let the MCP launch it."
                )
            # ``managed`` auto-launches on demand. ``ask`` launches when the
            # caller opts in now (allow_launch=True) or opted in earlier for
            # this same session: a restart after an unexpected death is the
            # continuation of that one decision, not a new silent spawn.
            permitted = (
                bool(allow_launch)
                if allow_launch is not None
                else (self.mode is ServerMode.MANAGED or self._launch_consent)
            )
            if not permitted:
                raise SessionError(
                    "No running S32CT session and launching is not permitted "
                    f"in server_mode={self.mode}."
                )
            if allow_launch is None and self._launch_consent:
                logger.info(
                    "S32CT instance on port %s is gone; restarting the session "
                    "that was explicitly started earlier.",
                    self.port,
                )
            return self._launch_locked()


    def _client_alive(self) -> bool:
        """Health check: process (if ours) alive AND the endpoint still there.

        Deliberately does NOT call ``discover()`` when the spec is already
        cached: :meth:`RpcClient.discover` is unconditional (only
        ``_ensure_discovered`` consults the cache), so using it as a liveness
        probe would re-run ``rpc.discover`` on every single live call and
        defeat the point of a long-lived session. Once discovery has happened,
        a TCP probe answers "is it still there?"; a connection that drops
        mid-call is caught by :meth:`call` and routed into recovery.
        """

        if self._managed and self._proc is not None and self._proc.poll() is not None:
            return False
        client = self._client
        if client is None:
            return False
        if client.is_ready():
            return self._port_is_open()
        try:
            client.discover()
            return True
        except (ConnectionError, RpcError, OSError):
            return False

    def _launch_locked(self) -> SessionState:
        """Launch a managed instance and wait for readiness. Lock held."""

        if self._port_is_open():
            raise SessionError(
                f"Port {self.port} is already in use by another process; "
                "refusing to launch a second instance. Attach to it or choose "
                "another port."
            )

        cmd = self._build_command()
        logger.info(
            "Launching headless S32CT: %s",
            " ".join(f'"{c}"' if " " in c else c for c in cmd),
        )
        self._state = SessionState.STARTING
        try:
            self._proc = self._spawn(cmd)
        except (OSError, ValueError) as exc:
            self._state = SessionState.FAILED
            self._last_error = str(exc)
            raise SessionError(f"Failed to spawn S32CT: {exc}") from exc

        self._managed = True
        if self._wait_until_ready():
            self._state = SessionState.READY
            # A fresh instance has only the preloaded .mex (if any) open.
            self._open_mex = self.preload_mex.resolve() if self.preload_mex else None
            self._unsaved_changes = False
            self._open_state_known = True
            logger.info("Headless S32CT ready on %s:%s", self.host, self.port)
            return self._state

        # Readiness never arrived. The process must not survive in either
        # case, so reap it first and only then decide what to report.
        process_exited = self._proc is not None and self._proc.poll() is not None
        self._kill_process()
        self._proc = None
        self._client = None
        self._managed = False

        if process_exited:
            # It died on its own: a genuine launch failure (bad arguments,
            # missing workspace, licence problem, ...).
            self._state = SessionState.FAILED
            raise SessionError(
                f"S32CT exited before serving JSON-RPC on port {self.port} "
                f"(last error: {self._last_error or 'no response'})."
            )

        # It stayed alive but never opened the port. S32CT releases without
        # -serverMode support behave exactly like this: they ignore the flag
        # silently and run as an ordinary headless instance, printing no
        # diagnostic of their own. A missing endpoint is therefore the only
        # signal available, and it is the diagnosis - not a timeout worth
        # retrying. The process was killed above, so nothing is orphaned.
        self._state = SessionState.UNSUPPORTED
        raise ServerModeUnsupportedError(
            f"S32CT at {self.install_path or self.launcher} started but never "
            f"served JSON-RPC on {self.host}:{self.port} within "
            f"{self.startup_timeout_s}s. This install most likely does not "
            "support -serverMode (unsupported releases ignore the flag "
            "silently). The process has been terminated. Use an install that "
            "supports server mode, or fall back to the headless-CLI s32ct.* "
            "actions."
        )

    def _wait_until_ready(self) -> bool:
        """Poll until the instance answers rpc.discover or startup times out."""

        deadline = time.monotonic() + self.startup_timeout_s
        while time.monotonic() < deadline:
            # If a managed process has already exited, stop waiting early.
            if self._proc is not None and self._proc.poll() is not None:
                self._last_error = (
                    f"process exited with code {self._proc.returncode} "
                    "before becoming ready"
                )
                return False
            if self._port_is_open() and self._probe_ready():
                return True
            time.sleep(0.5)
        return False

    def call(self, method: str, **params: Any) -> Any:
        """Forward a JSON-RPC call on the shared session, reconnecting once.

        Only a managed session is relaunched on a dropped connection; an
        attached (externally started) session is reported as lost instead of
        being resurrected.

        A call that gets no answer within ``call_timeout_s`` raises
        :class:`RpcTimeoutError` and is NOT resent: the instance is alive and
        may still complete it, so a resend would run the same request twice.
        If the call may have edited the configuration, the open-config state
        is marked unknown (see :meth:`_note_unanswered_call`).
        """

        with self._lock:
            self.ensure_ready()
            assert self._client is not None
            try:
                try:
                    result = self._client.call(method, **params)
                except RpcTimeoutError:
                    # Must come before the OSError branch: RpcTimeoutError is
                    # a TimeoutError, hence an OSError. The instance accepted
                    # the request and is still working on it, so reconnecting
                    # and resending would run the same request a second time
                    # while the first is still in progress.
                    raise
                except (ConnectionError, OSError) as exc:
                    logger.info(
                        "Live call %s failed (%s); attempting recovery.", method, exc
                    )
                    if not self._recover_locked():
                        raise SessionError(
                            f"S32CT session lost and could not be recovered: {exc}"
                        ) from exc
                    assert self._client is not None
                    # A fresh connection after a genuine drop. This retry may
                    # itself time out; the outer handler covers that case too.
                    result = self._client.call(method, **params)
            except RpcTimeoutError as exc:
                logger.info(
                    "Live call %s got no response within %ss; not resending "
                    "(the instance may still complete it).",
                    method, exc.timeout,
                )
                self._note_unanswered_call(method)
                raise
            self._track_config_state(method, params)
            return result

    def discover(self) -> Any:
        """Return this session's OpenRPC document, from cache when possible.

        ``rpc.discover`` is sent exactly once per session: the readiness probe
        performs it and keeps the result here. Repeat callers get the cached
        document, because :meth:`RpcClient.discover` would otherwise re-issue
        the request on every call.
        """

        with self._lock:
            self.ensure_ready()
            if self._spec is not None:
                return self._spec
            assert self._client is not None
            self._spec = self._client.discover()
            return self._spec

    def list_methods(self) -> list[dict[str, Any]]:
        """Return the live OpenRPC method objects from the shared session.

        Delegating here - rather than letting catalog building spin up its own
        client - is what keeps the OpenRPC discovery cache alive for the whole
        session instead of being rebuilt on every tool call.

        The result is also remembered in ``_method_cache`` so the live action
        surface stays known after the instance dies; see
        :meth:`cached_methods`.
        """

        with self._lock:
            self.ensure_ready()
            assert self._client is not None
            methods = self._client.list_methods()
            # Remember and persist through the shared helper so the readiness
            # probe and this path cannot drift apart.
            self._remember_live_surface(self._client)
            return methods



    def cached_methods(self) -> list[dict[str, Any]]:
        """Return the last known live method surface, without any I/O.

        This is what keeps a dead session recoverable. Catalog building runs on
        every tool call and cannot reach a dead instance, so without a
        remembered surface the live actions would silently vanish from the
        catalog and the very next live call would be rejected as UNKNOWN_ACTION
        instead of reaching the session and triggering its restart.

        May come from this process (discovery ran earlier and the instance has
        since died) or from the on-disk cache written by a previous MCP run;
        :meth:`surface_is_from_disk` distinguishes the two. Either way these
        are the real method objects for this install, so the actions built from
        them carry the correct schemas.

        Empty when this install has never been discovered (nothing cached on
        disk either) or after an explicit shutdown (the surface is deliberately
        forgotten, because the user asked for the session to end).
        """

        with self._lock:
            return list(self._method_cache or ())

    def surface_is_from_disk(self) -> bool:
        """Whether the known surface is restored-but-unconfirmed.

        ``True`` means it came from the on-disk cache and no instance has
        answered in this process yet: the actions are listable and searchable,
        but a live instance is still required to execute one. Callers use this
        to tell the agent "discoverable" apart from "ready to run", which the
        presence of the actions alone cannot express.
        """

        with self._lock:
            return self._surface_from_disk and bool(self._method_cache)

    def has_recoverable_surface(self) -> bool:
        """Whether a live surface is known AND this session may be revived.

        True only when a surface is known and the session is allowed to come
        back on its own: an MCP-managed instance, or one the user explicitly
        started. An externally attached instance we never owned is excluded -
        it is not ours to relaunch, so advertising its actions as still usable
        would promise a recovery that cannot happen.

        A surface merely restored from disk does NOT make a session
        recoverable: nobody has asked for an instance in this process, so
        relaunching on the next live call would be exactly the silent spawn the
        consent policy forbids. Those actions are still listed (that is the
        point of the cache), but the first call reports an unreachable instance
        and the user decides whether to start one.
        """

        with self._lock:
            if not self._method_cache:
                return False
            if self.mode in (ServerMode.OFF, ServerMode.ATTACH):
                return False
            return self._managed or self._launch_consent


    def try_attach(self) -> bool:
        """Attach to an already-running instance without ever launching one.


        Catalog building needs to know "is a live surface reachable right now?"
        on every tool call, and must answer that question without side effects:
        discovery is not consent to spawn a process. Returns ``True`` when the
        session holds a usable client afterwards.
        """

        with self._lock:
            if self.mode is ServerMode.OFF:
                return False
            if self._client is not None and self._state in (
                SessionState.READY,
                SessionState.ATTACHED,
            ) and self._client_alive():
                return True
            if self._port_is_open() and self._probe_ready():
                if self._proc is None:
                    self._managed = False
                    if self._state is not SessionState.ATTACHED:
                        self._note_external_attach()
                    self._state = SessionState.ATTACHED
                else:
                    self._state = SessionState.READY
                return True
            return False

    def _recover_locked(self) -> bool:
        """Attempt bounded recovery of a dropped session. Lock held."""

        # An attached instance is not ours to relaunch. We may still be able to
        # re-probe it: if it answers again, restore ATTACHED so the next
        # ensure_ready() takes the cheap reuse path instead of re-probing.
        if not self._managed:
            self._client = None
            if self._port_is_open() and self._probe_ready():
                self._state = SessionState.ATTACHED
                return True
            self._state = SessionState.STOPPED
            return False

        for attempt in range(1, self.reconnect_attempts + 1):
            logger.info("Reconnect attempt %d/%d", attempt, self.reconnect_attempts)
            # If the process died, relaunch it; if it is alive, just re-probe.
            if self._proc is None or self._proc.poll() is not None:
                try:
                    self._kill_process()
                    self._launch_locked()
                    return True
                except SessionError:
                    continue
            elif self._probe_ready():
                self._state = SessionState.READY
                return True
            time.sleep(0.5)
        return False

    # --------------------------------------------------------------- shutdown
    def shutdown(self, *, save: Optional[bool] = None) -> dict[str, Any]:
        """Gracefully stop a managed session via ``framework.exit``.

        An externally attached instance is left running (we did not start it);
        we only drop our client reference. A managed instance is asked to exit,
        then we wait for the port to free and escalate to terminate/kill so no
        orphan survives.

        Either way this is a deliberate stop, so the remembered live surface
        and the standing launch consent are dropped: the live actions must
        disappear from the catalog and nothing may silently restart the
        session. That is the difference between "the user ended it" and "it
        died unexpectedly", which is recovered from instead.
        """

        with self._lock:
            report: dict[str, Any] = {
                "was_managed": self._managed,
                "method": None,
                "port_released": False,
                "forced": False,
            }

            # Consent and the cached surface are revoked before any of the
            # teardown below, so a concurrent tool call cannot observe a
            # half-stopped session as still recoverable and resurrect it.
            self._method_cache = None
            self._launch_consent = False
            # Nothing is open once the session ends.
            self._open_mex = None
            self._unsaved_changes = False
            self._open_state_known = False

            if not self._managed:
                self._client = None
                prev = self._state
                self._state = SessionState.STOPPED
                report["method"] = "detached"
                report["port_released"] = not self._port_is_open()
                report["previous_state"] = str(prev)
                return report

            self._state = SessionState.STOPPING

            effective_save = self.save_on_exit if save is None else bool(save)

            # 1. Ask the framework to exit cleanly.
            if self._client is not None:
                try:
                    self._client.call("framework.exit", save=effective_save)
                    report["method"] = "framework.exit"
                except (RpcError, ConnectionError, OSError) as exc:
                    # Instance may exit so abruptly the HTTP reply is lost; that
                    # is not an error for our purposes.
                    logger.info("framework.exit returned %s (continuing).", exc)
                    report["method"] = "framework.exit (no clean reply)"

            # 2. Wait for the process to exit and the port to free.
            if self._wait_for_exit(self.shutdown_timeout_s):
                report["port_released"] = not self._port_is_open()
            else:
                # 3. Escalate: terminate -> kill.
                report["forced"] = True
                self._kill_process()
                report["port_released"] = not self._port_is_open()

            self._client = None
            self._proc = None
            self._managed = False
            self._state = SessionState.STOPPED
            return report

    def _wait_for_exit(self, timeout_s: float) -> bool:
        """Wait for a managed process to exit AND the port to free."""

        if self._proc is None:
            return not self._port_is_open()
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            exited = self._proc.poll() is not None
            if exited and not self._port_is_open():
                return True
            time.sleep(0.25)
        return self._proc.poll() is not None and not self._port_is_open()

    def _kill_process(self) -> None:
        """Force-stop the managed process (terminate, then kill). Lock held."""

        proc = self._proc
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        logger.error(
                            "S32CT process %s did not die after kill().",
                            getattr(proc, "pid", "?"),
                        )
        except OSError as exc:
            logger.warning("Error while killing S32CT process: %s", exc)

    # ----------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        """Return an inspectable snapshot of the session (no side effects)."""

        with self._lock:
            pid = getattr(self._proc, "pid", None) if self._proc is not None else None
            proc_alive = (
                self._proc is not None and self._proc.poll() is None
            )
            return {
                "state": str(self._state),
                "mode": str(self.mode),
                "managed": self._managed,
                "host": self.host,
                "port": self.port,
                "pid": pid,
                "process_alive": proc_alive,
                "port_open": self._port_is_open(),
                "client_ready": self._client is not None and self._client.is_ready(),
                "last_error": self._last_error,
                # Live-surface bookkeeping. These explain WHY the live actions
                # are (or are not) still listed in the catalog while the
                # instance is down, so "the action disappeared" never has to be
                # guessed at: 'cached_live_methods' is how many are remembered
                # and 'recoverable' is whether the session may revive itself.
                "cached_live_methods": len(self._method_cache or ()),
                "launch_consent": self._launch_consent,
                # What the live instance has open, so an agent can tell the
                # user before an action replaces it.
                "open_mex": str(self._open_mex) if self._open_mex else "",
                "unsaved_changes": self._unsaved_changes,
                "open_state_known": self._open_state_known,
                "recoverable": self.has_recoverable_surface(),
                # True when the surface came from the on-disk cache and no
                # instance has answered yet in this process: the live actions
                # are searchable, but running one needs an instance started
                # first.
                "surface_from_disk": self.surface_is_from_disk(),
                "surface_cache_path": str(self._surface_cache().path),


                # Which install backs this session - the discriminator an agent
                # needs when several sessions run side by side on different
                # ports against different S32CT installs.
                "installation_path": (
                    str(self.install_path) if self.install_path else ""
                ),
                "version": self.version_label,
                "distribution": self.distribution,
                "launcher": str(self.launcher) if str(self.launcher) else "",
                "call_timeout_s": self.call_timeout_s,
            }
