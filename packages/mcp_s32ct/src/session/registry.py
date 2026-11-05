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

"""Port-keyed pool of headless S32CT ``-serverMode`` sessions.

A single :class:`S32CTServerSession` owns one instance on one port. That is
enough when there is exactly one S32 Configuration Tools install, but a host
commonly carries several (``S32ConfigTools.2026.R1.9``,
``S32ConfigTools.2026.R1.9_260406``, an S32DS-integrated copy, ...) and an agent
may legitimately want to drive more than one at a time - for example to compare
how two releases resolve the same clock tree.

This registry is the piece that makes that possible. The port is the identity of
a live session, because the port is what a JSON-RPC caller actually addresses:

* ``port`` omitted  -> the configured default port (``settings.jsonrpc_port``).
* ``port`` supplied -> that port's session, created on first use.

So the routing rules an agent can rely on are:

1. A live session already exists on the requested port -> it is reused, and
   every live JSON-RPC action is forwarded through it (shared connection,
   ``call_timeout_s``, bounded reconnect).
2. No session of ours on that port, but something is already listening -> we
   attach to it (``state='attached'``) and never launch a second instance.
3. Nothing there -> a new session is created for that port, bound to the
   requested install (``installation_path``) or to the startup-selected one.

Launch policy. :meth:`catalog_session` never launches in any mode: it runs on
every tool call, so spawning there would make an arbitrary request absorb the
cold start (close to a minute) and risk blowing the client's request timeout.
:meth:`live_session` does launch, but only in ``managed`` mode - the unattended
policy that already consents to it - and it is called from the background
warm-up at server startup rather than from a request. In ``ask`` (the default),
``attach`` and ``off`` nothing here ever launches, so a process is spawned only
by an explicit ``s32ct.server_start``.

An on-demand launch or restart still happens for ``managed`` and for explicitly
started sessions, inside :meth:`S32CTServerSession.call` - the real "first live
need" - which is what recovers a session whose instance died.
"""



from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Iterator, Optional

from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME

from .server_session import ServerMode, S32CTServerSession

logger = logging.getLogger(MCP_SERVER_NAME)

__all__ = ["S32CTSessionRegistry"]


