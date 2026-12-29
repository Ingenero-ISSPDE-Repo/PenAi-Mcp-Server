# =====================================
# MCP tool registration
# data tools (PenAI) now; IngeneroX configuration tools get their own module later
# =====================================

from mcp.server.mcpserver import MCPServer

from penai_mcp.tools import project_tools, query_tools


def register_all_tools(mcp: MCPServer) -> None:
    project_tools.register_project_tools(mcp)
    query_tools.register_query_tools(mcp)
