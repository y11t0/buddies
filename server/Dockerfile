FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# In a container, localhost is the container itself: the server has to listen beyond it.
ENV PATH="/app/.venv/bin:$PATH" BUDDIES_HOST=0.0.0.0
# "nobody", as a number so that Kubernetes can tell it is not root.
USER 65534
EXPOSE 8090
CMD ["buddies-server", "serve"]
