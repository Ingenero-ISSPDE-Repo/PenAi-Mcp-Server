# =====================================
# Pending HITL Clarifications

# When Penai needs clarification from the user, it pauses execution and waits for the user's answer.

# Penai stores the paused workflow in Redis. This MCP server stores the question and available options in memory
# so it can understand which option the user selected later.

# Note: This works with one running server. If we run multiple server instances, we should move this storage to Redis.
# =====================================

import time
from collections import OrderedDict
from typing import Any

import constants
from config import app_settings
from schemas.penai import Clarification

# Temporary in-memory storage for pending clarifications. Each entry is identified by (user_id, session_id),
# so one user's clarification does not get mixed up with another user's clarification.
# Example entry:
#   ("101", "ab12...") -> {
#       "question": "How to optimize furnace feed?",
#       "project_id": 114,
#       "selected_agent": "all",
#       "clarifications": {"c1": Clarification(...), "c2": Clarification(...)},
#       "saved_at": 12345.6,
#   }
pending_clarifications: OrderedDict[tuple[str, str], dict[str, Any]] = OrderedDict()


def remove_expired_clarifications() -> None:
    """Remove clarifications older than CLARIFICATION_TTL. The oldest entry is always first."""
    oldest_allowed = time.monotonic() - app_settings.APP.CLARIFICATION_TTL
    while pending_clarifications and next(iter(pending_clarifications.values()))["saved_at"] < oldest_allowed:
        pending_clarifications.popitem(last=False)


def save_pending_clarification(user_id: str, session_id: str, question: str, project_id: int, selected_agent: str, clarifications: list[Clarification]) -> list[str]:
    """
    Save pending clarification details in memory.
    When PlantCopilot asks the user for additional information, we save the question, project, agent and clarification options.
    We also generate IDs so that when the user selects an option, we can identify which clarification they are answering.
    """

    # Generate an ID for each clarification. Example: 2 clarifications -> ["c1", "c2"]
    clarification_ids = [f"{constants.CLARIFICATION_ID_PREFIX}{index}" for index in range(1, len(clarifications) + 1)]
    # Create a unique key for this user's session.
    key = (user_id, session_id)
    # Save the clarification details against the user/session. zip() connects each generated ID with its corresponding clarification.
    pending_clarifications[key] = {
        "question": question,
        "project_id": project_id,
        "selected_agent": selected_agent,
        "clarifications": dict(zip(clarification_ids, clarifications, strict=True)),
        "saved_at": time.monotonic(),
    }

    # Move this session to the end of the OrderedDict. This helps us track the order in which sessions were updated.
    pending_clarifications.move_to_end(key)

    # PenAI forgets a paused question after 24 hours, so drop the expired ones here too.
    remove_expired_clarifications()

    # Keep the storage within the configured size limit. If the limit is exceeded, remove the oldest entry.
    while len(pending_clarifications) > app_settings.APP.MAX_PENDING_CLARIFICATIONS:
        pending_clarifications.popitem(last=False)

    # Return the generated IDs so they can be used in the response.
    return clarification_ids
