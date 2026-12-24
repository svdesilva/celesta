# celesta Studio public demo: synthetic sample data only, uploads off.
# Build from the repository root:
#   docker build -f deploy/studio-demo/Dockerfile -t celesta-studio-demo .
#   docker run --rm -p 8765:8765 celesta-studio-demo
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8765

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install ".[studio]" && useradd --create-home --uid 10001 studio

USER studio
EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/healthz')"

# Platforms such as Render set $PORT; --demo turns uploads off and preloads sample data.
CMD ["sh", "-c", "exec celesta studio --demo --no-browser --host 0.0.0.0 --port \"$PORT\""]
