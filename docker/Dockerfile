FROM python:3.11-slim

WORKDIR /app

# Install only PyYAML for config parsing; everything else is stdlib
RUN pip install --no-cache-dir pyyaml>=6.0

# Copy project files
COPY agent/     ./agent/
COPY monitor/   ./monitor/

# Default: start a node agent (overridden per-service in docker-compose.yml)
CMD ["python3", "agent/node_agent.py", "9001", "node", "0.0.0.0"]
