#!/usr/bin/env python3
"""
tests/test_monitor.py — Unit tests for cluster health-state classification.

Tests the check_node() function by mocking socket connections so no
running agents are required. Verifies that each failure mode (connection
refused, timeout, metric threshold breach, malformed response) produces
the correct state and root-cause code.

Run:
  python3 -m pytest tests/ -v
  python3 tests/test_monitor.py
"""

import json
import os
import socket
import sys
import unittest
from unittest.mock import MagicMock, patch

# Project root on path so monitor.cluster_monitor is importable
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from monitor.cluster_monitor import (
    check_node,
    HEALTHY, DEGRADED, UNREACHABLE, TIMEOUT,
    CAUSE_NONE,
    CAUSE_CONNECTION_REFUSED,
    CAUSE_RESPONSE_TIMEOUT,
    CAUSE_MALFORMED_RESPONSE,
    CAUSE_CPU_THRESHOLD,
    CAUSE_MEMORY_THRESHOLD,
    CAUSE_DISK_THRESHOLD,
)

THRESHOLDS = {"cpu": 90, "memory": 90, "disk": 85}
TIMEOUT_S  = 0.5


def _healthy_payload(**overrides):
    data = {"node": "node-x", "cpu": 30.0, "memory": 50.0, "disk": 60.0, "uptime": 1234}
    data.update(overrides)
    return json.dumps(data).encode()


def _mock_socket(recv_data=None, connect_raises=None, recv_raises=None):
    """Return a mock socket.socket that behaves as configured."""
    sock = MagicMock()
    sock.__enter__ = lambda s: s
    sock.__exit__  = MagicMock(return_value=False)

    if connect_raises:
        sock.connect.side_effect = connect_raises
    if recv_raises:
        sock.recv.side_effect = recv_raises
    elif recv_data is not None:
        sock.recv.return_value = recv_data

    return sock


class TestCheckNodeHealthy(unittest.TestCase):
    def test_healthy_node(self):
        sock = _mock_socket(recv_data=_healthy_payload())
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["state"], HEALTHY)
        self.assertEqual(r["cause"], CAUSE_NONE)
        self.assertEqual(r["cpu"],    30.0)
        self.assertEqual(r["memory"], 50.0)
        self.assertEqual(r["disk"],   60.0)


class TestCheckNodeThresholds(unittest.TestCase):
    def test_cpu_threshold_exceeded(self):
        sock = _mock_socket(recv_data=_healthy_payload(cpu=95.0))
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["state"], DEGRADED)
        self.assertEqual(r["cause"], CAUSE_CPU_THRESHOLD)

    def test_memory_threshold_exceeded(self):
        sock = _mock_socket(recv_data=_healthy_payload(memory=95.0))
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["state"], DEGRADED)
        self.assertEqual(r["cause"], CAUSE_MEMORY_THRESHOLD)

    def test_disk_threshold_exceeded(self):
        sock = _mock_socket(recv_data=_healthy_payload(disk=95.0))
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["state"], DEGRADED)
        self.assertEqual(r["cause"], CAUSE_DISK_THRESHOLD)

    def test_cpu_threshold_takes_priority_over_disk(self):
        """When multiple thresholds breached, CPU is reported first."""
        sock = _mock_socket(recv_data=_healthy_payload(cpu=95.0, disk=95.0))
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["cause"], CAUSE_CPU_THRESHOLD)


class TestCheckNodeFailures(unittest.TestCase):
    def test_connection_refused(self):
        sock = _mock_socket(connect_raises=ConnectionRefusedError("refused"))
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["state"], UNREACHABLE)
        self.assertEqual(r["cause"], CAUSE_CONNECTION_REFUSED)

    def test_connection_timeout(self):
        sock = _mock_socket(connect_raises=socket.timeout("timed out"))
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["state"], TIMEOUT)
        self.assertEqual(r["cause"], CAUSE_RESPONSE_TIMEOUT)

    def test_oserror_treated_as_unreachable(self):
        sock = _mock_socket(connect_raises=OSError("network error"))
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["state"], UNREACHABLE)
        self.assertEqual(r["cause"], CAUSE_CONNECTION_REFUSED)

    def test_malformed_response(self):
        sock = _mock_socket(recv_data=b"this is not json {{{{")
        with patch("monitor.cluster_monitor.socket.socket", return_value=sock):
            r = check_node("127.0.0.1", 9001, "node-a", THRESHOLDS, TIMEOUT_S)
        self.assertEqual(r["state"], UNREACHABLE)
        self.assertEqual(r["cause"], CAUSE_MALFORMED_RESPONSE)


class TestResultAggregation(unittest.TestCase):
    def test_all_results_returned(self):
        """A sweep across N nodes must return exactly N results."""
        from monitor.cluster_monitor import sweep
        from monitor.logger import StructuredLogger
        import tempfile

        payloads = [_healthy_payload(node=f"node-{i}") for i in range(5)]
        call_count = 0

        def fake_check_node(host, port, name, thresholds, timeout_s):
            nonlocal call_count
            call_count += 1
            return {
                "node": name, "state": HEALTHY, "cause": CAUSE_NONE,
                "latency_ms": 10, "cpu": 30.0, "memory": 50.0, "disk": 60.0,
            }

        nodes = [{"host": "127.0.0.1", "port": 9000 + i, "name": f"node-{i}"}
                 for i in range(5)]

        with tempfile.NamedTemporaryFile(suffix=".log", delete=False) as f:
            log_path = f.name

        logger = StructuredLogger(log_path)

        with patch("monitor.cluster_monitor.check_node", side_effect=fake_check_node):
            results = sweep(nodes, THRESHOLDS, TIMEOUT_S, max_concurrency=5, logger=logger)

        self.assertEqual(len(results), 5, "All 5 results must be recorded")
        self.assertEqual(call_count, 5)
        os.unlink(log_path)

    def test_healthy_count(self):
        """count of HEALTHY state results must match expectation."""
        from monitor.cluster_monitor import sweep
        from monitor.logger import StructuredLogger
        import tempfile

        states = [HEALTHY, HEALTHY, DEGRADED, UNREACHABLE, TIMEOUT]

        def fake_check_node(host, port, name, thresholds, timeout_s):
            return {
                "node": name, "state": states.pop(0), "cause": CAUSE_NONE,
                "latency_ms": 5, "cpu": None, "memory": None, "disk": None,
            }

        nodes = [{"host": "127.0.0.1", "port": 9000 + i, "name": f"node-{i}"}
                 for i in range(5)]

        with tempfile.NamedTemporaryFile(suffix=".log", delete=False) as f:
            log_path = f.name

        logger = StructuredLogger(log_path)

        with patch("monitor.cluster_monitor.check_node", side_effect=fake_check_node):
            results = sweep(nodes, THRESHOLDS, TIMEOUT_S, max_concurrency=5, logger=logger)

        healthy_count = sum(1 for r in results if r["state"] == HEALTHY)
        self.assertEqual(healthy_count, 2)
        os.unlink(log_path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
