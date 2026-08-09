"""
monitor/logger.py — Structured JSON event logger.

Writes one JSON object per line (newline-delimited JSON / NDJSON) to a
log file. Each entry records the full context of a health-check result:
timestamp, node name, health state, root cause, latency, and metrics.
"""

import json
import os
import time


class StructuredLogger:
    def __init__(self, log_path="monitor.log"):
        self.log_path = log_path
        log_dir = os.path.dirname(log_path)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)

    def log(self, node, state, cause, latency_ms,
            cpu=None, memory=None, disk=None):
        """
        Write a single health-check result as a JSON line.

        Args:
            node:       node name (str)
            state:      HEALTHY | DEGRADED | UNREACHABLE | TIMEOUT
            cause:      root cause code, e.g. CPU_THRESHOLD_EXCEEDED
            latency_ms: round-trip latency in milliseconds (float)
            cpu:        CPU % (float or None if unreachable)
            memory:     memory used % (float or None)
            disk:       disk used % (float or None)

        Returns:
            The dict that was logged.
        """
        entry = {
            "timestamp":  time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "node":       node,
            "state":      state,
            "cause":      cause,
            "latency_ms": round(latency_ms),
        }
        if cpu    is not None: entry["cpu"]    = cpu
        if memory is not None: entry["memory"] = memory
        if disk   is not None: entry["disk"]   = disk

        with open(self.log_path, "a") as f:
            f.write(json.dumps(entry) + "\n")

        return entry
