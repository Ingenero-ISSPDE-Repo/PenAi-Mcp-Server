# =====================================
# Projects a user can access (cached per user) and access checks
# =====================================

import time

import mlflow
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import SecretStr

import constants
from config import app_settings
from penai_mcp.services import penai_api_service
from schemas.penai import ProjectItem

# user_id -> (time the list was fetched, project list)
projects_cache: dict[str, tuple[float, list[ProjectItem]]] = {}


@mlflow.trace
async def get_projects_for_user(user_id: str, auth_token: SecretStr) -> list[ProjectItem]:
    """Projects of this user from PenAI /projects, cached for PROJECTS_CACHE_TTL seconds."""
    cached = projects_cache.get(user_id)
    # If cached data exists and has not expired, return it.
    if cached and time.monotonic() - cached[0] < app_settings.APP.PROJECTS_CACHE_TTL:
        return cached[1]
    #  Otherwise, call PenAI API to fetch the latest project list.
    projects = await penai_api_service.get_user_projects(user_id, auth_token)
    # Save the fetched projects and current time in cache.
    projects_cache[user_id] = (time.monotonic(), projects)
    return projects


@mlflow.trace
async def check_project_access(user_id: str, auth_token: SecretStr, project_id: int) -> None:
    """
    Checks that the project is in the user's project list, before the question is sent to PenAI.
    Not in the list -> ToolError "You do not have access to project ...".
    """
    projects = await get_projects_for_user(user_id, auth_token)
    if not projects:
        raise ToolError(constants.ERR_NO_PROJECTS)
    if all(project.project_id != project_id for project in projects):
        raise ToolError(constants.ERR_PROJECT_DENIED.format(project_id=project_id))
