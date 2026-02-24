#!/usr/bin/env python3
"""
ADNI MCP Server - Exposes ADNI documentation catalog and PDF content as MCP resources
Enables AI assistants to search and retrieve ADNI documents via semantic (vector) search
"""

import os
import json
import hashlib
import requests
from pathlib import Path
from urllib.parse import unquote, quote
from PyPDF2 import PdfReader
from io import BytesIO

os.environ["ANONYMIZED_TELEMETRY"] = "false"
import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction
from mcp.server.fastmcp import FastMCP

# Paths
BASE_DIR = Path(__file__).parent.parent
CATALOG_PATH = BASE_DIR / "results" / "adni.json"
PDF_CACHE_DIR = BASE_DIR / "data" / "pdf_cache"
CHROMA_DIR = BASE_DIR / "data" / "chroma_db"
COLLECTION_NAME = "adni-docs"

PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Load ChromaDB collection (built by crawlers/build_index.py)
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
_embedding_fn = SentenceTransformerEmbeddingFunction(model_name=EMBEDDING_MODEL)
_chroma_client = chromadb.PersistentClient(path=str(CHROMA_DIR))
try:
    _collection = _chroma_client.get_collection(COLLECTION_NAME, embedding_function=_embedding_fn)
    print(f"Loaded ChromaDB collection '{COLLECTION_NAME}' with {_collection.count()} chunks")
except Exception:
    _collection = None
    print(f"WARNING: ChromaDB collection not found. Run 'uv run python crawlers/build_index.py' first.")

mcp = FastMCP(
    "adni-docs",
    instructions=(
        "You are an ADNI (Alzheimer's Disease Neuroimaging Initiative) documentation assistant. "
        "For ANY question about ADNI — including data sharing, data use agreements, policies, "
        "protocols, imaging procedures, consent, governance, or study design — use search_docs "
        "to find relevant content from official ADNI documents. The search returns actual document "
        "passages, so you can answer directly from them. Use fetch_pdf only if you need the full "
        "document beyond what search_docs returns. Never answer ADNI questions from general knowledge alone. "
        "IMPORTANT: Always cite your sources at the end of your response with document title and URL."
    ),
    host="0.0.0.0",
    port=int(os.environ.get("PORT", 8000)),
)

# Resources (for Cursor to browse)
@mcp.resource("adni://catalog")
def get_catalog_resource() -> str:
    """Complete ADNI document catalog"""
    with open(CATALOG_PATH, 'r') as f:
        catalog = json.load(f)
    return json.dumps(catalog, indent=2)

@mcp.resource("adni://mri-protocols")
def get_mri_protocols_resource() -> str:
    """MRI protocol documents"""
    with open(CATALOG_PATH, 'r') as f:
        catalog = json.load(f)
    
    filtered = {
        "category": "MRI Protocols",
        "documents": catalog.get("documents_by_category", {}).get("MRI Protocols", {})
    }
    return json.dumps(filtered, indent=2)

@mcp.resource("adni://pet-protocols")
def get_pet_protocols_resource() -> str:
    """PET protocol documents"""
    with open(CATALOG_PATH, 'r') as f:
        catalog = json.load(f)
    
    filtered = {
        "category": "PET Protocols",
        "documents": catalog.get("documents_by_category", {}).get("PET Protocols", {})
    }
    return json.dumps(filtered, indent=2)

@mcp.resource("adni://clinical-protocols")
def get_clinical_protocols_resource() -> str:
    """Clinical protocol documents"""
    with open(CATALOG_PATH, 'r') as f:
        catalog = json.load(f)
    
    filtered = {
        "category": "Clinical Protocols",
        "documents": catalog.get("documents_by_category", {}).get("Clinical Protocols", {})
    }
    return json.dumps(filtered, indent=2)

@mcp.resource("adni://consent-forms")
def get_consent_forms_resource() -> str:
    """Consent form documents"""
    with open(CATALOG_PATH, 'r') as f:
        catalog = json.load(f)
    
    filtered = {
        "category": "Consent Forms",
        "documents": catalog.get("documents_by_category", {}).get("Consent Forms", {})
    }
    return json.dumps(filtered, indent=2)

# Tools (for agents to call)

@mcp.tool()
def search_docs(query: str, top_k: int = 8) -> str:
    """
    Semantic search across all ADNI documentation content.
    ALWAYS use this tool for ANY question about ADNI — including data sharing, data use agreements,
    policies, protocols, consent, governance, MRI/PET procedures, biospecimen handling, and more.
    Returns the most relevant passages from official ADNI PDFs so you can answer directly.
    
    Args:
        query: A natural language question or search query (e.g., "can I share ADNI data publicly?",
               "what MRI sequences are used in ADNI3?", "lumbar puncture protocol")
        top_k: Number of relevant passages to return (default 8, max 20)
    
    Returns:
        JSON containing relevant document passages with source citations
    """
    if _collection is None:
        return json.dumps({"error": "Vector index not built. Run: uv run python crawlers/build_index.py"})

    top_k = min(top_k, 20)

    results = _collection.query(
        query_texts=[query],
        n_results=top_k,
    )

    passages = []
    seen_sources = {}
    for doc_text, metadata, distance in zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    ):
        url = metadata.get("url", "")
        title = metadata.get("title", "")
        source_key = url

        if source_key not in seen_sources:
            seen_sources[source_key] = {"title": title, "url": url}

        passages.append({
            "content": doc_text,
            "title": title,
            "url": url,
            "category": metadata.get("category", ""),
            "relevance_score": round(1 - distance, 3),
        })

    sources = [
        {"title": s["title"], "url": s["url"]}
        for s in seen_sources.values()
    ]

    result = {
        "query": query,
        "passages": passages,
        "sources": sources,
        "instructions": (
            "Answer the user's question based on the passages above. "
            "IMPORTANT: At the end of your response, cite every source document "
            "with its title and full URL from the 'sources' list."
        ),
    }

    return json.dumps(result, indent=2)


