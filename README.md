# Linux Cluster Health Monitor

A TCP-based cluster health monitoring system built with Python and Bash on
Linux fundamentals. Monitors multiple node agents concurrently, classifies
each node into an explicit health state with a root cause, and supports
failure injection for reproducible diagnosis.

---

## Architecture

```
                    ┌─────────────────────────┐
                    │     Cluster Monitor      │
                    │                          │
                    │  TCP client              │
                    │  Health-state classifier │
                    │  Bounded concurrency     │
                    │  Structured logger       │
                    └────────────┬─────────────┘
                                 │
                ┌────────────────┼────────────────┐
                │                │                │
                ▼                ▼                ▼
          ┌──────────┐    ┌──────────┐    ┌──────────┐
          │  Node A  │    │  Node B  │    │  Node C  │
          │  Agent   │    │  Agent   │    │  Agent   │
          └────┬─────┘    └────┬─────┘    └────┬─────┘
               │               │               │
             /proc           /proc           /proc
            systemd         systemd         systemd
```

Each node agent reads real Linux metrics (`/proc/loadavg`, `/proc/meminfo`,
`/proc/uptime`, `os.statvfs`) and serves them over a TCP socket. The monitor
connects to each agent, evaluates metrics against configurable thresholds,
and classifies the result — not just *up or down*, but *why*.

---

## Features

- **TCP health monitoring** — raw socket client/server, no HTTP libraries
- **Linux `/proc` metrics** — CPU load, memory, disk, uptime from the kernel
- **Root-cause classification** — `HEALTHY | DEGRADED | UNREACHABLE | TIMEOUT`
- **Failure injection** — reproduce CPU pressure, disk exhaustion, hangs, kills
- **Concurrent monitoring** — three stages: sequential → naive → bounded
- **Race condition demonstration** — actual data loss, then fixed with a mutex
- **Bounded concurrency** — semaphore cap to prevent self-inflicted failures
- **Structured logging** — NDJSON log entries with timestamp, cause, latency
- **Configurable thresholds** — YAML config; no hardcoded values
- **systemd support** — template service (`node-agent@node-a`)
- **Docker multi-node simulation** — bridge network with four containers

---

## Health State Classification

The monitor distinguishes failure modes rather than reporting every problem
as a generic "node down":

| State | What it means | Root cause |
|---|---|---|
| `HEALTHY` | All metrics below threshold | — |
| `DEGRADED` | Metrics exceed threshold | `CPU_THRESHOLD_EXCEEDED` etc. |
| `UNREACHABLE` | TCP connection refused | `CONNECTION_REFUSED` |
| `TIMEOUT` | Connected but no response | `RESPONSE_TIMEOUT` |

### Example: normal cluster

```
$ python3 monitor/cluster_monitor.py

CLUSTER STATUS
──────────────────────────────────────────────────────────────────
NODE           STATUS         CPU    MEM   DISK  CAUSE
──────────────────────────────────────────────────────────────────
node-a         HEALTHY          8%    54%    71%  -
node-b         HEALTHY         11%    54%    71%  -
node-c         HEALTHY          6%    54%    71%  -
──────────────────────────────────────────────────────────────────
Healthy: 3  Degraded: 0  Unreachable: 0  Timeout: 0
```

### Example: after failure injection

```
$ ./failure_injection/inject_failure.sh node-b cpu
$ ./failure_injection/inject_failure.sh node-c hang
$ python3 monitor/cluster_monitor.py

CLUSTER STATUS
──────────────────────────────────────────────────────────────────
NODE           STATUS         CPU    MEM   DISK  CAUSE
──────────────────────────────────────────────────────────────────
node-a         HEALTHY          8%    54%    71%  -
node-b         DEGRADED        95%    54%    71%  CPU_THRESHOLD_EXCEEDED
node-c         TIMEOUT          --     --     --  RESPONSE_TIMEOUT
──────────────────────────────────────────────────────────────────
Healthy: 1  Degraded: 1  Unreachable: 0  Timeout: 1
```

### Structured log output (`monitor.log`)

```json
{"timestamp": "2026-08-10T00:12:04Z", "node": "node-a", "state": "HEALTHY", "cause": "-", "latency_ms": 14, "cpu": 8.0, "memory": 54.0, "disk": 71.0}
{"timestamp": "2026-08-10T00:12:04Z", "node": "node-b", "state": "DEGRADED", "cause": "CPU_THRESHOLD_EXCEEDED", "latency_ms": 16, "cpu": 95.0, "memory": 54.0, "disk": 71.0}
{"timestamp": "2026-08-10T00:12:04Z", "node": "node-c", "state": "TIMEOUT", "cause": "RESPONSE_TIMEOUT", "latency_ms": 501, "cpu": null, "memory": null, "disk": null}
```

---

## Concurrency Investigation

### The problem

Sequential health checks across 20 nodes (each with ~100ms latency) cost
the full serial sum — about 2 seconds per sweep. Unacceptable at real scale.

### Stage 1 — Sequential baseline

```
[sequential] 20 nodes, 20/20 healthy, elapsed=2.287s
```

### Stage 2 — Naive concurrent (race condition)

Launching one thread per node exposes a real race condition. The
read-modify-write cycle on the shared results list drops updates under
contention:

