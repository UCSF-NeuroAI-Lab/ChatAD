# ChatAD

An MCP (Model Context Protocol) server that gives AI assistants access to the full corpus of ADNI (Alzheimer's Disease Neuroimaging Initiative) documentation. Ask ChatGPT, Claude, or any MCP-compatible client questions about ADNI protocols, data sharing policies, MRI/PET procedures, consent forms, and more — and get answers grounded in the official documents, with citations.

## How it works

```
                                         ┌─────────────────────────────┐
                                         │  AI Client (ChatGPT, etc.) │
                                         └─────────────┬──────────────┘
                                                       │ MCP protocol
                                                       │ (streamable HTTP)
                                                       ▼
┌──────────────┐     ┌──────────────┐     ┌─────────────────────────────┐
│ ADNI Website │────▶│  Crawl +     │────▶│       MCP Server            │
│ (PDFs, docs) │     │  Index       │     │  ┌───────────────────────┐  │
└──────────────┘     │              │     │  │ search_docs (semantic)│  │
                     │  1. Crawl    │     │  │ fetch_pdf (full text) │  │
                     │  2. Curate   │     │  │ list_categories       │  │
                     │  3. Extract  │     │  └───────────┬───────────┘  │
                     │  4. Embed    │     │              │              │
                     └──────────────┘     │  ┌───────────▼───────────┐  │
                                          │  │   ChromaDB (vectors)  │  │
                                          │  │  1,963 chunks from    │  │
                                          │  │  296 ADNI PDFs        │  │
                                          │  └───────────────────────┘  │
                                          └─────────────────────────────┘
```

## Quick start

```bash
# 1. Install dependencies
uv sync

# 2. Build the vector index (downloads and indexes all ADNI PDFs)
uv run python crawlers/build_index.py

# 3. Start the server
chatad                    # if you set up the alias
# or
./start_chatad.sh         # starts server + ngrok tunnel
# or
uv run python mcp_server/http_server.py   # local only, no tunnel
```

The server starts on `http://localhost:8000/mcp`. To use with ChatGPT, expose it via ngrok and add the URL as an MCP connector.

## Project structure

```
ChatAD/
├── mcp_server/
│   ├── server.py            # MCP server — tools, resources, ChromaDB queries
│   └── http_server.py       # HTTP entry point (streamable HTTP transport)
├── crawlers/
│   ├── adni.py              # Step 1: Crawl ADNI website via Firecrawl API
│   ├── adni_curate.py       # Step 2: Organize documents by category
│   └── build_index.py       # Step 3: Extract PDFs, chunk, embed into ChromaDB
├── results/
│   └── adni.json            # Curated document catalog (302 documents by category)
├── data/
│   ├── adni_raw.json        # Raw crawl output (331 documents)
│   ├── pdf_cache/           # Extracted PDF text (cached, gitignored)
│   └── chroma_db/           # Vector index (committed, rebuilt by build_index.py when needed)
├── Dockerfile               # Production container (Railway / any cloud)
├── railway.json             # Railway deployment config
├── Procfile                 # Process definition for PaaS platforms
├── start_chatad.sh          # Launch server + ngrok tunnel (local dev)
├── start_http_server.sh     # Launch server only (local dev)
└── pyproject.toml           # Dependencies
```

## Pipeline

The system has three phases: **crawl**, **curate**, and **index**. These run offline to build the data. The MCP server then serves it at runtime.

### Phase 1: Crawl (`crawlers/adni.py`)

Uses the [Firecrawl API](https://firecrawl.dev) to exhaustively crawl the ADNI website at `https://adni.loni.usc.edu`:

1. **Map** the entire site (~800 pages discovered)
2. **Scrape** key documentation pages and extract markdown
3. **Parse** markdown to find all document links (PDFs, DOCX, DOC) with their link text
4. **Deduplicate** and filter out publications
5. **Output** `data/adni_raw.json` — 331 documents with URLs, titles, and file types

```bash
uv run python crawlers/adni.py
# Requires FIRECRAWL_API_KEY in .env
# Cost: ~60 Firecrawl credits
```

### Phase 2: Curate (`crawlers/adni_curate.py`)

Organizes the raw crawl output into a structured catalog:

1. **Match** documents against the ADNI website's documentation structure
2. **Categorize** into MRI Protocols, PET Protocols, Clinical Protocols, Consent Forms, Policies & Procedures, Biospecimen Protocols
3. **Skip** meeting notes and non-document content
4. **Output** `results/adni.json` — 302 documents organized hierarchically

```bash
uv run python crawlers/adni_curate.py
```

### Phase 3: Index (`crawlers/build_index.py`)

Builds the semantic search index that powers the MCP server:

1. **Download** all 302 PDFs (with caching in `data/pdf_cache/`)
2. **Extract** text from each PDF using PyPDF2
3. **Chunk** into overlapping segments (~800 words, 150-word overlap)
4. **Embed** using `all-MiniLM-L6-v2` via sentence-transformers (runs locally, no API key)
5. **Store** in ChromaDB persistent collection at `data/chroma_db/`

```bash
uv run python crawlers/build_index.py
# Downloads ~300 PDFs on first run (cached afterwards)
# Generates embeddings for ~1,963 chunks
# Takes ~2 minutes first time, ~10 seconds on subsequent runs (PDFs cached)
```

## MCP server

The server exposes three tools and five resources over the MCP protocol.

### Tools

| Tool | Description |
|------|-------------|
| `search_docs(query, top_k=8)` | Semantic search across all ADNI document content. Returns the most relevant passages with source URLs. This is the primary tool — it answers most questions in a single call. |
| `fetch_pdf(url)` | Download and extract full text from a specific ADNI PDF. Use when `search_docs` passages aren't enough and you need the complete document. |
| `list_categories()` | List all document categories (MRI Protocols, PET Protocols, etc.) with counts and subcategories. |

### Resources

| Resource URI | Description |
|-------------|-------------|
| `adni://catalog` | Complete document catalog as JSON |
| `adni://mri-protocols` | MRI protocol documents |
| `adni://pet-protocols` | PET protocol documents |
| `adni://clinical-protocols` | Clinical protocol documents |
| `adni://consent-forms` | Consent form documents |

### Transport

The server supports two transports:

- **Streamable HTTP** (default for `http_server.py`) — required by ChatGPT and modern MCP clients. Endpoint: `/mcp`
- **stdio** (default for `server.py`) — for local clients like Cursor IDE

## Cloud deployment (Railway)

Deploy to Railway for a permanent public URL — no ngrok required.

### First-time setup

```bash
# Install Railway CLI
npm i -g @railway/cli

# Login and create project
railway login
railway init

# Deploy
railway up
```

Railway will build the Docker image and start the server. The ChromaDB vector index is committed to the repo, so there is no need to rebuild it during deployment. The `Dockerfile` and `railway.json` are already configured.

### After deployment

1. In Railway dashboard, go to your service **Settings > Networking > Generate Domain** to get a public URL (e.g. `chatad.up.railway.app`)
2. Use `https://<your-domain>/mcp` as the MCP endpoint

Subsequent deploys (`railway up` or git push if you connect your repo) are fast — just code + index copied into the image.

### Custom domain (optional)

In Railway **Settings > Networking > Custom Domain**, add your own domain (e.g. `mcp.yourdomain.com`) and configure the DNS CNAME as instructed.

## Connecting to ChatGPT

1. Deploy to Railway (see above), or start locally with ngrok:
   ```bash
   ./start_chatad.sh
   ```

2. In ChatGPT, go to **Settings > MCP Servers > Add**

3. Configure:
   - **Name**: ChatAD
   - **MCP Server URL**: `https://<your-railway-domain>/mcp` (or `https://chatad.ngrok.app/mcp` for local)
   - **Authentication**: No Auth

4. Start a new chat and ask any ADNI question. ChatGPT will call `search_docs` to find relevant passages and answer with citations.

## Connecting to Cursor

Add to your Cursor MCP settings (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "adni-docs": {
      "command": "uv",
      "args": ["run", "python", "mcp_server/server.py"],
      "cwd": "/path/to/ChatAD"
    }
  }
}
```

## Environment variables

| Variable | Required | Description |
|----------|----------|-------------|
| `FIRECRAWL_API_KEY` | Only for crawling | API key from [firecrawl.dev](https://firecrawl.dev) |
| `PORT` | No | Server port (default: 8000) |

## Dependencies

- `mcp` — Model Context Protocol SDK
- `chromadb` — Vector database for semantic search
- `sentence-transformers` — Local embedding model (`all-MiniLM-L6-v2`)
- `PyPDF2` — PDF text extraction
- `requests` — HTTP client for PDF downloads
- `firecrawl-py` — Web crawling API (only needed for re-crawling)
- `uvicorn` / `fastapi` — HTTP server

## Rebuilding the index

If ADNI publishes new documents:

```bash
# Re-crawl the website
uv run python crawlers/adni.py

# Re-curate the catalog
uv run python crawlers/adni_curate.py

# Rebuild the vector index
uv run python crawlers/build_index.py

# Restart the server
```
