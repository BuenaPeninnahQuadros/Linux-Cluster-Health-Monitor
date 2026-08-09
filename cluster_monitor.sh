#!/usr/bin/env bash
#
# cluster_monitor.sh — polls each node_agent.py "node" over TCP and
# performs root-cause style diagnosis when a node is unhealthy.
#
# Demonstrates:
#   - TCP client interaction from the shell (/dev/tcp, no extra tools needed)
#   - Distinguishing failure modes: port closed vs connection refused vs
#     high resource usage vs timeout (this is the "root cause" bullet)
#   - ss/netstat for checking what's actually listening on the host
#   - Basic log rotation / structured logging
#
# Usage: ./cluster_monitor.sh
# Config: edit the NODES array below (host:port:name)

set -uo pipefail

NODES=(
  "127.0.0.1:9001:node-a"
  "127.0.0.1:9002:node-b"
  "127.0.0.1:9003:node-c"
)

LOG_FILE="./cluster_monitor.log"
CPU_THRESHOLD=2.0     # load_1m above this = flagged
MEM_THRESHOLD=90.0    # percent
DISK_THRESHOLD=90.0   # percent
TIMEOUT_SECS=2

log() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') | $1" | tee -a "$LOG_FILE"
}

check_port_listening() {
  local host="$1" port="$2"

  # Prefer ss (modern replacement for netstat) if available
  if command -v ss &>/dev/null; then
    ss -tln "sport = :$port" 2>/dev/null | grep -q ":$port" && return 0
    return 1
  fi

  # Fall back to netstat
  if command -v netstat &>/dev/null; then
    netstat -tln 2>/dev/null | grep -q ":$port .*LISTEN" && return 0
    return 1
  fi

  # Last resort: parse /proc/net/tcp directly (what ss/netstat read anyway).
  # Local port is stored as hex after the colon in the "local_address" field.
  # State 0A = TCP_LISTEN. See: man 5 proc, tcp_states.h
  local hex_port
  hex_port=$(printf '%04X' "$port")
  awk -v p=":$hex_port" '$2 ~ p && $4 == "0A" {found=1} END{exit !found}' /proc/net/tcp
}

query_node() {
  local host="$1" port="$2" name="$3"

  if ! check_port_listening "$host" "$port"; then
    log "ROOT CAUSE [$name]: port $port not listening locally — service likely not started"
    return 1
  fi

  # Use bash's built-in /dev/tcp for a raw TCP connection (no python/curl needed)
  local response
  response=$(timeout "$TIMEOUT_SECS" bash -c "
    exec 3<>/dev/tcp/$host/$port
    echo 'HEALTHCHECK' >&3
    cat <&3
  " 2>/dev/null)

  if [[ -z "$response" ]]; then
    log "ROOT CAUSE [$name]: connection timed out after ${TIMEOUT_SECS}s — port open but agent unresponsive (possible hang/overload)"
    return 1
  fi

  echo "$response"
  return 0
}

diagnose_report() {
  local name="$1" json="$2"

  local load_1m mem_pct disk_pct
  load_1m=$(echo "$json" | grep -oE '"load_1m": [0-9.]+' | grep -oE '[0-9.]+$')
  mem_pct=$(echo "$json" | grep -oE '"mem_used_pct": [0-9.]+' | grep -oE '[0-9.]+$')
  disk_pct=$(echo "$json" | grep -oE '"disk_used_pct": [0-9.]+' | grep -oE '[0-9.]+$')

  local healthy=true

  if (( $(echo "$load_1m > $CPU_THRESHOLD" | bc -l 2>/dev/null || echo 0) )); then
    log "ALERT [$name]: CPU load $load_1m exceeds threshold $CPU_THRESHOLD"
    healthy=false
  fi
  if (( $(echo "$mem_pct > $MEM_THRESHOLD" | bc -l 2>/dev/null || echo 0) )); then
    log "ALERT [$name]: Memory usage ${mem_pct}% exceeds threshold ${MEM_THRESHOLD}%"
    healthy=false
  fi
  if (( $(echo "$disk_pct > $DISK_THRESHOLD" | bc -l 2>/dev/null || echo 0) )); then
    log "ALERT [$name]: Disk usage ${disk_pct}% exceeds threshold ${DISK_THRESHOLD}%"
    healthy=false
  fi

  if $healthy; then
    log "OK [$name]: load=$load_1m mem=${mem_pct}% disk=${disk_pct}%"
  fi
}

main() {
  log "=== cluster health sweep starting (${#NODES[@]} nodes) ==="
  for entry in "${NODES[@]}"; do
    IFS=':' read -r host port name <<< "$entry"
    result=$(query_node "$host" "$port" "$name")
    if [[ $? -eq 0 && -n "$result" ]]; then
      diagnose_report "$name" "$result"
    fi
  done
  log "=== sweep complete ==="
}

main
