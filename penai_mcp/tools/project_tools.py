# =====================================
# Project tools
# - list_projects
# - get_suggested_questions
# =====================================

from typing import Any

import mlflow
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations
from mlflow.entities import SpanType

from dependencies.auth import get_user_identity
from penai_mcp.services import penai_api_service, project_service

# These annotations describe the behaviour of our tools to the MCP client.
#  1. readOnlyHint: This tool is intended to read information, not modify plant data.
#  2. destructiveHint: Calling this tool should not destroy or delete data.
#  3. idempotentHint: Repeating the same call is not guaranteed to produce the same result.
#  4. openWorldHint: The tool accesses external/live systems.
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


def register_project_tools(mcp: MCPServer) -> None:

    @mcp.tool(annotations=READ_ONLY)
    @mlflow.trace(span_type=SpanType.TOOL)
    async def list_projects(ctx: Context) -> list[dict[str, Any]]:
        """List the projects the current user can query, with project_id, name and description.

        Use it to show the user their projects when they have not said which project a question is about.
        A project contains one or more plants: do not pick a project from a plant name.
        Show them as clickable options if you can. Never add "Recommended" to a project.
        """
        user_id, auth_token = await get_user_identity(ctx)
        mlflow.update_current_trace(user=user_id)
        projects = await project_service.get_projects_for_user(user_id, auth_token)
        return [
            {"project_id": project.project_id, "project_name": project.project_name, "description": (project.description or "").strip()}
            for project in projects
        ]

    @mcp.tool(annotations=READ_ONLY)
    @mlflow.trace(span_type=SpanType.TOOL)
    async def get_suggested_questions(project_id: int, ctx: Context) -> list[str]:
        """Get suggested starter questions for one project, built from the data it actually has.

        Useful when the user asks what they can ask, or wants ideas to explore a project.

        Args:
            project_id: The project the user named or chose. If you only have its name, get the id from
                list_projects. Never guess it.
        """
        user_id, auth_token = await get_user_identity(ctx)
        mlflow.update_current_trace(user=user_id, tags={"project_id": str(project_id)})
        await project_service.check_project_access(user_id, auth_token, project_id)
        return await penai_api_service.get_suggested_questions(project_id, auth_token)
