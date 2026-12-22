# syntax=docker/dockerfile:1
# event-creator: Flask app served by gunicorn, as uid 10001, configured only
# through the environment and a mounted settings file (nothing secret baked in).

FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --require-hashes --no-deps --only-binary ':all:' -r /tmp/requirements.txt

FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/jvishnefske/event-creator" \
      org.opencontainers.image.description="MakeICT event creator" \
      org.opencontainers.image.licenses="NOASSERTION"
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
      --shell /usr/sbin/nologin app \
 && install -d -o 10001 -g 10001 -m 0750 /var/lib/event-creator
COPY --from=build /opt/venv /opt/venv
COPY --chown=root:root src/ /app/
COPY --chown=root:root --chmod=0755 docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    EVENT_CREATOR_SETTINGS=/etc/event-creator/settings.ini \
    EVENT_CREATOR_STATE=/var/lib/event-creator/state.ini \
    EVENT_CREATOR_UPLOAD_DIR=/var/lib/event-creator/uploads \
    EVENT_CREATOR_GOOGLE_CREDENTIALS_DIR=/var/lib/event-creator/google \
    GUNICORN_CMD_ARGS="--bind=0.0.0.0:8000 --workers=2 --worker-tmp-dir=/dev/shm --access-logfile=-"
WORKDIR /app
USER 10001:10001
VOLUME ["/var/lib/event-creator"]
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["gunicorn", "main:app"]
