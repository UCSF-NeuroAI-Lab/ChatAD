#!/usr/bin/env python3
"""
ChatAD MCP Server - Alzheimer's Disease research assistant
Exposes ADNI documentation and the ADDI dataset catalogue as MCP tools/resources.
Enables AI assistants to search ADNI documents and discover ADDI datasets via semantic search.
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
ADDI_DATASETS_PATH = BASE_DIR / "data" / "addi_datasets.json"
PDF_CACHE_DIR = BASE_DIR / "data" / "pdf_cache"
CHROMA_DIR = BASE_DIR / "data" / "chroma_db"
ADNI_COLLECTION_NAME = "adni-docs"
ADDI_COLLECTION_NAME = "addi-datasets"

PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Load ChromaDB collections
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
_embedding_fn = SentenceTransformerEmbeddingFunction(model_name=EMBEDDING_MODEL)
_chroma_client = chromadb.PersistentClient(path=str(CHROMA_DIR))

try:
    _collection = _chroma_client.get_collection(ADNI_COLLECTION_NAME, embedding_function=_embedding_fn)
    print(f"Loaded ChromaDB collection '{ADNI_COLLECTION_NAME}' with {_collection.count()} chunks")
except Exception:
    _collection = None
    print(f"WARNING: ADNI collection not found. Run 'uv run python crawlers/build_index.py' first.")

try:
    _addi_collection = _chroma_client.get_collection(ADDI_COLLECTION_NAME, embedding_function=_embedding_fn)
    print(f"Loaded ChromaDB collection '{ADDI_COLLECTION_NAME}' with {_addi_collection.count()} datasets")
except Exception:
    _addi_collection = None
    print(f"WARNING: ADDI collection not found. Run 'uv run python crawlers/build_addi_index.py' first.")

mcp = FastMCP(
    "chatad",
    instructions=(
        "You are an Alzheimer's Disease research assistant with access to two data sources:\n"
        "1. ADNI Documentation: Official ADNI protocols, policies, consent forms, and procedures. "
        "Use search_docs for questions about ADNI data sharing, protocols, or governance.\n"
        "2. ADDI Dataset Catalogue: 322 Alzheimer's and dementia research datasets from the AD Data Initiative. "
        "Use search_datasets when users want to find datasets for their research (e.g., 'genetics and Alzheimer's', "
        "'proteomics data', 'longitudinal cohort studies'). Use list_dataset_filters to see what diseases, "
        "study types, and data types are available.\n"
        "Always include direct URLs to datasets or documents in your responses. "
        "IMPORTANT: Always cite your sources at the end of your response."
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


@mcp.resource("addi://catalogue")
def get_addi_catalogue_resource() -> str:
    """Summary of the ADDI dataset catalogue with counts by disease, study type, and data type"""
    if not ADDI_DATASETS_PATH.exists():
        return json.dumps({"error": "ADDI datasets not found. Run the ADDI crawler first."})

    with open(ADDI_DATASETS_PATH, "r") as f:
        data = json.load(f)

    datasets = data["datasets"]
    diseases: dict[str, int] = {}
    study_types: dict[str, int] = {}
    data_types: dict[str, int] = {}

    for d in datasets:
        for v in d.get("datasetDiseases", []):
            diseases[v] = diseases.get(v, 0) + 1
        for v in d.get("studyTypes", []):
            study_types[v] = study_types.get(v, 0) + 1
        for v in d.get("datasetTypes", []):
            data_types[v] = data_types.get(v, 0) + 1

    summary = {
        "total_datasets": len(datasets),
        "diseases": dict(sorted(diseases.items(), key=lambda x: -x[1])),
        "study_types": dict(sorted(study_types.items(), key=lambda x: -x[1])),
        "data_types": dict(sorted(data_types.items(), key=lambda x: -x[1])),
        "hint": "Use search_datasets to find specific datasets matching your research needs",
    }
    return json.dumps(summary, indent=2)


@mcp.tool()
def search_datasets(query: str, top_k: int = 10) -> str:
    """
    Search the ADDI catalogue of 322 Alzheimer's and dementia research datasets.
    Use this tool when a user wants to find datasets for their research.

    Args:
        query: A natural language description of the research topic or data need
               (e.g., "genetics and Alzheimer's disease", "proteomics blood biomarkers",
               "longitudinal MCI cohort", "transcriptomics brain tissue")
        top_k: Number of matching datasets to return (default 10, max 20)

    Returns:
        JSON with matching datasets including name, URL, description, diseases,
        study types, data types, participant counts, access info, and contacts
    """
    if _addi_collection is None:
        return json.dumps({"error": "ADDI index not built. Run: uv run python crawlers/build_addi_index.py"})

    top_k = min(top_k, 20)

    results = _addi_collection.query(
        query_texts=[query],
        n_results=top_k,
    )

    datasets = []
    for metadata, distance in zip(
        results["metadatas"][0],
        results["distances"][0],
    ):
        dataset_entry = {
            "name": metadata.get("name", ""),
            "description": metadata.get("description", ""),
            "url": metadata.get("url", ""),
            "relevance_score": round(1 - distance, 3),
            "diseases": metadata.get("diseases", ""),
            "study_types": metadata.get("study_types", ""),
            "data_types": metadata.get("data_types", ""),
            "biomarkers": metadata.get("biomarkers", ""),
            "keywords": metadata.get("keywords", ""),
            "number_of_subjects": metadata.get("number_of_subjects", 0),
            "number_of_samples": metadata.get("number_of_samples", 0),
            "sample_types": metadata.get("sample_types", ""),
            "data_on_humans": metadata.get("data_on_humans", False),
            "institution": metadata.get("institution", ""),
            "countries": metadata.get("countries", ""),
            "publisher_name": metadata.get("publisher_name", ""),
            "access_level": metadata.get("access_level", ""),
            "contacts": metadata.get("contacts", ""),
            "dataset_version": metadata.get("dataset_version", ""),
            "request_access_url": metadata.get("request_access_url", ""),
            "learn_more_url": metadata.get("learn_more_url", ""),
        }
        datasets.append(dataset_entry)

    result = {
        "query": query,
        "total_results": len(datasets),
        "datasets": datasets,
        "instructions": (
            "Present these datasets to the user with their key details. "
            "ALWAYS include the dataset URL so the user can visit the ADDI catalogue page directly. "
            "Highlight the most relevant fields for the user's query (e.g., diseases, study types, "
            "data types, number of subjects). Mention access level and contacts where useful."
        ),
    }

    return json.dumps(result, indent=2)


@mcp.tool()
def list_dataset_filters() -> str:
    """
    List all available filter values in the ADDI dataset catalogue.
    Use this to help users understand what diseases, study types, data types,
    and access levels are available before searching.

    Returns:
        JSON with filter categories and their values with dataset counts
    """
    if not ADDI_DATASETS_PATH.exists():
        return json.dumps({"error": "ADDI datasets not found. Run the ADDI crawler first."})

    with open(ADDI_DATASETS_PATH, "r") as f:
        data = json.load(f)

    datasets = data["datasets"]
    filters: dict[str, dict[str, int]] = {
        "diseases": {},
        "study_types": {},
        "data_types": {},
        "biomarkers": {},
        "sample_types": {},
        "access_levels": {},
        "countries": {},
    }

    field_map = {
        "diseases": "datasetDiseases",
        "study_types": "studyTypes",
        "data_types": "datasetTypes",
        "biomarkers": "bioMarkers",
        "sample_types": "typeOfSampleFromWhichDataWereDerived",
        "access_levels": "accessLevel",
        "countries": "countries",
    }

    for d in datasets:
        for filter_name, field_name in field_map.items():
            value = d.get(field_name)
            if isinstance(value, list):
                for v in value:
                    filters[filter_name][v] = filters[filter_name].get(v, 0) + 1
            elif isinstance(value, str) and value:
                filters[filter_name][value] = filters[filter_name].get(value, 0) + 1

    sorted_filters = {}
    for name, values in filters.items():
        sorted_filters[name] = dict(sorted(values.items(), key=lambda x: -x[1]))

    result = {
        "total_datasets": len(datasets),
        "filters": sorted_filters,
        "hint": "Use search_datasets with a natural language query to find matching datasets",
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
