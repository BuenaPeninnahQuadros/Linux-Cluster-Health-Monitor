#!/usr/bin/env python3
"""
spawn_nodes.py — starts N node_agent.py processes on ports 9001..9000+N.

Used purely to generate a larger simulated cluster for benchmarking the
sequential vs concurrent monitors. Prints the PIDs so they can be killed
afterward.
"""
import subprocess
import sys
import time

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    procs = []
    for i in range(1, n + 1):
        port = 9000 + i
        p = subprocess.Popen(
            ["python3", "node_agent.py", str(port), f"node-{i}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        procs.append(p.pid)
    time.sleep(1.5)  # let all agents finish binding
    print(" ".join(str(pid) for pid in procs))

if __name__ == "__main__":
    main()
