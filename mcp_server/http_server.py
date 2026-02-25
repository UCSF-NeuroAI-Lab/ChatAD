#!/usr/bin/env python3
"""
ADNI MCP HTTP Server - Runs the MCP server with streamable HTTP transport.

Can be started two ways:
  1. Directly:  python mcp_server/http_server.py
  2. Via uvicorn (production): uvicorn mcp_server.http_server:app --host 0.0.0.0 --port $PORT
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from mcp_server.server import mcp

# ASGI app for uvicorn / production deployments (serves at /mcp)
app = mcp.streamable_http_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8000))
    print(f"Starting ChatAD MCP Server on http://0.0.0.0:{port}/mcp")
    mcp.run(transport="streamable-http")
