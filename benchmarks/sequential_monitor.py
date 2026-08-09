#!/usr/bin/env python3
"""
benchmarks/sequential_monitor.py — baseline: check every node one at a time.

This is the control group. Its only job is to establish an honest, measured
cost of not using concurrency, so the concurrent versions have something
real to compare against.
"""

import os
import sys
import time

# Import common.py from the project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import query_node


def run(n=10):
    nodes = [("127.0.0.1", 9000 + i, f"node-{i}") for i in range(1, n + 1)]

    start   = time.perf_counter()
    results = []
    for host, port, name in nodes:
        result = query_node(host, port)
        results.append((name, result["ok"]))
    elapsed = time.perf_counter() - start

    ok_count = sum(1 for _, ok in results if ok)
    print(f"[sequential] {n} nodes, {ok_count}/{n} healthy, elapsed={elapsed:.3f}s")
    return elapsed, len(results)


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    run(n)
