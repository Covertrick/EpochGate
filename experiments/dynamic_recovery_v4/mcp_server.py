"""Expose the same business catalog through the frozen ordinary MCP adapter."""

import runpy
from loader import V3

if __name__ == "__main__":
    runpy.run_path(str(V3 / "mcp_server.py"), run_name="__main__")
