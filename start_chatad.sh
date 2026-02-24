#!/bin/bash

cd "$(dirname "$0")"

uv run python mcp_server/http_server.py &
sleep 2
echo ""
echo "Configure ChatGPT MCP with: https://chatad.ngrok.app/mcp"
echo ""
ngrok http --domain=chatad.ngrok.app 8000

