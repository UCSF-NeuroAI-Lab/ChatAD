#!/usr/bin/env python3
"""
Build a ChromaDB vector index from ADNI PDF documents.
Downloads PDFs, extracts text, chunks it, and generates embeddings.

Usage: uv run python crawlers/build_index.py
"""

import json
import hashlib
import os
import sys
import time
from pathlib import Path
from io import BytesIO

os.environ["ANONYMIZED_TELEMETRY"] = "false"
import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction
import requests
from PyPDF2 import PdfReader

BASE_DIR = Path(__file__).parent.parent
CATALOG_PATH = BASE_DIR / "results" / "adni.json"
PDF_CACHE_DIR = BASE_DIR / "data" / "pdf_cache"
CHROMA_DIR = BASE_DIR / "data" / "chroma_db"
COLLECTION_NAME = "adni-docs"

CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
EMBEDDING_MODEL = "all-MiniLM-L6-v2"


def load_catalog():
    with open(CATALOG_PATH, "r") as f:
        return json.load(f)


def collect_documents(catalog):
    """Collect all PDF/DOCX documents with their category metadata."""
    docs = []

    for category, subcats in catalog.get("documents_by_category", {}).items():
        if isinstance(subcats, dict):
            for subcat, doc_list in subcats.items():
                if isinstance(doc_list, list):
                    for doc in doc_list:
                        if isinstance(doc, dict) and doc.get("file_extension") == "pdf":
                            doc["_category"] = category
                            doc["_subcategory"] = subcat
                            docs.append(doc)
        elif isinstance(subcats, list):
            for doc in subcats:
                if isinstance(doc, dict) and doc.get("file_extension") == "pdf":
                    doc["_category"] = category
                    doc["_subcategory"] = ""
                    docs.append(doc)

    for doc in catalog.get("uncategorized", {}).get("documents", []):
        if isinstance(doc, dict) and doc.get("file_extension") == "pdf":
            doc["_category"] = "Uncategorized"
            doc["_subcategory"] = ""
            docs.append(doc)

    return docs


def extract_pdf_text(url: str) -> str | None:
    """Download and extract text from a PDF, with caching."""
    url_hash = hashlib.md5(url.encode()).hexdigest()
    cache_file = PDF_CACHE_DIR / f"{url_hash}.txt"

    if cache_file.exists():
        return cache_file.read_text(encoding="utf-8")

    try:
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()

        reader = PdfReader(BytesIO(resp.content))
        pages_text = []
        for i, page in enumerate(reader.pages):
            text = page.extract_text()
            if text and text.strip():
                pages_text.append(text)

        if not pages_text:
            return None

        full_text = "\n\n".join(pages_text)
        cache_file.write_text(full_text, encoding="utf-8")
        return full_text

    except Exception as e:
        print(f"  Failed: {e}")
        return None


def chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Split text into overlapping word-based chunks."""
    words = text.split()
    if len(words) <= chunk_size:
        return [text]

    chunks = []
    start = 0
    while start < len(words):
        end = start + chunk_size
        chunk = " ".join(words[start:end])
        chunks.append(chunk)
        start += chunk_size - overlap

    return chunks


def build_index():
    print(f"Loading catalog from {CATALOG_PATH}")
    catalog = load_catalog()

    print("Collecting PDF documents...")
    documents = collect_documents(catalog)
    print(f"Found {len(documents)} PDFs to index")

    PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Loading embedding model: {EMBEDDING_MODEL}")
    embedding_fn = SentenceTransformerEmbeddingFunction(model_name=EMBEDDING_MODEL)

    client = chromadb.PersistentClient(path=str(CHROMA_DIR))

    try:
        client.delete_collection(COLLECTION_NAME)
    except Exception:
        pass
    collection = client.create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
        embedding_function=embedding_fn,
    )

    all_ids = []
    all_documents = []
    all_metadatas = []
    total_chunks = 0
    failed = 0

    for i, doc in enumerate(documents):
        url = doc.get("url", "")
        title = doc.get("ai_title") or doc.get("title", "")
        category = doc.get("_category", "")
        subcategory = doc.get("_subcategory", "")

        print(f"[{i + 1}/{len(documents)}] {title[:60]}...", end=" ", flush=True)

        text = extract_pdf_text(url)
        if not text:
            print("SKIP (no text)")
            failed += 1
            continue

        chunks = chunk_text(text)
        print(f"{len(chunks)} chunks")

        for j, chunk in enumerate(chunks):
            chunk_id = f"{hashlib.md5(url.encode()).hexdigest()}_{j}"
            all_ids.append(chunk_id)
            all_documents.append(chunk)
            all_metadatas.append({
                "url": url,
                "title": title,
                "category": category,
                "subcategory": subcategory,
                "chunk_index": j,
                "total_chunks": len(chunks),
            })

        total_chunks += len(chunks)

    print(f"\nGenerating embeddings for {total_chunks} chunks...")
    start_time = time.time()

    batch_size = 500
    for batch_start in range(0, len(all_ids), batch_size):
        batch_end = batch_start + batch_size
        batch_docs = all_documents[batch_start:batch_end]
        batch_ids = all_ids[batch_start:batch_end]
        batch_meta = all_metadatas[batch_start:batch_end]

        collection.add(
            ids=batch_ids,
            documents=batch_docs,
            metadatas=batch_meta,
        )
        print(f"  Added batch {batch_start // batch_size + 1} ({len(batch_ids)} chunks)")

    elapsed = time.time() - start_time
    print(f"\nDone! Indexed {total_chunks} chunks from {len(documents) - failed}/{len(documents)} PDFs in {elapsed:.1f}s")
    print(f"ChromaDB stored at: {CHROMA_DIR}")
    print(f"Failed/skipped: {failed}")


if __name__ == "__main__":
    build_index()
