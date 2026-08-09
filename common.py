"""
common.py — shared TCP client logic for querying node_agent.py instances.

Kept separate so sequential_monitor.py and concurrent_monitor.py are
querying nodes in exactly the same way — the only variable being tested
is the concurrency strategy, not differences in how the socket call works.
"""

import socket
import json


def query_node(host, port, timeout=2.0):
    """
    Connect to a node_agent, send HEALTHCHECK, return parsed JSON report.
    Returns a dict with 'ok': True/False and either 'data' or 'error'.
    This is the unit of work each thread/sequential-step performs.
    """
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect((host, port))
        s.sendall(b"HEALTHCHECK")
        raw = s.recv(4096).decode()
        s.close()
        return {"ok": True, "data": json.loads(raw)}
    except (ConnectionRefusedError, OSError) as e:
        return {"ok": False, "error": f"connection failed: {e}"}
    except socket.timeout:
        return {"ok": False, "error": "timeout — port open but unresponsive"}
