#!/usr/bin/env python3
"""
sequential_monitor.py — baseline: checks every node one at a time.

This is the control group. Its only job is to establish a real, measured
cost of not using concurrency, so the concurrent versions have something
honest to compare against.
"""
import sys
import time
from common import query_node


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    nodes = [("127.0.0.1", 9000 + i, f"node-{i}") for i in range(1, n + 1)]

    start = time.perf_counter()
    results = []
    for host, port, name in nodes:
        result = query_node(host, port)
        results.append((name, result["ok"]))
    elapsed = time.perf_counter() - start

    ok_count = sum(1 for _, ok in results if ok)
    print(f"[sequential] {n} nodes checked in {elapsed:.3f}s "
          f"({ok_count}/{n} healthy)")
    return elapsed


if __name__ == "__main__":
    main()
