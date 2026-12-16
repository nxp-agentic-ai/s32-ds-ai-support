"""S32Trace headless capture control: start/stop/decode a trace using the
native tc2.config / tmc.probe / tc2.decoder binaries shipped with S32DS.

Ground truth (verified on this host against S32DS.3.6.10):
  tc2.config.exe -c <xml_config_file>   -> configures/arms trace generators
                                             on the Layerscape2 target via GTA/CCS
  tc2.config.exe -d                     -> disables all trace generators
  tmc.probe.armv8.exe -c <xml> -o <out> -> reads the trace from the target and
                                             writes the raw capture buffer
  tc2.decoder.exe -i <in> -o <out> -t <tc2_xml> -> decodes a raw capture into
                                             the Trace-view CSV consumed by
                                             analysis.load_trace

These binaries live under:
  <install>/eclipse/plugins/com.nxp.s32ds.sa.native.<os>.<arch>_*/target/bin/
"""
from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from typing import Any


_NATIVE_PLUGIN_GLOB = "com.nxp.s32ds.sa.native.*"
_NATIVE_BIN_SUBDIR = "target/bin"

_CAPTURE_TIMEOUT_S = 60.0


class CaptureError(RuntimeError):
    """Raised when a capture control step fails."""


def _exe(name: str, *, windows: bool) -> str:
    return name + (".exe" if windows else "")


def find_native_bin_dir(installation_path: str, *, windows: bool) -> Path:
    """Locate the native trace-tools bin directory inside an S32DS install."""
    root = Path(installation_path)
    plugins_dir = root / "eclipse" / "plugins"
    if not plugins_dir.exists():
        raise CaptureError(f"Eclipse plugins directory not found: {plugins_dir}")
    matches = sorted(plugins_dir.glob(_NATIVE_PLUGIN_GLOB))
    if not matches:
        raise CaptureError(
            f"No native trace-tools plugin matching '{_NATIVE_PLUGIN_GLOB}' found under {plugins_dir}"
        )
    bin_dir = matches[-1] / _NATIVE_BIN_SUBDIR
    if not bin_dir.exists():
        raise CaptureError(f"Native trace-tools bin directory not found: {bin_dir}")
    return bin_dir


def _tool_path(installation_path: str, tool: str, *, windows: bool) -> Path:
    bin_dir = find_native_bin_dir(installation_path, windows=windows)
    path = bin_dir / _exe(tool, windows=windows)
    if not path.exists():
        raise CaptureError(f"Required trace tool not found: {path}")
    return path


def _run(cmd: list[str], *, timeout_s: float = _CAPTURE_TIMEOUT_S) -> dict[str, Any]:
    """Run one native trace-tool invocation and capture stdout/stderr/exit code.

    Blocking; callers in async handlers must wrap with asyncio.to_thread.
    """
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        return {
            "command": " ".join(cmd),
            "exit_code": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "success": proc.returncode == 0,
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "command": " ".join(cmd),
            "exit_code": None,
            "stdout": (exc.stdout or ""),
            "stderr": (exc.stderr or "") + f"\nTimed out after {timeout_s}s.",
            "success": False,
        }
    except OSError as exc:
        return {
            "command": " ".join(cmd),
            "exit_code": None,
            "stdout": "",
            "stderr": str(exc),
            "success": False,
        }


async def _run_async(cmd: list[str], *, timeout_s: float = _CAPTURE_TIMEOUT_S) -> dict[str, Any]:
    return await asyncio.to_thread(_run, cmd, timeout_s=timeout_s)


# ---------------------------------------------------------------------------
# Public capture-control API
# ---------------------------------------------------------------------------

async def start_capture(
    installation_path: str,
    config_path: str,
    *,
    windows: bool,
    timeout_s: float = _CAPTURE_TIMEOUT_S,
) -> dict[str, Any]:
    """Arm/start a trace capture using tc2.config -c <config_path>.

    This configures the trace generators, funnels, and sinks described in
    config_path on the live target (via the Target Access block's GTA/CCS
    connection) and starts collection for any core with
    'Start Trace On Launch' enabled. Mirrors what the S32Trace GUI's
    "Start Trace" button does.
    """
    cfg = Path(config_path)
    if not cfg.is_file():
        raise CaptureError(f"Config file not found: {config_path}")
    tool = _tool_path(installation_path, "tc2.config", windows=windows)
    result = await _run_async([str(tool), "-c", str(cfg)], timeout_s=timeout_s)
    result["config_path"] = str(cfg)
    result["action"] = "start_capture"
    return result


async def stop_capture(
    installation_path: str,
    *,
    windows: bool,
    timeout_s: float = _CAPTURE_TIMEOUT_S,
) -> dict[str, Any]:
    """Disable all trace generators using tc2.config -d.

    Mirrors what the S32Trace GUI's "Stop Trace" button does. Idempotent:
    calling this when no capture is active is harmless.
    """
    tool = _tool_path(installation_path, "tc2.config", windows=windows)
    result = await _run_async([str(tool), "-d"], timeout_s=timeout_s)
    result["action"] = "stop_capture"
    return result


async def probe_capture(
    installation_path: str,
    config_path: str,
    output_file: str,
    *,
    windows: bool,
    timeout_s: float = _CAPTURE_TIMEOUT_S,
) -> dict[str, Any]:
    """Read the raw trace buffer off the target using tmc.probe.armv8 -c <cfg> -o <out>.

    Must be called after start_capture (and, typically, after the program
    under test has run to completion or hit a breakpoint via mcp_s32debugger)
    and before stop_capture, matching the GUI's upload/collect step.
    Writes the raw (undecoded) capture to output_file.
    """
    cfg = Path(config_path)
    if not cfg.is_file():
        raise CaptureError(f"Config file not found: {config_path}")
    out = Path(output_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    tool = _tool_path(installation_path, "tmc.probe.armv8", windows=windows)
    result = await _run_async(
        [str(tool), "-c", str(cfg), "-o", str(out)],
        timeout_s=timeout_s,
    )
    result["config_path"] = str(cfg)
    result["output_file"] = str(out)
    result["action"] = "probe_capture"
    return result


async def decode_capture(
    installation_path: str,
    input_file: str,
    output_file: str,
    tc2_xml: str,
    *,
    windows: bool,
    timeout_s: float = _CAPTURE_TIMEOUT_S,
) -> dict[str, Any]:
    """Decode a raw capture into the Trace-view CSV using tc2.decoder.

    tc2.decoder -i <input_file> -o <output_file> -t <tc2_xml>

    input_file:  raw capture produced by probe_capture.
    output_file: destination CSV path. Callers should place this at
                 '<Results Output Folder>/<name>/<name>.csv' so it lines up
                 with the layout analysis.load_trace expects.
    tc2_xml:     the same platform configuration XML used for start_capture
                 (the '-t' / '--tc2-xml' option of tc2.decoder.exe).
    """
    inp = Path(input_file)
    if not inp.is_file():
        raise CaptureError(f"Raw capture input file not found: {input_file}")
    tc2 = Path(tc2_xml)
    if not tc2.is_file():
        raise CaptureError(f"TC2 platform configuration file not found: {tc2_xml}")
    out = Path(output_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    tool = _tool_path(installation_path, "tc2.decoder", windows=windows)
    result = await _run_async(
        [str(tool), "-i", str(inp), "-o", str(out), "-t", str(tc2)],
        timeout_s=timeout_s,
    )
    result["input_file"] = str(inp)
    result["output_file"] = str(out)
    result["tc2_xml"] = str(tc2)
    result["action"] = "decode_capture"
    result["decoded_csv_exists"] = out.exists()
    return result



