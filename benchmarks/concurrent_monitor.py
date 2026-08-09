#!/usr/bin/env python3
"""
benchmarks/concurrent_monitor.py — parallel health checks; three modes.

  naive    — threads write to shared state without synchronisation.
             Under contention this drops results (lost update race condition).

  locked   — same as naive, but writes are protected by threading.Lock.
             Fixes data corruption. Still launches all threads simultaneously.

  bounded  — locked, PLUS a threading.Semaphore caps simultaneous connections.
             Prevents the monitor from overwhelming its own sockets or targets
             with hundreds of parallel connections — which would cause
             self-inflicted timeouts misdiagnosed as node failures.

Usage:
  python3 benchmarks/concurrent_monitor.py <n> <naive|locked|bounded> [max_concurrent]
"""

import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import query_node

MAX_CONCURRENT_DEFAULT = 5


def run(n=10, mode="naive", max_concurrent=MAX_CONCURRENT_DEFAULT):
    nodes = [("127.0.0.1", 9000 + i, f"node-{i}") for i in range(1, n + 1)]

    results   = []
    lock      = threading.Lock()
    semaphore = threading.Semaphore(max_concurrent) if mode == "bounded" else None

    def worker(host, port, name):
        if semaphore:
            semaphore.acquire()
        try:
            result = query_node(host, port)
            if mode == "naive":
                # Simulate a non-atomic read-modify-write to expose the race
                # condition. list.append is atomic in CPython, so we use an
                # explicit read-copy-modify-write cycle to widen the race window.
                current = results[:]                          # read
                time.sleep(0.0005)                            # widen the race window
                current.append((name, result["ok"]))          # modify
                results[:] = current                          # write → lost updates here
            else:
                with lock:
                    results.append((name, result["ok"]))
        finally:
            if semaphore:
                semaphore.release()

    start   = time.perf_counter()
    threads = [threading.Thread(target=worker, args=n_) for n_ in nodes]
    for t in threads: t.start()
    for t in threads: t.join()
    elapsed = time.perf_counter() - start

    ok_count   = sum(1 for _, ok in results if ok)
    bound_note = f" [max {max_concurrent} concurrent]" if semaphore else ""
    print(
        f"[{mode}] {n} nodes, {len(results)}/{n} results recorded "
        f"({ok_count} healthy), elapsed={elapsed:.3f}s{bound_note}"
    )

    if len(results) != n:
        print(
            f"    ^ DATA LOSS: expected {n} results, got {len(results)} "
            f"— race condition dropped {n - len(results)} update(s)"
        )

    return elapsed, len(results)


if __name__ == "__main__":
    n       = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    mode    = sys.argv[2] if len(sys.argv) > 2 else "naive"
    max_c   = int(sys.argv[3]) if len(sys.argv) > 3 else MAX_CONCURRENT_DEFAULT
    run(n, mode, max_c)
