# =====================================
# Plant question tools
# - ask_penai: ask a question (asks for the project first when it is missing)
# - answer_clarification: resume a HITL clarification with the user's choices
# =====================================

import uuid
from typing import Any

import mlflow
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

# Used to describe the behaviour of an MCP tool
from mcp.types import ToolAnnotations

# Used to identify the type of operation being traced by MLflow
from mlflow.entities import SpanType
from pydantic import SecretStr

import constants
from config import app_settings
from dependencies.auth import get_user_identity
from penai_mcp import prompt
from penai_mcp.services import clarification_store, penai_api_service, project_service
from penai_mcp.utils.response_formatter import format_query_result
from schemas.penai import QueryPayload

# These annotations describe the behaviour of our tools to the MCP client.
#  1. readOnlyHint: This tool is intended to read information, not modify plant data.
#  2. destructiveHint: Calling this tool should not destroy or delete data.
#  3. idempotentHint: Repeating the same call is not guaranteed to produce the same result.
#  4. openWorldHint: The tool accesses external/live systems.
READ_ONLY_LIVE = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False, openWorldHint=True)

    
# ----------------- Common function to execute penai query ------------------
async def run_penai_query(auth_token: SecretStr, payload: QueryPayload) -> dict[str, Any]:
    """Call PenAI, remember any new clarification round, return the formatted answer."""
    mlflow.update_current_trace(
        session_id=payload.session_id,
        user=payload.user_id,
        tags={
            "project_id": str(payload.project_id),
            "selected_agent": payload.selected_agent,
            "is_clarification_answer": str(bool(payload.clarification_answer)),
        },
    )

    # a. Send question to PenAI
    result = await penai_api_service.send_query(payload, auth_token)
    # b. Handle clarification information
    clarification_ids: list[str] = []
    if result.clarification:
        clarification_ids = clarification_store.save_pending_clarification( payload.user_id, payload.session_id, payload.question, payload.project_id, payload.selected_agent, result.clarification )
    else:
        # c. If PenAI does not need any new clarification, remove any previously stored pending clarification for this user and session.
        clarification_store.pending_clarifications.pop((payload.user_id, payload.session_id), None)

    # d. Format the final response
    return format_query_result(result, payload.session_id, clarification_ids)

