"""Frozen MCP transport loading the same V4b worker schema."""

import runpy
from bridge import configure_worker
from loader import V3

configure_worker()
if __name__ == "__main__":
    runpy.run_path(str(V3 / "mcp_server.py"), run_name="__main__")
