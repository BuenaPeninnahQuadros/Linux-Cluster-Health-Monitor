#!/usr/bin/env python3
"""
monitor/cluster_monitor.py — Cluster health monitor with root-cause classification.

Connects to each configured node agent over TCP, evaluates metrics against
configurable thresholds, and classifies each node into an explicit health
state: HEALTHY, DEGRADED, UNREACHABLE, or TIMEOUT.

The key distinction this monitor makes:
  connection refused  ≠  timeout  ≠  resource exhaustion

Each produces a different state and root-cause code so failures are
diagnosable rather than reported as a generic "node down."

Usage:
  python3 monitor/cluster_monitor.py                  # single sweep
  python3 monitor/cluster_monitor.py --watch 5        # repeat every 5 s
  python3 monitor/cluster_monitor.py --config path/to/config.yaml
"""

import json
import os
import socket
import sys
import threading
import time

# Allow importing logger.py from the same directory regardless of cwd.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from logger import StructuredLogger

# ---------------------------------------------------------------------------
# Health state constants
# ---------------------------------------------------------------------------
HEALTHY     = "HEALTHY"
DEGRADED    = "DEGRADED"
UNREACHABLE = "UNREACHABLE"
TIMEOUT     = "TIMEOUT"

# Root cause codes
CAUSE_NONE               = "-"
CAUSE_CONNECTION_REFUSED = "CONNECTION_REFUSED"
CAUSE_RESPONSE_TIMEOUT   = "RESPONSE_TIMEOUT"
CAUSE_MALFORMED_RESPONSE = "MALFORMED_RESPONSE"
CAUSE_CPU_THRESHOLD      = "CPU_THRESHOLD_EXCEEDED"
CAUSE_MEMORY_THRESHOLD   = "MEMORY_THRESHOLD_EXCEEDED"
CAUSE_DISK_THRESHOLD     = "DISK_THRESHOLD_EXCEEDED"


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def load_config(path):
    """Load YAML config; fall back to searching relative to monitor/ dir."""
    candidates = [path, os.path.join(_HERE, path), os.path.join(_HERE, "config.yaml")]
    for p in candidates:
        if os.path.exists(p):
            try:
                import yaml
            except ImportError:
                print("Error: PyYAML required. Run: pip install pyyaml", file=sys.stderr)
                sys.exit(1)
            with open(p) as f:
                return yaml.safe_load(f)
    print(f"Error: config file not found: {path}", file=sys.stderr)
    sys.exit(1)


# ---------------------------------------------------------------------------
# Node health check
# ---------------------------------------------------------------------------

def check_node(host, port, node_name, thresholds, timeout_s):
    """
    Open a TCP connection to the node agent, send HEALTHCHECK, and classify
    the response into a health state with a root cause.

    Returns a dict:
      node, state, cause, latency_ms, cpu, memory, disk
    """
    start = time.perf_counter()

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout_s)
        s.connect((host, port))
        s.sendall(b"HEALTHCHECK")
        raw = s.recv(4096).decode()
        s.close()

    except ConnectionRefusedError:
        ms = _ms(start)
        return _result(node_name, UNREACHABLE, CAUSE_CONNECTION_REFUSED, ms)

    except socket.timeout:
        ms = _ms(start)
        return _result(node_name, TIMEOUT, CAUSE_RESPONSE_TIMEOUT, ms)

    except OSError:
        ms = _ms(start)
        return _result(node_name, UNREACHABLE, CAUSE_CONNECTION_REFUSED, ms)

    ms = _ms(start)

    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return _result(node_name, UNREACHABLE, CAUSE_MALFORMED_RESPONSE, ms)

    cpu    = data.get("cpu")
    memory = data.get("memory")
    disk   = data.get("disk")

    # Evaluate thresholds — first exceeded metric wins.
    if cpu    is not None and cpu    > thresholds["cpu"]:
        return _result(node_name, DEGRADED, CAUSE_CPU_THRESHOLD,    ms, cpu, memory, disk)
    if memory is not None and memory > thresholds["memory"]:
        return _result(node_name, DEGRADED, CAUSE_MEMORY_THRESHOLD, ms, cpu, memory, disk)
    if disk   is not None and disk   > thresholds["disk"]:
        return _result(node_name, DEGRADED, CAUSE_DISK_THRESHOLD,   ms, cpu, memory, disk)

    return _result(node_name, HEALTHY, CAUSE_NONE, ms, cpu, memory, disk)


