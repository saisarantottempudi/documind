# ── Stage 1: dependency builder ────────────────────────────────────────────────
FROM python:3.11-slim AS builder

WORKDIR /build

# Resolve the same dependencies as development, without the CUDA runtime.
COPY pyproject.toml .
RUN python -c "import tomllib; print(chr(10).join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > requirements.txt \
    && python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
    && /opt/venv/bin/pip check

# ── Stage 2: runtime ───────────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

# Non-root user for security
RUN groupadd -r documind && useradd -r -g documind -s /sbin/nologin documind

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
# Torch needs setuptools. Upgrade its vendored libraries in both environments.
RUN /usr/local/bin/python -m pip install --no-cache-dir setuptools==84.2.1 \
    && python -m pip install --no-cache-dir setuptools==84.2.1 \
    && python -m pip check \
    && python -c "import importlib.metadata as m; assert not {'orjson', 'chromadb', 'langchain-chroma'}.intersection(d.name.lower() for d in m.distributions())"

# Copy application code
COPY app/ ./app/

# NOTE: The embedding model (all-MiniLM-L6-v2) is downloaded at first startup
# via TRANSFORMERS_CACHE / sentence-transformers cache on the mounted volume.
# This keeps the image lean (~800 MB vs ~1.5 GB with the model baked in)
# and avoids the 100 MB network download during every CI build.

USER documind

EXPOSE 8000

ENV TRANSFORMERS_CACHE=/tmp/hf_cache \
    HF_HOME=/tmp/hf_cache

ENTRYPOINT ["python", "-m", "uvicorn", "app.main:app", \
            "--host", "0.0.0.0", "--port", "8000", \
            "--workers", "2", "--loop", "uvloop"]

HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/liveness')"