@mcp.tool()
def list_categories() -> str:
    """
    List all available document categories in the ADNI catalog.
    Use this to discover what types of documents are available.
    
    Returns:
        JSON containing category names and document counts
    """
    with open(CATALOG_PATH, 'r') as f:
        catalog = json.load(f)
    
    categories = {}
    for category, subcats in catalog.get("documents_by_category", {}).items():
        if isinstance(subcats, dict):
            count = sum(len(docs) for docs in subcats.values() if isinstance(docs, list))
            subcategories = list(subcats.keys())
        elif isinstance(subcats, list):
            count = len(subcats)
            subcategories = []
        else:
            count = 0
            subcategories = []
        
        categories[category] = {
            "document_count": count,
            "subcategories": subcategories
        }
    
    result = {
        "total_categories": len(categories),
        "categories": categories,
        "hint": "Use search_docs to find specific content within these categories"
    }
    
    return json.dumps(result, indent=2)


@mcp.tool()
def fetch_pdf(url: str) -> str:
    """
    Fetch and extract text content from an ADNI PDF document.
    
    Args:
        url: The full URL of the PDF document from the catalog
    
    Returns:
        JSON containing the PDF text content with citation
    """
    with open(CATALOG_PATH, 'r') as f:
        catalog = json.load(f)
    
    return fetch_pdf_content(url, catalog)

def fetch_pdf_content(url: str, catalog: dict) -> str:
    """Fetch and extract PDF text content with caching"""
    
    # Find document metadata from catalog
    doc_info = None
    for doc in catalog.get("documents", []):
        if doc.get("url") == url:
            doc_info = doc
            break
    
    # Generate cache filename from URL hash
    url_hash = hashlib.md5(url.encode()).hexdigest()
    cache_file = PDF_CACHE_DIR / f"{url_hash}.txt"
    
    # Check cache first
    if cache_file.exists():
        with open(cache_file, 'r', encoding='utf-8') as f:
            cached_content = f.read()
        
        # Return first 50,000 chars to avoid huge responses
        content_preview = cached_content[:50000]
        if len(cached_content) > 50000:
            content_preview += f"\n\n[... Content truncated. Full document has {len(cached_content)} characters ...]"
        
        citation = f"Source: {doc_info.get('ai_title', url)} - {url}" if doc_info else f"Source: {url}"
        result = {
            "title": doc_info.get("ai_title", "") if doc_info else "",
            "url": url,
            "cached": True,
            "content": content_preview,
            "citation": citation,
            "instructions": f"You MUST cite this document in your response. Include: {citation}",
        }
        return json.dumps(result, indent=2)
    
    try:
        response = requests.get(url, timeout=60, stream=True)
        response.raise_for_status()
        
        pdf_file = BytesIO(response.content)
        reader = PdfReader(pdf_file)
        
        text_content = []
        max_pages = min(20, len(reader.pages))
        
        for page_num in range(max_pages):
            page = reader.pages[page_num]
            text = page.extract_text()
            if text.strip():
                text_content.append(f"[Page {page_num + 1}]\n{text}")
        
        full_text = "\n\n".join(text_content)
        
        if len(reader.pages) > max_pages:
            full_text += f"\n\n[... Showing first {max_pages} of {len(reader.pages)} pages ...]"
        
        with open(cache_file, 'w', encoding='utf-8') as f:
            f.write(full_text)
        
        content_preview = full_text[:50000]
        if len(full_text) > 50000:
            content_preview += f"\n\n[... Content truncated. Full document has {len(full_text)} characters ...]"
        
        citation = f"Source: {doc_info.get('ai_title', url)} - {url}" if doc_info else f"Source: {url}"
        result = {
            "title": doc_info.get("ai_title", "") if doc_info else "",
            "url": url,
            "cached": False,
            "pages": len(reader.pages),
            "pages_extracted": max_pages,
            "content": content_preview,
            "citation": citation,
            "instructions": f"You MUST cite this document in your response. Include: {citation}",
        }
        return json.dumps(result, indent=2)
        
    except Exception as e:
        return json.dumps({
            "error": f"Failed to fetch PDF: {str(e)}",
            "url": url
        })

if __name__ == "__main__":
    import sys
    transport = sys.argv[1] if len(sys.argv) > 1 else "stdio"
    mcp.run(transport=transport)
