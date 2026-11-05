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

"""On-disk cache of the live JSON-RPC method surface of an S32CT install.

An S32CT instance advertises its JSON-RPC surface through ``rpc.discover``.
That surface is a property of the INSTALLATION, not of a particular process:
the same install always answers with the same methods. But it can only be read
from a RUNNING instance, and in-memory state dies with the MCP process. So on
every MCP restart the live actions are absent from ``search_actions`` until an
instance happens to be up and discovery has run - even though the answer was
already known in the previous session.

This module persists that surface so the knowledge survives a restart:

* ``search_actions`` can list and search the live methods immediately at
  startup, with no instance running and no discovery round-trip.
* An agent can plan a live workflow (and see the real parameter schemas) before
  deciding to pay for a session start.

The cache is keyed by installation path and distribution, because that pair is
what determines the surface. The JSON-RPC port is deliberately NOT part of the
key: it is a transport detail, and the same install serves the same methods on
whatever port it was told to listen on.

Important: a cached surface is NOT a promise that anything is running. Actions
restored from it are still ``jsonrpc_live`` and still require a live instance to
execute; the cache only makes them discoverable. Callers are responsible for
telling the agent which of the two situations it is in - see the
``live_surface_state`` field on the ``search_actions`` response.

The cache is best-effort by design. Any read or write failure (missing
directory, unreadable file, concurrent write, schema change) degrades to "no
cache" rather than raising: a stale or absent cache must never be able to break
action discovery, which is also why reads validate the payload shape instead of
trusting it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

from nxp.mcp.s32ct.metadata.server import MCP_SERVER_NAME

logger = logging.getLogger(MCP_SERVER_NAME)

__all__ = [
    "SURFACE_CACHE_VERSION",
    "surface_cache_dir",
    "SurfaceCache",
]

# Bumped whenever the stored payload layout changes. A file written by a
# different version is ignored rather than migrated: the surface is cheap to
# rediscover from any running instance, so refusing to read an unknown layout
# is both simpler and safer than guessing at its meaning.
SURFACE_CACHE_VERSION = 1

# Directory name used under the per-user cache root.
_CACHE_SUBDIR = "jsonrpc-surface"


def surface_cache_dir() -> Path:
    """Return the per-user directory holding the cached surfaces.

    Mirrors the location convention already used for the headless session
    workspace (``tools.launcher._session_workspace``): ``%LOCALAPPDATA%`` on
    Windows, ``$HOME/.cache`` elsewhere, with a temp-dir fallback so the cache
    still works in a stripped environment (CI containers, service accounts)
    instead of failing outright.
    """

    local = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("HOME")
        or tempfile.gettempdir()
    )
    base = Path(local)
    if os.name == "nt":
        return base / "S32CT-MCP" / _CACHE_SUBDIR
    return base / ".cache" / "s32ct-mcp" / _CACHE_SUBDIR


class SurfaceCache:
    """Reads and writes one install's cached JSON-RPC surface.

    Stateless apart from the resolved file path, so it is safe to construct per
    use. Every operation is best-effort and never raises.
    """

    __slots__ = ("_path", "_install_key", "_version_label")

    def __init__(
        self,
        *,
        install_path: Optional[Path],
        distribution: str,
        version_label: str = "",
        cache_dir: Optional[Path] = None,
    ) -> None:
        """Bind this cache to one installation.

        ``cache_dir`` is injectable so tests (and anyone who wants the cache
        somewhere specific) never touch the real per-user location.
        """

        self._install_key = self._make_key(install_path, distribution)
        self._version_label = version_label
        directory = cache_dir if cache_dir is not None else surface_cache_dir()
        self._path = directory / f"{self._install_key}.json"

    @staticmethod
    def _make_key(install_path: Optional[Path], distribution: str) -> str:
        """Build a stable, filesystem-safe key for an installation.

        The install path is hashed rather than sanitised into a filename: paths
        are long, contain separators and drive letters, and differ only deep in
        the string (``S32ConfigTools.2026.R1.9`` vs ``...R1.9_260406``), so a
        truncated hash is both collision-safe in practice and keeps the
        filename short. The distribution is kept readable so the directory can
        still be understood at a glance when debugging.
        """

        raw = str(install_path or "<unresolved>")
        digest = hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:16]
        safe_distribution = (distribution or "unknown").replace(os.sep, "_")
        return f"{safe_distribution}-{digest}"

    @property
    def path(self) -> Path:
        """Location of the backing file (may not exist yet)."""

        return self._path

    def load(self) -> list[dict[str, Any]]:
        """Return the cached OpenRPC method objects, or an empty list.

        Returns empty for every "cannot use this" case - no file, unreadable
        file, wrong version, malformed payload - so a corrupt cache behaves
        exactly like a cold start instead of breaking discovery.
        """

        try:
            raw = self._path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            return []

        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            # A truncated file (killed mid-write by an older version, disk full)
            # is not worth keeping around.
            logger.info(
                "Ignoring unreadable S32CT surface cache %s (%s).", self._path, exc
            )
            return []

        if not isinstance(payload, dict):
            return []
        if payload.get("cache_version") != SURFACE_CACHE_VERSION:
            logger.info(
                "Ignoring S32CT surface cache %s written by cache_version=%s "
                "(this build expects %d).",
                self._path, payload.get("cache_version"), SURFACE_CACHE_VERSION,
            )
            return []

        methods = payload.get("methods")
        if not isinstance(methods, list):
            return []
        # Keep only well-formed entries: a method without a usable name cannot
        # become an action anyway, and dropping it here avoids pushing the
        # problem into catalog building.
        return [
            m for m in methods
            if isinstance(m, dict) and isinstance(m.get("name"), str) and m["name"]
        ]

    def store(self, methods: list[dict[str, Any]]) -> bool:
        """Persist *methods* for this install. Returns True when written.

        An empty list is ignored rather than written: "I have not discovered
        anything yet" must not overwrite a good cache with an empty one, which
        would silently un-discover the live surface for the next MCP start.

        The write is atomic (temp file in the same directory, then replace), so
        a crash or a concurrent writer can never leave a half-written file that
        the next load would have to reject.
        """

        if not methods:
            return False

        payload = {
            "cache_version": SURFACE_CACHE_VERSION,
            "install_key": self._install_key,
            "version_label": self._version_label,
            "discovered_at": time.time(),
            "method_count": len(methods),
            "methods": methods,
        }

        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            # Same directory as the target, so os.replace stays on one volume
            # and is therefore atomic.
            fd, tmp_name = tempfile.mkstemp(
                dir=str(self._path.parent),
                prefix=self._path.stem + ".",
                suffix=".tmp",
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, ensure_ascii=False)
                os.replace(tmp_name, self._path)
            except BaseException:
                # Never leave the scratch file behind on any failure path.
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except (OSError, TypeError, ValueError) as exc:
            # A cache we cannot write is a missed optimisation, not an error:
            # discovery still works against a live instance.
            logger.info(
                "Could not persist the S32CT JSON-RPC surface to %s (%s). "
                "Live actions will be discovered from a running instance "
                "instead.",
                self._path, exc,
            )
            return False

        logger.info(
            "Cached %d S32CT JSON-RPC method(s) in %s; they will be listed by "
            "search_actions after an MCP restart, before any instance runs.",
            len(methods), self._path,
        )
        return True

    def clear(self) -> bool:
        """Delete the cached surface. Returns True when a file was removed.

        Used when the surface is known to be wrong for this install, so the
        next discovery starts clean.
        """

        try:
            self._path.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError as exc:
            logger.info(
                "Could not remove the S32CT surface cache %s (%s).",
                self._path, exc,
            )
            return False
