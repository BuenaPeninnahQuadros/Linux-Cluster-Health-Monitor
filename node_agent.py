#!/usr/bin/env python3
"""
node_agent.py — Simulated cluster node health agent.

Runs a TCP socket server on a given port. Each "node" in the cluster
runs one of these. When it receives a connection, it reads real system
health from /proc (no external libs needed) and replies with a JSON
health report.

This demonstrates:
- TCP socket programming (server side): bind, listen, accept, recv, send
- Reading OS-level metrics directly from /proc (Linux fundamentals)
- Basic protocol design: request/response over a socket, JSON payload
"""

import socket
import json
import sys
import time
import random


def read_cpu_load():
    """CPU load average from /proc/loadavg (1, 5, 15 min averages)."""
    with open("/proc/loadavg") as f:
        parts = f.read().split()
    return {"load_1m": float(parts[0]), "load_5m": float(parts[1]), "load_15m": float(parts[2])}


def read_mem_usage():
    """Memory usage from /proc/meminfo."""
    meminfo = {}
    with open("/proc/meminfo") as f:
        for line in f:
            key, val = line.split(":")
            meminfo[key.strip()] = int(val.strip().split()[0])  # kB
    total = meminfo.get("MemTotal", 1)
    available = meminfo.get("MemAvailable", 0)
    used_pct = round((1 - available / total) * 100, 1)
    return {"mem_total_kb": total, "mem_available_kb": available, "mem_used_pct": used_pct}


def read_disk_usage(path="/"):
    """Disk usage via os.statvfs (wraps the statvfs syscall)."""
    import os
    st = os.statvfs(path)
    total = st.f_frsize * st.f_blocks
    free = st.f_frsize * st.f_bavail
    used_pct = round((1 - free / total) * 100, 1)
    return {"disk_total_bytes": total, "disk_free_bytes": free, "disk_used_pct": used_pct}


def build_health_report(node_name):
    return {
        "node": node_name,
        "timestamp": time.time(),
        "status": "UP",
        "cpu": read_cpu_load(),
        "memory": read_mem_usage(),
        "disk": read_disk_usage(),
    }


def run_agent(host, port, node_name):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((host, port))
    server.listen(5)
    print(f"[{node_name}] agent listening on {host}:{port}")

    try:
        while True:
            conn, addr = server.accept()
            with conn:
                request = conn.recv(1024).decode().strip()
                if request == "HEALTHCHECK":
                    # Simulate realistic network/processing latency (e.g. a
                    # real node over a real network, not instant localhost).
                    # Without this, sequential vs concurrent timing on
                    # localhost is misleading -- nothing to wait for means
                    # nothing for concurrency to overlap.
                    time.sleep(random.uniform(0.08, 0.15))
                    report = build_health_report(node_name)
                    conn.sendall(json.dumps(report).encode())
                else:
                    conn.sendall(b'{"error": "unknown command"}')
    except KeyboardInterrupt:
        print(f"\n[{node_name}] shutting down")
    finally:
        server.close()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: node_agent.py <port> <node_name>")
        sys.exit(1)
    port = int(sys.argv[1])
    node_name = sys.argv[2]
    run_agent("127.0.0.1", port, node_name)
