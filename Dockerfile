# The public demo: made-up data, made-up people, a private copy per visitor.
# No secrets go in, no API is called and nothing is paid.
#   docker build -t pakkapay .
#   docker run --rm -p 8000:8000 pakkapay

FROM python:3.12-slim-bookworm AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.12 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project
COPY src src
COPY config config
COPY eval/llm_cache eval/llm_cache
RUN uv sync --locked --no-dev && .venv/bin/invoiceguard demo --data /tmp/data --prepare /app/demo

FROM python:3.12-slim-bookworm AS runtime
RUN useradd --create-home --uid 10001 app
WORKDIR /app
# The prepared demo only: no right answers and no held-out batch go into the image.
COPY --from=build /app/.venv .venv
COPY --from=build /app/src src
COPY --from=build /app/config config
COPY --from=build /app/demo demo
USER app
# https in front is expected; browsers also accept a secure cookie on localhost.
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 COOKIE_SECURE=true PORT=8000
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=30s \
  CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health', timeout=2)"]
CMD ["sh", "-c", "exec invoiceguard demo --host 0.0.0.0 --port $PORT --prepared demo"]
