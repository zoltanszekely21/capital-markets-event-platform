# ---------------------------------------------------------------------------
# Stage 1 - builder
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS builder

WORKDIR /build

RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libffi-dev libpq-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir --prefix=/install -r requirements.txt

# ---------------------------------------------------------------------------
# Stage 2 - runtime
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ARG UID=10001
ARG GID=10001
RUN groupadd --gid "${GID}" appgroup \
    && useradd --uid "${UID}" --gid appgroup --no-create-home --shell /bin/false appuser

COPY --from=builder /install /usr/local

WORKDIR /app
COPY app.py .

RUN chown -R appuser:appgroup /app

USER appuser

# Consumer pods are scaled by KEDA on Kafka lag; no HTTP server, so no
# HEALTHCHECK directive (k8s uses exec probes — see Helm chart).

CMD ["python", "-u", "app.py"]
