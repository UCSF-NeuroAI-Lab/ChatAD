FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock* ./
RUN uv sync --frozen --no-dev 2>/dev/null || uv sync --no-dev

# Pre-download the sentence-transformers model so it's cached in the image
RUN uv run python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

COPY . .

ENV PORT=8000
EXPOSE 8000

CMD sh -c "uv run uvicorn mcp_server.http_server:app --host 0.0.0.0 --port ${PORT:-8000}"
