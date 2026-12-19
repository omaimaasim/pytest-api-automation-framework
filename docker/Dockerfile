# Runs the test suite exactly like CI: same Python, same locked dependencies.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv

WORKDIR /app

# Dependencies first (cached layer), then the source.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project

COPY . .
RUN uv sync --frozen

# Run as a non-root user.
RUN useradd --create-home tester && chown -R tester /app
USER tester

ENTRYPOINT ["pytest"]
CMD ["-m", "not quarantine", "-n", "auto"]
