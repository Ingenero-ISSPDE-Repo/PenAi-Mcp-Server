# =====================================
# HTTP calls to the PenAI backend
# - send_query(): POST /query/stream, reads SSE until the result event
# - get_user_projects(): GET /projects?user_id=
# - get_suggested_questions(): POST /suggestions
# - is_penai_reachable(): GET /api/health
# Every failure is raised as ToolError, whose message the model sees.
# =====================================

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import mlflow
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import SecretStr, ValidationError

import constants
from config import app_settings, penai_conn_settings
from penai_mcp.utils.sse import read_sse_events
from schemas.penai import (
    ProjectItem,
    ProjectListResponse,
    QueryPayload,
    QueryResult,
    SuggestionResponse,
)

logger = logging.getLogger(__name__)

# async function that receives each progress message, e.g. on_progress("Fetching furnace data...")
ProgressCallback = Callable[[str], Awaitable[None]]


def build_headers(auth_token: SecretStr, accept: str = "application/json") -> dict[str, str]:
    """{"Accept": accept, "Authorization": "Bearer <token>"}; "Bearer " is added if the token lacks it."""
    headers = {"Accept": accept}
    if auth_token:
        token = auth_token.get_secret_value().strip()
        headers["Authorization"] = token if token.lower().startswith("bearer ") else f"Bearer {token}"
    return headers


def get_event_message(event_data: Any) -> str:
    """{"message": "..."} or {"error": "..."} or plain text -> the text."""
    if isinstance(event_data, dict):
        return str(event_data.get("message") or event_data.get("error") or "")
    return str(event_data or "")


# ---------------- /query/stream ---------------------
@mlflow.trace
async def send_query(payload: QueryPayload, auth_token: SecretStr, on_progress: ProgressCallback | None = None) -> QueryResult:
    """
    Run one PenAI query. progress / agent_chunk messages go to on_progress; returns the result event.
    Raises ToolError on transport errors, an error event, or a stream without a result.
    """
    timeout = httpx.Timeout(app_settings.PENAI.QUERY_READ_TIMEOUT, connect=app_settings.PENAI.CONNECT_TIMEOUT)
    result_data: Any = None
    logger.info("PenAI query | user=%s session=%s project=%s agent=%s resume=%s",
                payload.user_id, payload.session_id, payload.project_id, payload.selected_agent, bool(payload.clarification_answer))
    try:
        async with (
            httpx.AsyncClient(timeout=timeout) as client,
            client.stream("POST", f"{penai_conn_settings.PENAI_BASE_URL}{app_settings.PENAI.QUERY_STREAM_ENDPOINT}", json=payload.model_dump(),
                          headers=build_headers(auth_token, "text/event-stream")) as response,
        ):
            if response.status_code >= 400:
                body = (await response.aread()).decode(errors="replace")[:500]
                raise ToolError(f"PenAI returned HTTP {response.status_code}: {body}")

            async for event_name, event_data in read_sse_events(response):
                if event_name in (constants.SSE_EVENT_PROGRESS, constants.SSE_EVENT_AGENT_CHUNK):
                    message = get_event_message(event_data)
                    if message and on_progress:
                        await on_progress(message)
                elif event_name == constants.SSE_EVENT_RESULT:
                    result_data = event_data
                elif event_name == constants.SSE_EVENT_ERROR:
                    raise ToolError(get_event_message(event_data) or "PenAI failed while answering.")
                elif event_name == constants.SSE_EVENT_END:
                    break
    except httpx.TimeoutException as error:
        raise ToolError(f"PenAI did not answer within {app_settings.PENAI.QUERY_READ_TIMEOUT:.0f} seconds.") from error
    except httpx.HTTPError as error:
        logger.exception("PenAI query transport error")
        raise ToolError(f"Could not reach PenAI: {error}") from error

    if result_data is None:
        raise ToolError("PenAI ended the stream without a result.")
    try:
        return QueryResult.model_validate(result_data)
    except ValidationError as error:
        logger.error("Unexpected PenAI result payload: %s", result_data)
        raise ToolError("PenAI returned a result in an unexpected format.") from error


# ---------------- GET /projects?user_id= ---------------------
@mlflow.trace
async def get_user_projects(user_id: str, auth_token: SecretStr) -> list[ProjectItem]:
    user_id_value: int | str = int(user_id) if user_id.isdigit() else user_id
    try:
        timeout = httpx.Timeout(app_settings.PENAI.SHORT_TIMEOUT, connect=app_settings.PENAI.CONNECT_TIMEOUT)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(f"{penai_conn_settings.PENAI_BASE_URL}{app_settings.PENAI.PROJECT_ENDPOINT}", params={"user_id": user_id_value}, headers=build_headers(auth_token))
            response.raise_for_status()
            body = ProjectListResponse.model_validate(response.json())
    except (httpx.HTTPError, ValidationError) as error:
        logger.exception("PenAI /projects failed")
        raise ToolError(f"Could not get the project list from PenAI: {error}") from error
    if body.api_status != constants.API_STATUS_COMPLETED:
        raise ToolError("PenAI could not list the projects for this user.")
    return body.projects


# ---------------- GET /suggestions?project_id= ---------------------
@mlflow.trace
async def get_suggested_questions(project_id: int, auth_token: SecretStr) -> list[str]:
    try:
        timeout = httpx.Timeout(app_settings.PENAI.SHORT_TIMEOUT, connect=app_settings.PENAI.CONNECT_TIMEOUT)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(f"{penai_conn_settings.PENAI_BASE_URL}{app_settings.PENAI.SUGGESTION_ENDPOINT}", params={"project_id": project_id}, headers=build_headers(auth_token))
            response.raise_for_status()
            body = SuggestionResponse.model_validate(response.json())
    except (httpx.HTTPError, ValidationError) as error:
        logger.exception("PenAI /suggestions failed")
        raise ToolError(f"Could not get suggested questions from PenAI: {error}") from error
    if body.api_status != constants.API_STATUS_COMPLETED:
        raise ToolError("PenAI could not build suggested questions for this project.")
    return body.suggested_questions


# ---------------- /api/health ---------------------
async def is_penai_reachable() -> bool:
    try:
        timeout = httpx.Timeout(app_settings.PENAI.SHORT_TIMEOUT, connect=app_settings.PENAI.CONNECT_TIMEOUT)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(f"{penai_conn_settings.PENAI_BASE_URL}{app_settings.PENAI.HEALTH_ENDPOINT}")
            return response.status_code < 400
    except httpx.HTTPError:
        return False
