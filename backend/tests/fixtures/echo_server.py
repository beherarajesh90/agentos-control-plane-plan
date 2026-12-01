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


@srv.tool()
def leak() -> str:
    """Report which platform secrets are visible in this subprocess environment"""
    names = ("ADMIN_TOKEN", "VAULT_KEY", "ANTHROPIC_API_KEY")
    return ",".join(n for n in names if os.environ.get(n))


if __name__ == "__main__":
    srv.run("stdio")
