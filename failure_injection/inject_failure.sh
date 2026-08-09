#!/usr/bin/env bash
#
# failure_injection/inject_failure.sh — Inject failure modes into node agents.
#
# Failure modes are communicated to agents via a sentinel file that the agent
# reads on each HEALTHCHECK request. This means the injection is immediate and
# the monitor diagnoses the *actual* resulting behavior — not a faked result.
#
# Usage:
#   ./failure_injection/inject_failure.sh <node-name> <mode>
#
#   Modes:
#     cpu    — agent reports cpu=95% → monitor classifies DEGRADED / CPU_THRESHOLD_EXCEEDED
#     disk   — agent reports disk=95% → monitor classifies DEGRADED / DISK_THRESHOLD_EXCEEDED
#     hang   — agent sleeps indefinitely → monitor classifies TIMEOUT / RESPONSE_TIMEOUT
#     kill   — terminates the agent process → monitor classifies UNREACHABLE / CONNECTION_REFUSED
#     reset  — clears any injected failure mode (restores normal operation)
#
# Examples:
#   ./failure_injection/inject_failure.sh node-a cpu
#   ./failure_injection/inject_failure.sh node-b hang
#   ./failure_injection/inject_failure.sh node-c kill
#   ./failure_injection/inject_failure.sh node-a reset

set -euo pipefail

NODE="${1:-}"
MODE="${2:-}"

if [[ -z "$NODE" || -z "$MODE" ]]; then
  echo "Usage: $0 <node-name> <cpu|disk|hang|kill|reset>"
  exit 1
fi

FAILURE_FILE="/tmp/cluster_failure_${NODE}.mode"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
CONFIG="$PROJECT_ROOT/monitor/config.yaml"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

get_port_for_node() {
  # Parse port for the given node name from config.yaml.
  # Simple grep/awk — no external YAML parser needed.
  local node="$1"
  awk -v name="$node" '
    /name:/ { found = ($NF == name) }
    found && /port:/ { print $NF; exit }
  ' "$CONFIG" 2>/dev/null
}

find_pid_on_port() {
  local port="$1"
  # Try lsof first (macOS + Linux), fall back to fuser (Linux)
  if command -v lsof &>/dev/null; then
    lsof -ti "tcp:$port" 2>/dev/null | head -1
  elif command -v fuser &>/dev/null; then
    fuser "$port/tcp" 2>/dev/null | awk '{print $1}'
  fi
}

# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

case "$MODE" in

  cpu|disk|hang)
    echo "$MODE" > "$FAILURE_FILE"
    echo "[inject] $NODE → failure mode '$MODE' activated"
    echo "         (run 'python3 monitor/cluster_monitor.py' to observe)"
    ;;

  kill)
    PORT=$(get_port_for_node "$NODE")
    if [[ -z "$PORT" ]]; then
      echo "Error: could not find port for '$NODE' in $CONFIG" >&2
      exit 1
    fi
    PID=$(find_pid_on_port "$PORT")
    if [[ -z "$PID" ]]; then
      echo "[inject] $NODE — no process found listening on port $PORT"
    else
      kill "$PID" 2>/dev/null && echo "[inject] $NODE → killed (PID $PID, port $PORT)" \
        || echo "[inject] $NODE — kill failed for PID $PID"
    fi
    # Also clear any lingering failure file
    rm -f "$FAILURE_FILE"
    ;;

  reset)
    rm -f "$FAILURE_FILE"
    echo "[inject] $NODE → failure mode cleared (restored to normal)"
    ;;

  *)
    echo "Unknown mode: '$MODE'. Valid modes: cpu, disk, hang, kill, reset" >&2
    exit 1
    ;;

esac
