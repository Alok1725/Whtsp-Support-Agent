# The bot. Build and start it with:  docker compose up -d --build --wait
# The digest pins the exact image, because a tag can be moved. Python 3.12, Debian 13.
FROM python:3.12.16-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv

# Before the code: a layer is built again only if something above it or in it changed.
# Every package has a hash in the lock file; another file under the same name is refused.
COPY requirements.lock .
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore --require-hashes -r requirements.lock

# .dockerignore lists what may come in. The files belong to root, the bot only reads them.
COPY . .
USER 10001:10001

EXPOSE 8000

# /ready includes the database. The slim image has no curl.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --start-interval=1s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=4)"]

# As a list, so that uvicorn itself is process 1 and gets the signal to stop.
# One process only: two would both poll Telegram, which refuses that.
CMD ["python", "-m", "uvicorn", "--factory", "app.main:create_app", \
     "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "20"]