class S32CTSessionRegistry:
    """Owns every live S32CT session, keyed by JSON-RPC port.

    Thread-safe: the MCP serves tool calls concurrently, so creating a session
    for a port is serialized to avoid two callers racing to build (and then
    launch) two sessions for the same port.
    """

    __slots__ = (
        "_ctx", "_settings", "_default_port", "_host", "_mode",
        "_sessions", "_lock",
    )

    def __init__(
        self,
        ctx: Any,
        settings: Any,
        *,
        default_port: int,
        host: str,
        mode: ServerMode,
    ) -> None:
        self._ctx = ctx
        self._settings = settings
        self._default_port = int(default_port)
        self._host = str(host)
        self._mode = mode
        self._sessions: dict[int, S32CTServerSession] = {}
        self._lock = threading.RLock()

    # ----------------------------------------------------------- properties
    @property
    def default_port(self) -> int:
        """Port used when a caller does not name one."""

        return self._default_port

    @property
    def mode(self) -> ServerMode:
        """Configured launch policy (``ask`` / ``managed`` / ``attach`` / ``off``)."""

        return self._mode

    @property
    def enabled(self) -> bool:
        """Whether the live-session layer is usable at all."""

        return self._mode is not ServerMode.OFF

    def resolve_port(self, port: Optional[int]) -> int:
        """Return the effective port for a request (caller's, else default)."""

        return int(port) if port else self._default_port

    # -------------------------------------------------------------- lookup
    def existing(self, port: Optional[int] = None) -> Optional[S32CTServerSession]:
        """Return the session already registered for *port*, if any.

        Pure lookup: never creates, never probes, never launches.
        """

        with self._lock:
            return self._sessions.get(self.resolve_port(port))

    def sessions(self) -> list[S32CTServerSession]:
        """Snapshot of every registered session, ordered by port."""

        with self._lock:
            return [self._sessions[p] for p in sorted(self._sessions)]

    def __iter__(self) -> Iterator[S32CTServerSession]:
        return iter(self.sessions())

    def __len__(self) -> int:
        with self._lock:
            return len(self._sessions)

    # ------------------------------------------------------------ creation
    def get_or_create(
        self,
        port: Optional[int] = None,
        *,
        install: Any = None,
    ) -> S32CTServerSession:
        """Return the session for *port*, creating it if this is its first use.

        ``install`` is an optional ``InstallInfo``-shaped object (as produced by
        ``tools.launcher._explicit_install_info``) selecting which S32CT
        installation the session should launch. It is only honoured when the
        session is created, or when the existing session has not yet started a
        process - rebinding the launcher under a running instance would make
        ``status()`` lie about what is actually running. Callers that need to
        switch install on a live port must stop that session first.
        """

        effective_port = self.resolve_port(port)
        with self._lock:
            session = self._sessions.get(effective_port)
            if session is None:
                session = self._build(effective_port, install)
                self._sessions[effective_port] = session
                logger.info(
                    "Created S32CT live session for port %d (install=%s).",
                    effective_port,
                    session.install_path or "<startup default>",
                )
                return session

            if install is not None:
                self._rebind(session, install)
            return session

    def _attach_or_autolaunch(self, session: S32CTServerSession) -> bool:
        """Attach to *session*; in ``managed`` mode start it when nothing is up.

        ``try_attach`` never launches, which is exactly right for ``ask`` (a
        process is only ever spawned by an explicit ``s32ct.server_start``) and
        for ``attach`` / ``off``. But ``managed`` is documented as "the MCP MAY
        auto-launch a headless instance on first live need, without
        prompting", and the live path is that first need. Without this the
        promise is never kept: nothing on the normal discovery / execute path
        ever calls ``ensure_ready``, so a ``managed`` deployment would silently
        degrade to the headless-CLI fallback forever.

        ``ensure_ready()`` is called with ``allow_launch=None`` so the decision
        stays with the session and its configured mode - only ``MANAGED``
        auto-launches there. Returns whether the session ended up usable.
        """

        try:
            if session.try_attach():
                return True
        except OSError as exc:
            # A probe failure is a "nothing there" answer, not an error worth
            # propagating into catalog building.
            logger.debug("Attach probe failed on port %s: %s", session.port, exc)

        if self._mode is not ServerMode.MANAGED:
            return False

        logger.info(
            "server_mode=managed and no S32CT instance is serving on port %d; "
            "launching one now (install=%s).",
            session.port,
            session.install_path or "<startup default>",
        )
        try:
            session.ensure_ready()
            return True
        except Exception as exc:  # noqa: BLE001 - degrade to the CLI fallback
            # A failed auto-launch must not break catalog building; the caller
            # falls back to the headless-CLI actions and the reason is logged.
            logger.warning(
                "Auto-launch of a managed S32CT session on port %d failed: %s. "
                "Falling back to the headless-CLI actions.",
                session.port, exc,
            )
            return False

    def live_session(self, port: Optional[int] = None) -> Optional[S32CTServerSession]:
        """Return a session serving on *port*, or ``None``.

        Attaches to an externally started instance if one is listening. In
        ``managed`` mode an instance is launched when none is up, which is what
        that mode promises; ``ask`` / ``attach`` / ``off`` never launch here, so
        discovery is not taken as consent to spawn a process.
        """

        if not self.enabled:
            return None
        session = self.get_or_create(port)
        return session if self._attach_or_autolaunch(session) else None


    def catalog_session(self, port: Optional[int] = None) -> Optional[S32CTServerSession]:
        """Return the session the action catalog should be built against.

        Like :meth:`live_session`, but it also returns a session with no running
        instance, in the two cases where the live actions must still be listed:

        1. ``has_recoverable_surface()`` - the session discovered the surface
           and may restart itself. The catalog is rebuilt on every tool call;
           if a momentarily unreachable session were reported as "no session",
           its live actions would vanish and the next live call would be
           rejected as UNKNOWN_ACTION - which looks like the action never
           existed and leaves no path back, because only a call that reaches
           the session can restart it.
        2. ``surface_is_from_disk()`` - the surface was restored from the cache
           written by a previous MCP run. Nothing is running, but the methods
           are real for this install, so an agent can search them and read
           their schemas immediately after an MCP restart instead of having to
           start an instance just to find out what exists.

        Strictly side-effect-free in EVERY mode: ``try_attach`` never launches
        and both fallbacks only read state already in memory. This runs on each
        tool call, so launching here would make an arbitrary request absorb the
        ~1 minute cold start and risk exceeding the client's request timeout.
        In ``managed`` mode the instance is instead brought up by the
        background warm-up at server startup, and any later launch or restart
        happens inside :meth:`S32CTServerSession.call`, which is already the
        documented "first live need". A session nobody has used, or one the
        user explicitly stopped, yields ``None`` as before.
        """

        if not self.enabled:
            return None
        session = self.get_or_create(port)
        try:
            if session.try_attach():
                return session
        except OSError as exc:
            logger.debug("Attach probe failed on port %s: %s", session.port, exc)
        if session.has_recoverable_surface() or session.surface_is_from_disk():
            return session
        return None





    # ------------------------------------------------------------ shutdown
    def shutdown_all(self) -> list[dict[str, Any]]:
        """Stop every managed session; leave attached instances running.

        Used by the ``atexit`` hook so no MCP-launched process outlives the
        server. Never raises: a failure to stop one session must not prevent
        the others from being stopped.
        """

        reports: list[dict[str, Any]] = []
        for session in self.sessions():
            try:
                reports.append({"port": session.port, **session.shutdown()})
            except Exception as exc:  # noqa: BLE001 - cleanup must not raise
                logger.warning(
                    "Error stopping S32CT session on port %d: %s",
                    session.port, exc,
                )
                reports.append({"port": session.port, "error": str(exc)})
        return reports

    # ------------------------------------------------------------ internals
    def _build(self, port: int, install: Any) -> S32CTServerSession:
        """Construct a session for *port* bound to *install* (or the default)."""

        # Imported lazily: the registry is deliberately independent of the
        # launcher module so it stays unit-testable without filesystem probing.
        from nxp.mcp.s32ct.tools.launcher import _session_workspace

        ctx = self._ctx
        if install is not None:
            launcher = install.launcher
            launcher_ini = install.launcher_ini
            distribution = install.distribution
            install_path = install.path
            version_label = install.version_label
        else:
            launcher = ctx.launcher
            launcher_ini = ctx.tools_ini
            distribution = ctx.distribution
            install_path = ctx.install if ctx.is_selected else None
            version_label = ctx.version_label

        preload = str(getattr(self._settings, "preload_mex", "") or "")
        return S32CTServerSession(
            launcher=launcher,
            launcher_ini=launcher_ini,
            distribution=distribution,
            host=self._host,
            port=port,
            mode=self._mode,
            startup_timeout_s=int(self._settings.startup_timeout_s),
            call_timeout_s=int(self._settings.call_timeout_s),
            reconnect_attempts=int(self._settings.reconnect_attempts),
            shutdown_timeout_s=int(self._settings.shutdown_timeout_s),
            # Only the Eclipse-integrated launcher needs an explicit -data
            # workspace; the standalone product manages its own.
            workspace=(
                _session_workspace()
                if distribution == "integrated_s32ds"
                else None
            ),
            preload_mex=Path(preload) if preload else None,
            save_on_exit=bool(self._settings.save_on_exit),
            install_path=install_path,
            version_label=version_label,
        )

    def _rebind(self, session: S32CTServerSession, install: Any) -> None:
        """Point an idle session at a different install.

        Refuses to touch a session that already owns a process: the launcher
        paths describe what is running, so silently swapping them would make
        ``status()`` misreport the live instance.
        """

        from nxp.mcp.s32ct.tools.launcher import _session_workspace

        if session.is_managed:
            raise ValueError(
                f"A managed S32CT session is already running on port "
                f"{session.port} from {session.install_path or 'the configured install'}. "
                "Stop it with s32ct.server_stop before starting a session for a "
                "different installation_path, or choose another port."
            )

        session.launcher = install.launcher
        session.launcher_ini = install.launcher_ini
        session.distribution = install.distribution
        session.install_path = install.path
        session.version_label = install.version_label
        session.workspace = (
            _session_workspace()
            if install.distribution == "integrated_s32ds"
            else None
        )
