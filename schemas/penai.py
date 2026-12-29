# =====================================
# PenAI / PlantCopilot API contract
# Mirrors plant-copilot-master/schemas/api.py. Unknown fields are kept (extra="allow")
# so a new backend field never breaks the MCP server.
# =====================================

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


# Base for every PenAI response model: keeps unknown fields instead of failing
class PenAIResponseModel(BaseModel):
    model_config = ConfigDict(extra="allow")


# ---------------- /query/stream ---------------------
class QueryPayload(BaseModel):
    question: str
    session_id: str
    user_id: str
    project_id: int
    selected_agent: str = "all"
    clarification_answer: dict[str, Any] = Field(default_factory=dict)


class TaskResponse(PenAIResponseModel):
    agent: str | None = None
    status: str | None = None  # completed | failed | data_not_found
    type: str | None = None
    response: Any = None
    error: str | None = None


class ClarificationOption(PenAIResponseModel):
    label: Any = None
    value: Any = None


class Clarification(PenAIResponseModel):
    keys: list[list[Any]] = Field(default_factory=list)  # [[tool, field, original_word], ...]
    agents: list[str] = Field(default_factory=list)
    field: str | None = None
    question: str | None = None
    options: list[ClarificationOption] = Field(default_factory=list)


class QueryResult(PenAIResponseModel):
    api_status: str
    result: list[TaskResponse] = Field(default_factory=list)
    clarification: list[Clarification] = Field(default_factory=list)
    follow_up: list[str] = Field(default_factory=list)
    error: str | None = None


# ---------------- /projects ---------------------
class ProjectItem(PenAIResponseModel):
    project_id: int
    project_name: str | None = None
    description: str | None = None


class ProjectListResponse(PenAIResponseModel):
    api_status: str
    projects: list[ProjectItem] = Field(default_factory=list)


# ---------------- /suggestions ---------------------
class SuggestionResponse(PenAIResponseModel):
    api_status: str
    suggested_questions: list[str] = Field(default_factory=list)
