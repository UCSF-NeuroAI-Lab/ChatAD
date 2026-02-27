#!/usr/bin/env python3
"""
ChatAD Chat Client - A simple web UI that uses OpenAI function calling
to interact with the MCP server tools (search_datasets, search_docs, etc.).

Usage: uv run uvicorn mcp_server.chat_client:app --port 8001
Then open http://localhost:8001 in your browser.
"""

import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from openai import AzureOpenAI

load_dotenv()

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from mcp_server.server import (
    search_datasets,
    search_docs,
    list_dataset_filters,
    list_categories,
    fetch_pdf,
)

TOOL_FUNCTIONS = {
    "search_datasets": search_datasets,
    "search_docs": search_docs,
    "list_dataset_filters": list_dataset_filters,
    "list_categories": list_categories,
    "fetch_pdf": fetch_pdf,
}

OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_datasets",
            "description": (
                "Search the ADDI catalogue of 322 Alzheimer's and dementia research datasets. "
                "Use when the user wants to find datasets for their research."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural language description of the research topic (e.g. 'genetics and Alzheimer disease')",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Number of results to return (default 10, max 20)",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_docs",
            "description": (
                "Semantic search across ADNI documentation (protocols, policies, consent forms, procedures). "
                "Use for questions about ADNI data sharing, MRI/PET protocols, governance, etc."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural language question about ADNI",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Number of passages to return (default 8, max 20)",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dataset_filters",
            "description": (
                "List all available filter values in the ADDI dataset catalogue "
                "(diseases, study types, data types, biomarkers, access levels, countries)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_categories",
            "description": "List all document categories in the ADNI catalog.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_pdf",
            "description": "Fetch and extract text from an ADNI PDF document by URL.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "Full URL of the PDF document",
                    }
                },
                "required": ["url"],
            },
        },
    },
]

SYSTEM_PROMPT = (
    "You are ChatAD, an Alzheimer's Disease research assistant. You have access to two data sources:\n\n"
    "1. **ADDI Dataset Catalogue**: 322 Alzheimer's and dementia research datasets from the AD Data Initiative. "
    "Use `search_datasets` to find datasets matching research needs. Always include the dataset URL in your response.\n\n"
    "2. **ADNI Documentation**: Official ADNI protocols, policies, consent forms, and procedures. "
    "Use `search_docs` for questions about ADNI.\n\n"
    "Use `list_dataset_filters` to show available diseases, study types, and data types.\n"
    "Always cite sources with URLs. Be concise but thorough."
)

app = FastAPI(title="ChatAD Client")

HTML_PATH = Path(__file__).parent / "chat.html"


def get_openai_client() -> AzureOpenAI:
    api_key = os.getenv("VERSA_OPENAI_API_KEY")
    api_version = os.getenv("VERSA_API_VERSION", "2024-12-01-preview")
    endpoint = os.getenv("VERSA_RESOURCE_ENDPOINT", "https://unified-api.ucsf.edu/general")
    if not api_key:
        raise ValueError("VERSA_OPENAI_API_KEY not set in .env")
    return AzureOpenAI(api_key=api_key, api_version=api_version, azure_endpoint=endpoint)


def call_tool(name: str, arguments: dict) -> str:
    fn = TOOL_FUNCTIONS.get(name)
    if not fn:
        return json.dumps({"error": f"Unknown tool: {name}"})
    try:
        return fn(**arguments)
    except Exception as e:
        return json.dumps({"error": str(e)})


@app.get("/", response_class=HTMLResponse)
async def serve_chat():
    return HTML_PATH.read_text(encoding="utf-8")


@app.post("/api/chat")
async def chat(request: Request):
    body = await request.json()
    user_message = body.get("message", "")
    history = body.get("history", [])

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(history)
    messages.append({"role": "user", "content": user_message})

    client = get_openai_client()
    tool_calls_log = []

    max_rounds = 5
    for _ in range(max_rounds):
        response = client.chat.completions.create(
            model="gpt-4.1-2025-04-14",
            messages=messages,
            tools=OPENAI_TOOLS,
            tool_choice="auto",
        )

        choice = response.choices[0]

        if choice.finish_reason == "tool_calls" or choice.message.tool_calls:
            messages.append(choice.message)
            for tc in choice.message.tool_calls:
                args = json.loads(tc.function.arguments)
                result = call_tool(tc.function.name, args)

                try:
                    result_parsed = json.loads(result)
                except (json.JSONDecodeError, TypeError):
                    result_parsed = result

                tool_calls_log.append({
                    "tool": tc.function.name,
                    "args": args,
                    "result": result_parsed,
                })

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
        else:
            return JSONResponse({
                "response": choice.message.content,
                "tool_calls": tool_calls_log,
            })

    return JSONResponse({
        "response": choice.message.content or "I wasn't able to complete the request.",
        "tool_calls": tool_calls_log,
    })


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