def _ms(start):
    return (time.perf_counter() - start) * 1000.0


def _result(node, state, cause, latency_ms, cpu=None, memory=None, disk=None):
    return {
        "node":       node,
        "state":      state,
        "cause":      cause,
        "latency_ms": latency_ms,
        "cpu":        cpu,
        "memory":     memory,
        "disk":       disk,
    }


# ---------------------------------------------------------------------------
# Sweep (bounded concurrent)
# ---------------------------------------------------------------------------

def sweep(nodes, thresholds, timeout_s, max_concurrency, logger):
    """
    Check all nodes concurrently, bounded by a semaphore to avoid overwhelming
    the monitor's own sockets or the target nodes.
    """
    results = []
    lock      = threading.Lock()
    semaphore = threading.Semaphore(max_concurrency)

    def worker(node):
        with semaphore:
            r = check_node(
                node["host"], node["port"], node["name"],
                thresholds, timeout_s,
            )
        with lock:
            results.append(r)
        logger.log(
            node       = r["node"],
            state      = r["state"],
            cause      = r["cause"],
            latency_ms = r["latency_ms"],
            cpu        = r["cpu"],
            memory     = r["memory"],
            disk       = r["disk"],
        )

    threads = [threading.Thread(target=worker, args=(n,), daemon=True) for n in nodes]
    for t in threads: t.start()
    for t in threads: t.join()

    return results


# ---------------------------------------------------------------------------
# CLI output
# ---------------------------------------------------------------------------

def _fmt(v):
    return f"{v:.0f}%" if v is not None else "--"


def print_table(results):
    results = sorted(results, key=lambda r: r["node"])
    print()
    print("CLUSTER STATUS")
    print("─" * 66)
    print(f"{'NODE':<14} {'STATUS':<14} {'CPU':>6} {'MEM':>6} {'DISK':>6}  CAUSE")
    print("─" * 66)
    for r in results:
        print(
            f"{r['node']:<14} {r['state']:<14} "
            f"{_fmt(r['cpu']):>6} {_fmt(r['memory']):>6} {_fmt(r['disk']):>6}  "
            f"{r['cause']}"
        )
    print("─" * 66)
    counts = {s: sum(1 for r in results if r["state"] == s)
              for s in [HEALTHY, DEGRADED, UNREACHABLE, TIMEOUT]}
    print(
        f"Healthy: {counts[HEALTHY]}  Degraded: {counts[DEGRADED]}  "
        f"Unreachable: {counts[UNREACHABLE]}  Timeout: {counts[TIMEOUT]}"
    )
    print()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    config_path    = "monitor/config.yaml"
    watch_interval = None

    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == "--watch" and i + 1 < len(args):
            watch_interval = int(args[i + 1])
            i += 2
        elif args[i] == "--config" and i + 1 < len(args):
            config_path = args[i + 1]
            i += 2
        else:
            i += 1

    cfg        = load_config(config_path)
    nodes      = cfg["nodes"]
    thresholds = cfg["thresholds"]
    mcfg       = cfg.get("monitor", {})
    timeout_s  = mcfg.get("timeout_ms", 500) / 1000.0
    max_conc   = mcfg.get("max_concurrency", 5)
    log_path   = mcfg.get("log_path", "monitor.log")

    logger = StructuredLogger(log_path)

    if watch_interval:
        try:
            while True:
                results = sweep(nodes, thresholds, timeout_s, max_conc, logger)
                print_table(results)
                time.sleep(watch_interval)
        except KeyboardInterrupt:
            print("\nMonitor stopped.")
    else:
        results = sweep(nodes, thresholds, timeout_s, max_conc, logger)
        print_table(results)


if __name__ == "__main__":
    main()
