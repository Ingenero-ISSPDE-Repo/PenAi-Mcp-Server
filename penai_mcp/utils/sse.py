# =====================================
# Server-Sent Events parser
# - read_sse_events(response): yields (event_name, data) per SSE message
# =====================================

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx


async def read_sse_events(response: httpx.Response) -> AsyncIterator[tuple[str | None, Any]]:
    """
    Read an SSE byte stream message by message. data is JSON-decoded when possible, else returned as text.
    Example:
        "event: progress\\ndata: {\\"message\\": \\"...\\"}\\n\\n" -> ("progress", {"message": "..."})
    """
    event_name: str | None = None
    data_lines: list[str] = []

    # Turn the collected lines of one message into (event_name, data)
    def finish_event() -> tuple[str | None, Any]:
        data_text = "\n".join(data_lines)
        try:
            return event_name, json.loads(data_text)
        except ValueError:
            return event_name, data_text

    async for line in response.aiter_lines():
        line = line.rstrip("\r")
        # A blank line ends one message
        if line == "":
            if data_lines or event_name:
                yield finish_event()
            event_name, data_lines = None, []
            continue
        if line.startswith(":"):
            continue  # keep-alive / ping comment
        field_name, _, field_value = line.partition(":")
        field_value = field_value.removeprefix(" ")
        if field_name == "event":
            event_name = field_value
        elif field_name == "data":
            data_lines.append(field_value)

    if data_lines:
        yield finish_event()
