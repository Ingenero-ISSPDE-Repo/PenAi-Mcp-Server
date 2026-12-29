FROM python:3.13-slim

# Prevent Python buffering
ENV PYTHONUNBUFFERED=1

# Install uv
RUN pip install --no-cache-dir uv

# Set working directory
WORKDIR /penai_mcp

# Copy dependency files first
COPY pyproject.toml uv.lock ./

# Install dependencies
RUN uv sync --frozen --no-dev

# Copy application code (.env is not copied: pass it at run time with --env-file)
COPY . .

# Expose MCP port
EXPOSE 9005

# Run app
CMD ["uv", "run", "--no-sync", "server.py"]
