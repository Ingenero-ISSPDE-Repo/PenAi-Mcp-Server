# =====================================
# This file is the starting point of the PenAI MCP server.

# Responsibilities:
# 1. Initialize application logging and MLflow tracing.
# 2. Create the PenAI MCP server and register all tools.
# 3. Add a health-check endpoint to check PenAI API connectivity.
# 4. Start the server using TRANSPORT from .env (http or stdio).

# Usage:
#   uv run server.py
# =====================================

import logging

import uvicorn
from mcp.server.mcpserver import MCPServer
from starlette.requests import Request
from starlette.responses import JSONResponse

import constants
from config import app_settings, identity_settings
from dependencies.logger import setup_logging
from dependencies.mlflow_tracing import setup_mlflow_tracing

# Set up before the tools are imported
setup_logging(app_settings.LOGGING.LEVEL)
setup_mlflow_tracing()

from dependencies.auth import add_token_check
from penai_mcp import prompt
from penai_mcp.services import penai_api_service
from penai_mcp.tools import register_all_tools

logger = logging.getLogger(__name__)

# Create the MCP server and register all PenAI tools
mcp = MCPServer(app_settings.MCP.SERVER_NAME, instructions=prompt.SERVER_INSTRUCTIONS, log_level=app_settings.LOGGING.LEVEL)
register_all_tools(mcp)


# GET /health: is this server running, and can it reach the PenAI API?
@mcp.custom_route(constants.HEALTH_ROUTE, methods=["GET"])
async def health_check(_: Request) -> JSONResponse:
    penai_reachable = await penai_api_service.is_penai_reachable()
    return JSONResponse({"status": "healthy", "penai": "healthy" if penai_reachable else "unreachable"})


# Start the server only when this file is run directly
if __name__ == "__main__":
    if app_settings.MCP.TRANSPORT == "stdio":
        # Keep starting even without a token: Claude Desktop then shows a clear tool error instead of only "Server disconnected".
        if not identity_settings.INGENEROX_AUTH_TOKEN.get_secret_value() or not identity_settings.PENAI_USER_ID:
            logger.warning("INGENEROX_AUTH_TOKEN / PENAI_USER_ID are empty in .env: every tool call will fail until they are set")
        logger.info("Starting PenAI MCP server on stdio as user_id=%s", identity_settings.PENAI_USER_ID)
        mcp.run(transport="stdio")
    else:
        # Create the Streamable HTTP application (does not open a port yet)
        mcp_http_app = mcp.streamable_http_app(streamable_http_path=constants.MCP_PATH, stateless_http=app_settings.MCP.STATELESS_HTTP, host=app_settings.MCP.HOST)
        # Every request must carry "Authorization: Bearer <token>" and "X-User-Id", else 401
        app = add_token_check(mcp_http_app)

        logger.info("Starting PenAI MCP server on http://%s:%s%s", app_settings.MCP.HOST, app_settings.MCP.PORT, constants.MCP_PATH)
        # On every request: Claude -> uvicorn -> app_with_token_check -> mcp_http_app -> ask_penai
        uvicorn.run(app, host=app_settings.MCP.HOST, port=app_settings.MCP.PORT, log_config=None)
