# =============================================================================
# nanobot-oss-pub Dockerfile
# Multi-stage build for optimized production image
# =============================================================================

# -----------------------------------------------------------------------------
# Stage 1: Builder
# -----------------------------------------------------------------------------
FROM python:3.11-slim AS builder

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Create virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install dependencies
COPY pyproject.toml ./
# Copy README for build if needed
COPY README.md ./

# Install hatchling first for PEP 517 build
RUN pip install --upgrade pip hatchling

# Install runtime dependencies
RUN pip install \
    litellm>=1.0.0 \
    pydantic>=2.0.0 \
    pydantic-settings>=2.0.0 \
    python-telegram-bot>=20.0 \
    click>=8.0.0 \
    aiohttp>=3.9.0 \
    aiosqlite>=0.19.0

# -----------------------------------------------------------------------------
# Stage 2: Production
# -----------------------------------------------------------------------------
FROM python:3.11-slim AS production

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH="/opt/venv/bin:$PATH" \
    APP_HOME=/app \
    DATA_DIR=/data

# Create non-root user
RUN groupadd -r nanobot && useradd -r -g nanobot -s /bin/false nanobot

# Install runtime dependencies only
RUN apt-get update && apt-get install -y --no-install-recommends \
    libsqlite3-0 \
    && rm -rf /var/lib/apt/lists/*

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv

# Set working directory
WORKDIR ${APP_HOME}

# Create data directory with proper permissions
RUN mkdir -p ${DATA_DIR} && chown -R nanobot:nanobot ${DATA_DIR}

# Copy application code
COPY --chown=nanobot:nanobot src/ ./src/

# Install application in editable mode (metadata only, code already copied)
COPY --chown=nanobot:nanobot pyproject.toml README.md ./
RUN pip install -e . --no-deps

# Switch to non-root user
USER nanobot

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import nanobot; print('OK')" || exit 1

# Default command
ENTRYPOINT ["python", "-m", "nanobot"]
CMD ["run"]

# -----------------------------------------------------------------------------
# Stage 3: Development (optional target)
# -----------------------------------------------------------------------------
FROM production AS development

USER root

# Install development dependencies
RUN pip install \
    pytest>=7.0.0 \
    pytest-asyncio>=0.21.0 \
    pytest-cov>=4.0.0 \
    mypy>=1.5.0 \
    ruff>=0.1.0 \
    black>=23.0.0

# Copy tests and docs
COPY --chown=nanobot:nanobot tests/ ./tests/
COPY --chown=nanobot:nanobot docs/ ./docs/

USER nanobot

CMD ["bash"]
