#!/usr/bin/env python3
"""
benchmarks/spawn_nodes.py — start N node_agent processes for benchmark runs.

Spawns agents from agent/node_agent.py on ports 9001..9000+N with
simulated per-request latency (AGENT_SIMULATE_LATENCY_MS=100) so that
sequential vs concurrent timing comparisons are meaningful.

Prints PIDs to stdout so the caller can kill them afterward.
"""

import os
import subprocess
import sys
import time

_ROOT       = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_AGENT_PATH = os.path.join(_ROOT, "agent", "node_agent.py")


def spawn(n=10):
    env = {**os.environ, "AGENT_SIMULATE_LATENCY_MS": "100"}
    procs = []
    for i in range(1, n + 1):
        port = 9000 + i
        p = subprocess.Popen(
            [sys.executable, _AGENT_PATH, str(port), f"node-{i}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        procs.append(p)
    time.sleep(1.5)   # let agents finish binding
    return procs


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    procs = spawn(n)
    print(" ".join(str(p.pid) for p in procs))


if __name__ == "__main__":
    main()