# --------------------- Register mcp tools ------------------------------
def register_query_tools(mcp: MCPServer) -> None:
    """
    Register the two PenAI-related tools with the MCP server.

    After registration, the MCP client can discover and call:
        1. ask_penai
        2. answer_clarification
    """

    # TOOL 1: ask_penai
    # Register this Python function as an MCP tool. Claude can discover the tool and call it when appropriate.annotations tell Claude about the tool's behaviour.
    @mcp.tool(annotations=READ_ONLY_LIVE)
    @mlflow.trace(span_type=SpanType.TOOL)
    async def ask_penai( question: str, ctx: Context, project_id: int | None = None, agent: constants.AgentName = "all", session_id: str | None = None, ) -> dict[str, Any]:
        """Ask PenAI a question about the user's plant and get the answer from its specialist agents.

        Use for anything about the plant, e.g. "How to optimize furnace 6 feed?",
        "How healthy is compressor K-101?", "Any active alerts on Pump-7?",
        "How is the overall APC performance?", "What does the startup procedure say about the reformer?",
        "Plot COT for furnace 3 last week".
        Do not call this if the conversation already has this data for exactly the same equipment or
        entity. Call it if the question is wider, even if part of the answer is there. Example: the
        conversation has the health of Furnace H-101. "Health of H-101" -> do not call.
        "Health of furnace" -> call, there may be other furnaces.

        Args:
            question: The user's question, passed through faithfully.
            project_id: The project the user named or chose. If you only have its name, get the id from
                list_projects. A plant name is not a project: leave this
                out if the user only gave a plant or equipment, and the result then lists their projects
                so you can ask them. Never guess it.
            agent: "all" lets PenAI route (default). "plant_copilot" = plant and equipment data,
                "document" = manuals and procedures, "analyze" = process data and charts.
            session_id: Leave out for a new conversation. Reuse the returned session_id for
                follow-up questions so PenAI keeps the conversation context.

        The result status is one of: completed, needs_project, needs_clarification, failed.
        """

        # Get authenticated user identity
        user_id, auth_token = await get_user_identity(ctx)
        # Check whether project is provided
        if project_id is None:
            projects = await project_service.get_projects_for_user(user_id, auth_token)
            if not projects:
                raise ToolError(constants.ERR_NO_PROJECTS)
            return {
                "status": "needs_project",
                "projects": [
                    {"project_id": project.project_id, "project_name": project.project_name, "description": (project.description or "").strip()}
                    for project in projects
                ],
                "next_step": prompt.NEXT_STEP_CHOOSE_PROJECT,
            }

        # Validate project access
        await project_service.check_project_access(user_id, auth_token, project_id)
        # Build PenAI request payload
        payload = QueryPayload(
            question=question,
            session_id=session_id or f"{constants.SESSION_ID_PREFIX}{uuid.uuid4().hex}",
            user_id=user_id,
            project_id=project_id,
            selected_agent=constants.AGENT_TO_SELECTED_AGENT[agent],
        )
        # Execute PenAI query
        return await run_penai_query(auth_token, payload)

    # TOOL 2: answer_clarification
    @mcp.tool(annotations=READ_ONLY_LIVE)
    @mlflow.trace(span_type=SpanType.TOOL)
    async def answer_clarification( session_id: str, answers: dict[str, str | list[str]], ctx: Context, ) -> dict[str, Any]:
        """Send the user's choices for a pending clarification and get PenAI's resumed answer.

        Call only after ask_penai (or this tool) returned status needs_clarification and the user chose.

        Args:
            session_id: The session_id from that result.
            answers: One entry per clarification_id, all in one call: the option the user chose,
                exactly as listed (a list if they chose several). Example: {"c1": "Furnace-8"}.
        """
        # Get authenticated user identity
        user_id, auth_token = await get_user_identity(ctx)
        # Retrieve pending clarification (expired ones are removed first)
        clarification_store.remove_expired_clarifications()
        pending = clarification_store.pending_clarifications.get((user_id, session_id))
        if pending is None:
            raise ToolError(constants.ERR_NO_PENDING_CLARIFICATION)
        # Get stored clarification questions
        pending_by_id = pending["clarifications"]

        # Validate clarification IDs
        unknown_ids = [clarification_id for clarification_id in answers if clarification_id not in pending_by_id]
        if unknown_ids:
            raise ToolError(constants.ERR_UNKNOWN_CLARIFICATION.format(clarification_id=unknown_ids[0], pending=list(pending_by_id)))
        # Check whether all questions are answered
        missing_ids = [clarification_id for clarification_id in pending_by_id if clarification_id not in answers]
        if missing_ids:
            raise ToolError(constants.ERR_MISSING_ANSWERS.format(missing=missing_ids))

        # PenAI expects: {"get_optimization_recommendations|equipment_name|furnace": [205]}
        # Every key of a clarification shares its options: send the chosen values under each key
        clarification_answer: dict[str, list[Any]] = {}
        for clarification_id, clarification in pending_by_id.items():
            # The user's choice(s) as labels, e.g. "Furnace-8" or ["Furnace-8", "Furnace-2"]
            user_choice = answers[clarification_id]
            chosen_labels = [user_choice] if isinstance(user_choice, str) else list(user_choice)

            # Convert option labels into actual values
            # Label -> option value PlantCopilot expects, e.g. "Furnace-8" -> 205 (matching label or value, ignoring case)
            chosen_values = []
            for chosen_label in chosen_labels:
                wanted = str(chosen_label).strip().lower()
                matching_option = next(
                    (option for option in clarification.options if wanted in (str(option.label).strip().lower(), str(option.value).strip().lower())),
                    None,
                )
                if matching_option is None:
                    option_labels = [str(option.label) for option in clarification.options]
                    raise ToolError(constants.ERR_INVALID_OPTION.format(choice=chosen_label, clarification_id=clarification_id, options=option_labels))
                chosen_values.append(matching_option.value)

            # Build the keys expected by PenAI
            for key_parts in clarification.keys:
                # ["get_optimization_recommendations", "equipment_name", None] -> "get_optimization_recommendations|equipment_name|none"
                parts = [constants.CLARIFICATION_NONE_PART if part is None else str(part) for part in key_parts]
                clarification_answer[app_settings.APP.CLARIFICATION_KEY_SEPARATOR.join(parts)] = chosen_values

        payload = QueryPayload(
            question=pending["question"],
            session_id=session_id,
            user_id=user_id,
            project_id=pending["project_id"],
            selected_agent=pending["selected_agent"],
            clarification_answer=clarification_answer,
        )
        # Resume the PenAI query
        return await run_penai_query(auth_token, payload)
