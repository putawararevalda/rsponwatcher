FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 TZ=Asia/Jakarta

# supercronic: cron built for containers -- logs to stdout, keeps the env, no PID-1 games.
ARG SUPERCRONIC_VERSION=v0.2.33
RUN set -eux; \
    apt-get update && apt-get install -y --no-install-recommends ca-certificates curl tzdata; \
    case "$(dpkg --print-architecture)" in \
      amd64) SC_ARCH=amd64 ;; \
      arm64) SC_ARCH=arm64 ;; \
      *) echo "unsupported arch" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /usr/local/bin/supercronic \
      "https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/supercronic-linux-${SC_ARCH}"; \
    chmod +x /usr/local/bin/supercronic; \
    apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

WORKDIR /app
RUN pip install --no-cache-dir requests==2.32.3

COPY rspon_check.py rspon_bot.py crontab /app/
RUN mkdir -p /app/state

# Absolute path is required: as PID 1 supercronic re-execs os.Args[0] via
# ForkExec, which does no PATH lookup and dies on a bare "supercronic".
CMD ["/usr/local/bin/supercronic", "-passthrough-logs", "/app/crontab"]