```
[naive] 20 nodes, 18/20 results recorded (18 healthy), elapsed=0.152s
    ^ DATA LOSS: expected 20 results, got 18 — race condition dropped 2 update(s)
```

### Stage 3 — Locked (mutex fixes correctness)

Wrapping the shared write in `threading.Lock` eliminates data loss with no
meaningful speed cost:

```
[locked] 20 nodes, 20/20 results recorded (20 healthy), elapsed=0.154s
```

### Stage 4 — Bounded (semaphore for safety)

Unbounded concurrency risks overwhelming the monitor's own sockets at scale,
causing self-inflicted timeouts misdiagnosed as node failures.
`threading.Semaphore` caps simultaneous connections:

```
[bounded] 20 nodes, 20/20 results recorded (20 healthy), elapsed=0.519s [max 5 concurrent]
```

### Benchmark summary (20 nodes)

| Mode | Time | Results | Notes |
|---|---|---|---|
| Sequential | ~2.287s | 20/20 | serial sum; doesn't scale |
| Naive concurrent | ~0.15s | 17–18/20 | ⚠ data loss: race condition |
| Locked (mutex) | ~0.15s | 20/20 | correctness fixed; ~15× faster |
| Bounded (sem=5) | ~0.52s | 20/20 | safe; trades throughput for stability |

Run yourself:
```bash
python3 benchmarks/run_benchmark.py 20
```

---

## Running

### Dependencies

```bash
pip install pyyaml
```

### Start node agents

```bash
# Three named agents for the monitor
python3 agent/node_agent.py 9001 node-a
python3 agent/node_agent.py 9002 node-b
python3 agent/node_agent.py 9003 node-c
```

### Run a health sweep

```bash
python3 monitor/cluster_monitor.py
```

### Continuous monitoring

```bash
python3 monitor/cluster_monitor.py --watch 5   # sweep every 5 seconds
```

### Bash monitor (alternative)

```bash
./cluster_monitor.sh
```

### Inject and observe failures

```bash
./failure_injection/inject_failure.sh node-b cpu    # DEGRADED / CPU_THRESHOLD_EXCEEDED
./failure_injection/inject_failure.sh node-c hang   # TIMEOUT / RESPONSE_TIMEOUT
./failure_injection/inject_failure.sh node-a kill   # UNREACHABLE / CONNECTION_REFUSED
./failure_injection/inject_failure.sh node-b reset  # restore node-b
```

### Run tests

```bash
python3 -m pytest tests/ -v
```

---

## Docker Multi-Node Simulation

```bash
cd docker
docker compose up --build
```

This starts four node agents (`node-a` through `node-d`) and a monitor
container, all on an isolated bridge network. Nodes are discovered by
hostname via Docker's internal DNS.

**Simulate failures:**

```bash
docker compose stop node-b        # → UNREACHABLE (connection refused)
docker compose pause node-c       # → TIMEOUT (socket open, no response)
docker compose unpause node-c     # restore
docker compose start node-b       # restore
```

**Watch monitor output:**

```bash
docker compose logs -f monitor
```

---

## systemd Deployment

The template unit in `systemd/node-agent@.service` allows one service
definition to manage multiple node instances:

```bash
# Create per-instance environment files
sudo mkdir -p /etc/node-agent
echo "PORT=9001" | sudo tee /etc/node-agent/node-a.env
echo "PORT=9002" | sudo tee /etc/node-agent/node-b.env

# Install and start
sudo cp systemd/node-agent@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start node-agent@node-a
sudo systemctl start node-agent@node-b

# Inspect
sudo systemctl status node-agent@node-a
sudo journalctl -u node-agent@node-a -f
```

Killing the process triggers `Restart=on-failure` — it comes back
automatically after `RestartSec=5s`.

---

## Design Decisions

**Raw sockets over HTTP** — The project demonstrates the actual TCP
client/server model (`socket()`, `bind()`, `listen()`, `accept()`) rather
than hiding it behind a framework.

**`/proc` over psutil** — Reading `/proc/loadavg`, `/proc/meminfo` and
`/proc/uptime` directly shows how Linux exposes kernel state. `top`,
`free`, and `vmstat` read the same files.

**Sentinel-file failure injection** — Agents read a `/tmp/cluster_failure_<node>.mode`
file on each request. This makes injection immediate, independent of how
the agent is deployed (native, Docker, systemd), and lets the monitor
diagnose real behavior rather than simulated results.

**Semaphore over thread pool** — A `threading.Semaphore` cap keeps the
concurrency mechanism visible and explicit, rather than hidden inside a
`ThreadPoolExecutor`. This makes the safety property easier to reason about
and demonstrate.

**PyYAML as the only dependency** — Everything else is Python stdlib.
The project stays lightweight and audit-able.

---

## Limitations / Future Work

- Metrics are point-in-time; no time-series history or trend detection.
- Agent authentication is absent (appropriate for a simulation environment).
- `cluster_monitor.sh` threshold logic uses `bc` for floating-point;
  the Python monitor (`cluster_monitor.py`) supersedes it for production use.
- Docker failure injection (`inject_failure.sh`) targets locally running
  agents; in Docker, use `docker compose stop/pause` instead.
