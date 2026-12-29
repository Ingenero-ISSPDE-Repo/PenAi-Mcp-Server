# =====================================
# User token (temporary, until the real authentication is integrated)
# The IngeneroX token is passed in as it is; this server does not log in to IngeneroX.
#
# Token and user id come from:
#   - stdio (local, one user):    INGENEROX_AUTH_TOKEN / PENAI_USER_ID in .env
#   - http  (server, many users): request headers  Authorization: Bearer <token>  and  X-User-Id: <id>
#
# PenAI is then called with this user_id and "Authorization: Bearer <token>".
# =====================================

import json

import mlflow

# Context provides information about the current MCP request, including its HTTP headers.
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

# Keeps sensitive authentication tokens protected from accidental exposure.
from pydantic import SecretStr

import constants
from config import app_settings, identity_settings


# 1. GET IDENTITY OF CURRENT MCP REQUEST
@mlflow.trace
async def get_user_identity(ctx: Context) -> tuple[str, SecretStr]:
    """
    Reads who the user is, so the tool can pass it to PenAI. Runs inside each tool (e.g. ask_penai).
    It only reads the values: PenAI / IngeneroX check whether the token is valid.

    Returns (user_id, auth_token) for the current MCP tool call.
        STDIO: from .env  PENAI_USER_ID / INGENEROX_AUTH_TOKEN
        HTTP:  from the request headers  X-User-Id / Authorization: Bearer <token>
    Usage:
        user_id, auth_token = await get_user_identity(ctx)
    """
    if app_settings.MCP.TRANSPORT == "stdio":
        user_id = identity_settings.PENAI_USER_ID.strip()
        token = identity_settings.INGENEROX_AUTH_TOKEN.get_secret_value().strip()
    else:
        request_headers = ctx.headers or {}
        user_id = (request_headers.get("x-user-id") or "").strip()
        token = (request_headers.get("authorization") or "").strip()

    # "Bearer eyJ..." -> "eyJ..."
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not user_id or not token:
        raise ToolError(constants.ERR_NOT_AUTHENTICATED)
    return user_id, SecretStr(token)


# 2. TOKEN CHECK FOR THE HTTP APP
def add_token_check(mcp_http_app):
    """
    Guard at the door: checks that a token and user id were SENT, not that they are valid.
    Runs on every HTTP request, before any tool. Not used for stdio.

    Every request must carry "Authorization: Bearer <token>" and "X-User-Id",
    except the paths listed in UNAUTHENTICATED_PATHS (for example, /health). Missing -> 401.

    Where access is checked, in order:
        1. add_token_check       token + user id sent?             no -> 401
        2. get_user_identity     reads them for the tool to pass in penai

    It is plain ASGI: it forwards the request and response directly without buffering the response,
    which is important for SSE streaming.
    Usage:
        app = add_token_check(mcp_http_app)
    """

    async def app_with_token_check(scope, receive, send):
        # Skip non-HTTP messages (e.g. lifespan) and allowed endpoints such as the health check.
        if scope["type"] != "http" or scope["path"] in constants.UNAUTHENTICATED_PATHS:
            await mcp_http_app(scope, receive, send)
            return

        # ASGI gives headers as bytes with lower-case names.
        request_headers = {key.decode().lower(): value.decode() for key, value in scope["headers"]}
        authorization = request_headers.get("authorization", "")
        if not authorization.lower().startswith("bearer ") or not authorization[7:].strip() or not request_headers.get("x-user-id", "").strip():
            body = json.dumps({"error": "unauthorized", "message": constants.ERR_NOT_AUTHENTICATED}).encode()
            await send({
                "type": "http.response.start",
                "status": 401,
                "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")],
            })
            await send({"type": "http.response.body", "body": body})
            return

        await mcp_http_app(scope, receive, send)

    return app_with_token_check
