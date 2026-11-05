#!/usr/bin/env bash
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

# ============================================================
#  run-mcp.sh - Wrapper to run a python -m module with args
#  inside the project's virtual environment.
#
#  Usage:
#      bash run-mcp.sh <module> [args...]
#
#  Examples:
#      bash run-mcp.sh nxp.mcp.gateway configs/gateway.stdio.yaml
#      bash run-mcp.sh nxp.mcp.gateway configs/gateway.http.yaml
#      bash run-mcp.sh nxp.mcp.s32debugger configs/s32debugger.standalone.yaml
#
#  The gateway (nxp.mcp.gateway) and the knowledge server
#  (nxp.mcp.knowledge) are released from mcp-core. When they are
#  not installed, any tool server can still be started standalone
#  with its configs/<tool>.standalone.yaml file.
# ============================================================

set -euo pipefail

# --- Resolve script directory (works no matter where it's called from) ---
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONUTF8=1

# --- Validate arguments ---
if [ $# -eq 0 ]; then
    echo "[run-mcp] ERROR: missing module name."
    echo "Usage: $(basename "$0") <module> [args...]"
    echo "Example: $(basename "$0") nxp.mcp.gateway configs/gateway.stdio.yaml"
    exit 1
fi
MODULE="$1"

# --- Move into project root ---
cd "$SCRIPT_DIR" || {
    echo "[run-mcp] ERROR: cannot cd to \"$SCRIPT_DIR\""
    exit 1
}

# --- Activate virtual environment (only if it exists) ---
if [ -f "$SCRIPT_DIR/.venv/bin/activate" ]; then
    # shellcheck source=/dev/null
    source "$SCRIPT_DIR/.venv/bin/activate"
else
    echo "[run-mcp] INFO: no venv found at \"$SCRIPT_DIR/.venv\", using system Python" >&2
fi

# --- Verify python is available on PATH ---
if ! command -v python >/dev/null 2>&1; then
    echo "[run-mcp] ERROR: 'python' not found on PATH. Install Python or create a .venv at \"$SCRIPT_DIR/.venv\"."
    exit 1
fi

# --- Verify the requested module is installed ---
if ! python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec(sys.argv[1]) else 1)" "$MODULE" >/dev/null 2>&1; then
    case "$MODULE" in
        nxp.mcp.gateway|nxp.mcp.knowledge)
            {
                echo "[run-mcp] ERROR: module '$MODULE' is not installed."
                echo "It is released from mcp-core (https://github.com/nxp-agentic-ai/mcp-core), which is not installed in this environment."
                echo "Pull 'gateway' / 'knowledge' package, or start a single tool server standalone instead:"
                echo "    $(basename "$0") nxp.mcp.<tool> configs/<tool>.standalone.yaml"
                echo "    for example: $(basename "$0") nxp.mcp.s32debugger configs/s32debugger.standalone.yaml"
                echo "Available standalone configs:"
                for cfg in "$SCRIPT_DIR"/configs/*.standalone.yaml; do
                    [ -e "$cfg" ] || continue
                    name="$(basename "$cfg")"
                    [ "$name" = "knowledge.standalone.yaml" ] && continue
                    echo "    configs/$name"
                done
            } >&2
            ;;
        *)
            {
                echo "[run-mcp] ERROR: module '$MODULE' is not installed in this environment."
                echo "Pull the matching package."
            } >&2
            ;;
    esac
    exit 1
fi

# --- Run python with all passed arguments ---
python -m "$@"
