#!/usr/bin/env python3
"""
Build a ChromaDB vector index from ADDI dataset metadata.
Each dataset gets a single entry with combined searchable text
(name + description + keywords + diseases + study types + data types)
and all structured metadata stored alongside for retrieval.

Usage: uv run python crawlers/build_addi_index.py
"""

import json
import os
import time
from pathlib import Path

os.environ["ANONYMIZED_TELEMETRY"] = "false"
import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

BASE_DIR = Path(__file__).parent.parent
DATASETS_PATH = BASE_DIR / "data" / "addi_datasets.json"
CHROMA_DIR = BASE_DIR / "data" / "chroma_db"
COLLECTION_NAME = "addi-datasets"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"

MAX_DESCRIPTION_WORDS = 300


def load_datasets():
    with open(DATASETS_PATH, "r") as f:
        data = json.load(f)
    return data["datasets"]


def build_searchable_text(dataset: dict) -> str:
    """Combine key fields into a single text for embedding."""
    parts = []

    name = dataset.get("name", "")
    if name:
        parts.append(name)

    description = dataset.get("description", "")
    if description:
        words = description.split()
        if len(words) > MAX_DESCRIPTION_WORDS:
            description = " ".join(words[:MAX_DESCRIPTION_WORDS])
        parts.append(description)

    for field in ("keywords", "datasetDiseases", "studyTypes", "datasetTypes", "bioMarkers"):
        values = dataset.get(field, [])
        if values:
            parts.append(", ".join(values))

    institution = dataset.get("institution", "")
    if institution:
        parts.append(institution)

    return "\n".join(parts)


def build_metadata(dataset: dict) -> dict:
    """Extract metadata fields to store alongside the embedding.
    ChromaDB metadata values must be str, int, float, or bool."""
    def join_list(lst):
        return ", ".join(str(v) for v in lst) if lst else ""

    def join_investigators(investigators):
        if not investigators:
            return ""
        parts = []
        for inv in investigators:
            name = inv.get("name", "")
            email = inv.get("email", "")
            if name and email:
                parts.append(f"{name} ({email})")
            elif name:
                parts.append(name)
        return "; ".join(parts)

    return {
        "id": dataset.get("id", ""),
        "name": dataset.get("name", ""),
        "description": (dataset.get("description", "") or "")[:2000],
        "url": dataset.get("url", ""),
        "acronym": dataset.get("acronym", ""),
        "created_date": dataset.get("createdDate", ""),
        "last_updated_date": dataset.get("lastUpdatedDate", ""),
        "diseases": join_list(dataset.get("datasetDiseases")),
        "study_types": join_list(dataset.get("studyTypes")),
        "data_types": join_list(dataset.get("datasetTypes")),
        "biomarkers": join_list(dataset.get("bioMarkers")),
        "keywords": join_list(dataset.get("keywords")),
        "institution": dataset.get("institution", ""),
        "countries": join_list(dataset.get("countries")),
        "publisher_name": dataset.get("publisherName", ""),
        "publisher_url": dataset.get("publisherUrl", ""),
        "access_level": dataset.get("accessLevel", ""),
        "data_on_humans": dataset.get("dataOnHumans", False),
        "number_of_subjects": dataset.get("numberOfSubjects", 0),
        "number_of_samples": dataset.get("numberOfSamples", 0),
        "sample_types": join_list(dataset.get("typeOfSampleFromWhichDataWereDerived")),
        "dataset_version": dataset.get("datasetVersion", ""),
        "contacts": join_investigators(dataset.get("primaryInvestigators")),
        "request_access_url": dataset.get("requestAccessUrl", ""),
        "learn_more_url": dataset.get("learnMoreOrAskAQuestion", ""),
        "catalogue_name": dataset.get("catalogueName", ""),
    }


def build_index():
    print(f"Loading datasets from {DATASETS_PATH}")
    datasets = load_datasets()
    print(f"Loaded {len(datasets)} datasets")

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
    skipped = 0

    for i, dataset in enumerate(datasets):
        dataset_id = dataset.get("id", f"unknown_{i}")
        text = build_searchable_text(dataset)

        if not text.strip():
            print(f"  [{i+1}] SKIP (no text): {dataset_id}")
            skipped += 1
            continue

        metadata = build_metadata(dataset)
        all_ids.append(dataset_id)
        all_documents.append(text)
        all_metadatas.append(metadata)

    print(f"\nIndexing {len(all_ids)} datasets (skipped {skipped})...")
    start_time = time.time()

    batch_size = 100
    for batch_start in range(0, len(all_ids), batch_size):
        batch_end = batch_start + batch_size
        collection.add(
            ids=all_ids[batch_start:batch_end],
            documents=all_documents[batch_start:batch_end],
            metadatas=all_metadatas[batch_start:batch_end],
        )
        print(f"  Added batch {batch_start // batch_size + 1} ({min(batch_size, len(all_ids) - batch_start)} datasets)")

    elapsed = time.time() - start_time
    print(f"\nDone! Indexed {len(all_ids)} datasets in {elapsed:.1f}s")
    print(f"ChromaDB collection: {COLLECTION_NAME}")
    print(f"Stored at: {CHROMA_DIR}")


if __name__ == "__main__":
    build_index()
