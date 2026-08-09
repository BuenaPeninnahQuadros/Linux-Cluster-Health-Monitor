#!/usr/bin/env python3
"""
benchmarks/run_benchmark.py — Run the full benchmark suite and print results.

Spawns N node agents, runs all four monitoring modes, prints a comparison
table, then cleans up. Output is also saved to results/benchmark.txt.

Usage:
  python3 benchmarks/run_benchmark.py [num_nodes]   (default: 20)
"""

import os
import signal
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "benchmarks"))

from benchmarks.spawn_nodes       import spawn
from benchmarks.sequential_monitor import run as run_sequential
from benchmarks.concurrent_monitor  import run as run_concurrent


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20

    print(f"\nSpawning {n} node agents...")
    procs = spawn(n)
    print(f"Agents running on ports 9001–{9000 + n}. Starting benchmark...\n")

    rows = []
    try:
        # 1. Sequential baseline
        elapsed, count = run_sequential(n)
        rows.append(("Sequential",       elapsed, count, n, "—"))

        # 2. Naive concurrent (race condition expected)
        elapsed, count = run_concurrent(n, "naive")
        rows.append(("Naive concurrent", elapsed, count, n, "—"))

        # 3. Locked concurrent
        elapsed, count = run_concurrent(n, "locked")
        rows.append(("Locked (mutex)",   elapsed, count, n, "—"))

        # 4. Bounded concurrent (semaphore=5)
        elapsed, count = run_concurrent(n, "bounded", 5)
        rows.append(("Bounded (sem=5)",  elapsed, count, n, "5"))

    finally:
        # Kill all spawned agents
        for p in procs:
            try:
                p.terminate()
            except OSError:
                pass
        print()

    # -----------------------------------------------------------------------
    # Summary table
    # -----------------------------------------------------------------------
    header = f"\n{'─' * 70}\n{n}-node benchmark results\n{'─' * 70}"
    line   = f"{'Mode':<22} {'Time':>8}  {'Results':>10}  {'Concurrency':>11}"
    sep    = f"{'─' * 22}  {'─' * 8}  {'─' * 10}  {'─' * 11}"

    output_lines = [header, line, sep]
    for mode, elapsed, count, total, conc in rows:
        results_str = f"{count}/{total}"
        if count != total:
            results_str += " ⚠ DATA LOSS"
        output_lines.append(
            f"{mode:<22} {elapsed:>7.3f}s  {results_str:>10}  {conc:>11}"
        )
    output_lines.append("─" * 70)
    output_lines.append("")
    output_lines.append("Story: Sequential → bottleneck → parallel → race condition →")
    output_lines.append("       Lock fixes correctness → unbounded unsafe → Semaphore bounds it")
    output_lines.append("")

    table = "\n".join(output_lines)
    print(table)

    # Save to results/benchmark.txt
    results_dir = os.path.join(_ROOT, "results")
    os.makedirs(results_dir, exist_ok=True)
    out_path = os.path.join(results_dir, "benchmark.txt")
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with open(out_path, "w") as f:
        f.write(f"# Benchmark run: {ts}\n")
        f.write(table)
    print(f"Results saved to {out_path}")


if __name__ == "__main__":
    main()
