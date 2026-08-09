#!/usr/bin/env python3
"""
concurrent_monitor.py — checks nodes in parallel, one thread per node.

Three modes, each solving one more problem than the last:

  naive     — threads write results to a shared list with NO synchronization.
              Fast, but data-unsafe: under real race conditions this can
              silently drop results (lost update).

  locked    — same as naive, but shared-list writes are protected by a
              threading.Lock (mutex). Fixes data corruption. Still launches
              all threads at once — unbounded concurrency.

  bounded   — locked, PLUS a threading.Semaphore capping how many node
              connections are in flight at once. Fixes the "monitor
              overwhelms the network/itself" problem: without this, checking
              a large cluster can fire hundreds of simultaneous sockets,
              risking self-inflicted timeouts that get misread as node
              failures.

Usage: python3 concurrent_monitor.py <num_nodes> <naive|locked|bounded> [max_concurrent]
"""
import sys
import threading
import time
from common import query_node

MAX_CONCURRENT_DEFAULT = 5


def run(n, mode, max_concurrent=MAX_CONCURRENT_DEFAULT):
    nodes = [("127.0.0.1", 9000 + i, f"node-{i}") for i in range(1, n + 1)]

    results = []                    # shared state every thread writes to
    lock = threading.Lock()
    semaphore = threading.Semaphore(max_concurrent) if mode == "bounded" else None

    def worker(host, port, name):
        if semaphore:
            semaphore.acquire()
        try:
            result = query_node(host, port)
            if mode == "naive":
                # UNSAFE: list.append is usually atomic in CPython due to the
                # GIL for THIS specific op, so to make the race condition
                # actually visible we simulate a realistic non-atomic
                # read-modify-write pattern: append then re-read length,
                # exactly how a shared counter/log update would race in
                # a language/situation without CPython's append guarantee.
                current = results[:]          # read
                time.sleep(0.0005)             # simulate work between read/write (widens race window)
                current.append((name, result["ok"]))  # modify
                results[:] = current           # write  -> lost updates happen here
            else:
                with lock:
                    results.append((name, result["ok"]))
        finally:
            if semaphore:
                semaphore.release()

    start = time.perf_counter()
    threads = [threading.Thread(target=worker, args=n_) for n_ in nodes]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - start

    ok_count = sum(1 for _, ok in results if ok)
    print(f"[{mode}] {n} nodes, {len(results)}/{n} results recorded "
          f"({ok_count} healthy) in {elapsed:.3f}s"
          + (f" [max {max_concurrent} concurrent]" if semaphore else ""))

    if len(results) != n:
        print(f"    ^ DATA LOSS: expected {n} results, got {len(results)} "
              f"— race condition dropped {n - len(results)} update(s)")

    return elapsed, len(results)


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    mode = sys.argv[2] if len(sys.argv) > 2 else "naive"
    max_c = int(sys.argv[3]) if len(sys.argv) > 3 else MAX_CONCURRENT_DEFAULT
    run(n, mode, max_c)
