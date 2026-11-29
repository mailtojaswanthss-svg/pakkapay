# Hosted demo: the API and the review screen in one container, text PDFs only.
# No GPU here, so no PaddleOCR (images can't be read) and no Ollama (no second reading).
# Built for a Hugging Face Docker Space (port 7860, non-root user 1000); runs anywhere.

FROM python:3.12.13-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.12 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so code changes don't reinstall them. No dev or ocr groups.
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-default-groups --no-install-project
COPY src ./src
RUN uv sync --frozen --no-default-groups

FROM python:3.12.13-slim-bookworm AS runtime
# LightGBM needs the OpenMP runtime.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app
WORKDIR /app
COPY --from=builder --chown=app:app /app /app
COPY --chown=app:app config ./config
COPY --chown=app:app models ./models
COPY --chown=app:app data/synthetic/sample ./data/synthetic/sample
COPY --chown=app:app .streamlit ./.streamlit
COPY --chown=app:app deploy/start.sh ./deploy/start.sh
RUN mkdir -p data/uploads var && chown app:app data/uploads var && chmod +x deploy/start.sh
USER app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    DATABASE_URL="sqlite:////app/var/invoiceguard.db" \
    INVOICEGUARD_API="http://127.0.0.1:8000" \
    INVOICEGUARD_DEMO_NOTE="Public demo on synthetic data. Text PDFs only: scanned images need the GPU version. Uploads are visible to every visitor and are wiped when the demo restarts, so never upload a real invoice."
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["./deploy/start.sh"]
