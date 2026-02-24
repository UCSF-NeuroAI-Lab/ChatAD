#!/usr/bin/env python3
"""
ADNI MCP HTTP Server - Runs the MCP server with streamable HTTP transport.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from mcp_server.server import mcp

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Starting ChatAD MCP Server on http://0.0.0.0:{port}/mcp")
    mcp.run(transport="streamable-http")
