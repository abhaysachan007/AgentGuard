# AgentGuard Cloud control plane. Core has no runtime dependencies, so this is
# a plain slim image with no pip install step.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY agentguard/ /app/agentguard/
COPY pyproject.toml README.md LICENSE /app/

RUN useradd --create-home --uid 10001 agentguard \
 && mkdir -p /data \
 && chown -R agentguard:agentguard /app /data
USER agentguard

# The dedup store is a SQLite file. Mount a persistent volume here or a restart
# forgets every claim and the next retry re-executes.
VOLUME ["/data"]
ENV AGENTGUARD_DB=/data/agentguard-cloud.db

EXPOSE 8900

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8900/healthz', timeout=2).status == 200 else 1)"

# AGENTGUARD_TENANTS is a space-separated list of TENANT_ID:API_KEY[:admin].
ENTRYPOINT ["/bin/sh", "-c", "exec python -m agentguard.cloud.service --host 0.0.0.0 --port 8900 --db \"$AGENTGUARD_DB\" $(for t in $AGENTGUARD_TENANTS; do printf -- '--tenant %s ' \"$t\"; done)"]
