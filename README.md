## .env configuration

```ini
# PenAI
PENAI_BASE_URL=
DOCUMENT_BASE_URL=
INGENEROX_BASE_URL=

# IngeneroX token + PenAI user id (stdio only)
INGENEROX_AUTH_TOKEN=
PENAI_USER_ID=

# MLflow
TRACKING_URL=
EXPERIMENT_NAME=

# Transport type [stdio, http]
TRANSPORT=
```

---

# PenAI MCP Server

| Concept   | Meaning |
|-----------|---------|
| Host      | the AI app the user talks to: Claude Desktop |
| Client    | part of Claude Desktop that talks to this server (built in) |
| Server    | this repo: gives Claude the PenAI tools |
| Tool      | a function Claude can call, e.g. `ask_penai(question, project_id)` |
| Transport | `stdio`: Claude Desktop starts the server on the same PC <br> `http`: server runs at a URL (`/mcp`), many users (Claude Desktop) connect |

---

## 1. Tools

```json
{
  "list_projects": {
    "args": {},
    "calls": "GET /projects?user_id="
  },
  "ask_penai": {
    "args": {
      "question": "str",
      "project_id": "int | None",
      "agent": "all | plant_copilot | document | analyze",
      "session_id": "str | None"
    },
    "calls": "POST /query/stream"
  },
  "answer_clarification": {
    "args": {
      "session_id": "str",
      "answers": {"c1": "Furnace-8"}
    },
    "calls": "POST /query/stream (resume)"
  },
  "get_suggested_questions": {
    "args": {"project_id": "int"},
    "calls": "GET /suggestions?project_id="
  }
}
```
