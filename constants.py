# =====================================
# App-level static constants
# - PenAI API contract values
# - MCP routes
# - Error messages (other text the model reads is in penai_mcp/prompt.py)
# =====================================

from typing import Literal

# ---------------- PenAI response values ---------------------
API_STATUS_COMPLETED = "completed"
API_STATUS_FAILED = "failed"


# SSE event names emitted by PlantCopilot /query/stream
SSE_EVENT_PROGRESS = "progress"
SSE_EVENT_AGENT_CHUNK = "agent_chunk"
SSE_EVENT_RESULT = "result"
SSE_EVENT_END = "end"
SSE_EVENT_ERROR = "error"


# Contributor tag alert -> status with its meaning (PenAI also sends "0" when the tag has no limits configured)
ALERT_TO_STATUS: dict[str, str] = {
    "0": "green (normal)",
    "1": "yellow (outside benchmark range, within min/max limits)",
    "2": "red (outside min/max limits)",
}
# PenAI sends no contributors for an equipment at 100% health
FULL_HEALTH_NOTE = "Fully healthy (100%), so PenAI lists no contributors."
# PenAI sends only the lowest-health equipment for a plant
PARTIAL_LIST_NOTE = "Shows only the {count} equipment with the lowest health. Other equipment in the plant may not be listed, e.g. those at 100% health."

# Optimax sends -9999 when there is no historical best -> shown as ****
NO_VALUE = -9999
NO_VALUE_TEXT = "****"

# Alert severity -> breach (the up / down arrow of the PenAI UI)
SEVERITY_TO_BREACH: dict[str, str] = {"HH": "high high", "H": "high", "L": "low", "LL": "low low"}

# APC kpi_value key -> name shown in the PenAI UI
APC_KPI_NAMES: dict[str, str] = {
    "cai": "CAI",
    "cti": "CTI",
    "mvu": "MVU",
    "cvpi": "CVPI",
    "mvmm": "MVMM",
    "mvpi": "MVPI",
    "et_on_time": "ET on time %",
}


# ---------------- Agents ---------------------
# Name Claude sees -> PenAI selected_agent value. The plant agent is always plant_copilot to the outside.
AgentName = Literal["all", "plant_copilot", "document", "analyze"]
AGENT_TO_SELECTED_AGENT: dict[str, str] = {
    "all": "all",
    "plant_copilot": "dash",
    "document": "document",
    "analyze": "analyze",
}

# ---------------- Session ---------------------
SESSION_ID_PREFIX = "mcp-"

# ---------------- Clarification ---------------------
# Short ids given to each clarification of one round, in order: c1, c2, ...
CLARIFICATION_ID_PREFIX = "c"
# Used in the answer key when a clarification key part is null (matches PlantCopilot clarification_lookup_key)
CLARIFICATION_NONE_PART = "none"

# ---------------- MCP server routes ---------------------
MCP_PATH = "/mcp"
HEALTH_ROUTE = "/health"
UNAUTHENTICATED_PATHS = frozenset({HEALTH_ROUTE})

# ---------------- Error messages (shown to the model) ---------------------
ERR_NOT_AUTHENTICATED = "Not authenticated: IngeneroX token or user id is missing (local: INGENEROX_AUTH_TOKEN and PENAI_USER_ID in .env; http: Authorization: Bearer <token> and X-User-Id headers)."
ERR_NO_PROJECTS = "This user has no PenAI projects assigned. Ask an administrator for access."
ERR_PROJECT_DENIED = "You do not have access to project {project_id}. Call list_projects to see the projects you can use."
ERR_NO_PENDING_CLARIFICATION = "No pending clarification for this session_id: it was already answered or has expired (24 hours). Ask the question again with ask_penai."
ERR_UNKNOWN_CLARIFICATION = "Unknown clarification_id {clarification_id!r}. Pending: {pending}"
ERR_INVALID_OPTION = "{choice!r} is not an option for {clarification_id}. Options: {options}"
ERR_MISSING_ANSWERS = "Answer every pending clarification in one call. Missing: {missing}"
