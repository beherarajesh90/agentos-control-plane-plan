"""Tiny stdio MCP server used by tests."""

import os

from mcp.server.mcpserver import MCPServer

srv = MCPServer("echo")


@srv.tool()
def shout(text: str) -> str:
    """Uppercase the text"""
    return text.upper()


@srv.tool()
def whoami() -> str:
    """Return the GREETING env var (proves secrets reach the subprocess)"""
    return os.environ.get("GREETING", "")


if __name__ == "__main__":
    srv.run("stdio")
