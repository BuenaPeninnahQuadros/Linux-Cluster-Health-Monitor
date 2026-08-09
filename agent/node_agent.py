#!/usr/bin/env python3
"""
agent/node_agent.py — TCP health agent for the Linux Cluster Health Monitor.

Serves structured JSON health reports over TCP using real Linux system
metrics (/proc/loadavg, /proc/meminfo, /proc/uptime, os.statvfs).

Supports failure injection via sentinel files written by inject_failure.sh:
  /tmp/cluster_failure_<node_name>.mode  →  cpu | disk | hang

Usage:
  python3 agent/node_agent.py <port> <node_name> [bind_host]

Environment:
  AGENT_SIMULATE_LATENCY_MS   If set (e.g. 100), adds realistic per-request
                              latency for benchmark comparisons. Not set in
                              normal/production use.
"""

import json
import os
import random
import socket
import sys
import time

# Optional simulated network latency for benchmark mode.
_LATENCY_MS = int(os.environ.get("AGENT_SIMULATE_LATENCY_MS", "0"))

# Failure sentinel file written by inject_failure.sh
_FAILURE_FILE = "/tmp/cluster_failure_{node}.mode"


# ---------------------------------------------------------------------------
# Linux metric readers
# ---------------------------------------------------------------------------

def _num_cpus():
    """Count logical CPUs from /proc/cpuinfo."""
    count = 0
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("processor"):
                    count += 1
    except OSError:
        return 1
    return max(count, 1)


def read_cpu_percent():
    """1-minute load average normalised to CPU count, expressed as 0-100%."""
    try:
        with open("/proc/loadavg") as f:
            load_1m = float(f.read().split()[0])
        return round(min(load_1m / _num_cpus() * 100.0, 100.0), 1)
    except OSError:
        return 0.0


def read_mem_percent():
    """Memory used % from /proc/meminfo (100 - MemAvailable/MemTotal)."""
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, val = line.split(":")
                info[key.strip()] = int(val.strip().split()[0])
        total = info.get("MemTotal", 1)
        available = info.get("MemAvailable", 0)
        return round((1.0 - available / total) * 100.0, 1)
    except OSError:
        return 0.0


def read_disk_percent(path="/"):
    """Disk used % via os.statvfs (same syscall as `df`)."""
    try:
        st = os.statvfs(path)
        total = st.f_frsize * st.f_blocks
        free = st.f_frsize * st.f_bavail
        return round((1.0 - free / total) * 100.0, 1)
    except OSError:
        return 0.0


def read_uptime():
    """System uptime in seconds from /proc/uptime."""
    try:
        with open("/proc/uptime") as f:
            return int(float(f.read().split()[0]))
    except OSError:
        return 0


# ---------------------------------------------------------------------------
# Failure injection
# ---------------------------------------------------------------------------

def _failure_mode(node_name):
    """Return the active failure mode for this node, or None."""
    try:
        with open(_FAILURE_FILE.format(node=node_name)) as f:
            return f.read().strip() or None
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Health report
# ---------------------------------------------------------------------------

def build_health_report(node_name):
    """
    Build a health report dict, applying any injected failure mode.

    Failure modes:
      cpu  — reports cpu=95.0 (above any reasonable threshold)
      disk — reports disk=95.0
      hang — sleeps indefinitely, causing the monitor to timeout
    """
    mode = _failure_mode(node_name)

    if mode == "hang":
        # Block until the connection is dropped, causing TIMEOUT on the monitor.
        time.sleep(9999)

    if _LATENCY_MS > 0:
        # Simulate realistic network/processing delay for benchmark comparisons.
        time.sleep(random.uniform(_LATENCY_MS * 0.8, _LATENCY_MS * 1.2) / 1000.0)

    cpu    = 95.0 if mode == "cpu"  else read_cpu_percent()
    memory = read_mem_percent()
    disk   = 95.0 if mode == "disk" else read_disk_percent()
    uptime = read_uptime()

    return {
        "node":   node_name,
        "cpu":    cpu,
        "memory": memory,
        "disk":   disk,
        "uptime": uptime,
        "status": "healthy",
    }


# ---------------------------------------------------------------------------
# TCP server
# ---------------------------------------------------------------------------

def run_agent(host, port, node_name):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((host, port))
    server.listen(16)
    print(f"[{node_name}] listening on {host}:{port}", flush=True)

    try:
        while True:
            conn, _ = server.accept()
            with conn:
                try:
                    request = conn.recv(1024).decode().strip()
                except OSError:
                    continue

                if request == "HEALTHCHECK":
                    report = build_health_report(node_name)
                    conn.sendall(json.dumps(report).encode())
                else:
                    conn.sendall(b'{"error": "unknown command"}')
    except KeyboardInterrupt:
        print(f"\n[{node_name}] shutting down", flush=True)
    finally:
        server.close()


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: node_agent.py <port> <node_name> [bind_host]")
        sys.exit(1)
    _port      = int(sys.argv[1])
    _node_name = sys.argv[2]
    _host      = sys.argv[3] if len(sys.argv) > 3 else "0.0.0.0"
    run_agent(_host, _port, _node_name)
