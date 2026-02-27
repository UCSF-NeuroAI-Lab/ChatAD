#!/usr/bin/env python3
"""
ADDI Catalogue Crawler
Fetches all datasets from the Alzheimer's Disease Data Initiative (ADDI) catalogue
via their internal REST API.

Usage:
    # Set your auth token (copy a fresh Bearer token from the browser Network tab)
    export ADDI_AUTH_TOKEN="eyJhbGci..."

    # Run the crawler
    python crawlers/addi.py
"""

import os
import sys
import json
import time
import argparse
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

import requests
from dotenv import load_dotenv

load_dotenv()

API_BASE = "https://discover.alzheimersdata.org/dsds/api/v1/entities/datasets"
CATALOGUE_URL = "https://discover.alzheimersdata.org/catalogue/datasets"
PAGE_SIZE = 100

COSMOSDB_INTERNAL_FIELDS = {"_etag", "_rid", "_self", "_attachments", "_ts"}


def get_auth_token() -> str:
    token = os.getenv("ADDI_AUTH_TOKEN")
    if not token:
        print("ERROR: ADDI_AUTH_TOKEN environment variable not set.")
        print("To get a token:")
        print("  1. Log in to https://discover.alzheimersdata.org/catalogue/datasets/")
        print("  2. Open DevTools > Network > find the 'datasets' POST request")
        print("  3. Copy the Authorization Bearer token from Request Headers")
        print("  4. export ADDI_AUTH_TOKEN='your_token_here'")
        sys.exit(1)
    return token


def fetch_datasets_page(token: str, page: int, page_size: int = PAGE_SIZE) -> Dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "*/*",
        "Origin": "https://discover.alzheimersdata.org",
        "Referer": "https://discover.alzheimersdata.org/catalogue",
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/145.0.0.0 Safari/537.36",
        "sec-ch-ua": '"Not:A-Brand";v="99", "Google Chrome";v="145", "Chromium";v="145"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"macOS"',
        "sec-fetch-dest": "empty",
        "sec-fetch-mode": "cors",
        "sec-fetch-site": "same-origin",
    }
    params = {
        "page": page,
        "pageSize": page_size,
        "sortBy": "name",
        "order": "desc",
        "keywordSearch": "",
        "showPending": "false",
    }

    response = requests.post(API_BASE, headers=headers, params=params, json=[], timeout=60)
    if not response.ok:
        print(f"  HTTP {response.status_code}: {response.text[:500]}")
    response.raise_for_status()
    return response.json()


def clean_dataset(dataset: Dict[str, Any]) -> Dict[str, Any]:
    """Remove CosmosDB internal fields and add computed URL."""
    cleaned = {k: v for k, v in dataset.items() if k not in COSMOSDB_INTERNAL_FIELDS}
    cleaned["url"] = f"{CATALOGUE_URL}/{cleaned['id']}"
    return cleaned


def fetch_all_datasets(token: str) -> List[Dict[str, Any]]:
    print(f"Fetching page 1 (pageSize={PAGE_SIZE})...")
    first_page = fetch_datasets_page(token, page=1)
    total_pages = first_page.get("numberOfPages", 1)
    all_datasets = first_page.get("paginatedEntities", [])
    print(f"  Got {len(all_datasets)} datasets, {total_pages} total pages")

    for page in range(2, total_pages + 1):
        print(f"Fetching page {page}/{total_pages}...")
        try:
            result = fetch_datasets_page(token, page=page)
            entities = result.get("paginatedEntities", [])
            all_datasets.extend(entities)
            print(f"  Got {len(entities)} datasets (total so far: {len(all_datasets)})")
            time.sleep(0.5)
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 401:
                print(f"ERROR: Token expired on page {page}. Got {len(all_datasets)} datasets before expiry.")
                print("Get a fresh token and re-run.")
                break
            raise

    cleaned = [clean_dataset(d) for d in all_datasets]
    return cleaned


def save_results(datasets: List[Dict[str, Any]], output_path: str = "data/addi_datasets.json"):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    result = {
        "metadata": {
            "source": API_BASE,
            "catalogue_url": CATALOGUE_URL,
            "crawled_at": datetime.now(timezone.utc).isoformat(),
            "total_datasets": len(datasets),
        },
        "datasets": datasets,
    }

    with open(output_path, "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print(f"Saved {len(datasets)} datasets to {output_path}")


def print_summary(datasets: List[Dict[str, Any]]):
    diseases = {}
    study_types = {}
    access_levels = {}
    human_count = 0
    total_subjects = 0

    for d in datasets:
        for disease in d.get("datasetDiseases", []):
            diseases[disease] = diseases.get(disease, 0) + 1
        for st in d.get("studyTypes", []):
            study_types[st] = study_types.get(st, 0) + 1
        al = d.get("accessLevel", "Unknown")
        access_levels[al] = access_levels.get(al, 0) + 1
        if d.get("dataOnHumans"):
            human_count += 1
        total_subjects += d.get("numberOfSubjects", 0)

    print(f"\n{'=' * 60}")
    print(f"ADDI CATALOGUE CRAWL COMPLETE")
    print(f"{'=' * 60}")
    print(f"Total datasets:         {len(datasets)}")
    print(f"Human research:         {human_count}")
    print(f"Total subjects:         {total_subjects:,}")
    print(f"\nTop diseases:")
    for disease, count in sorted(diseases.items(), key=lambda x: -x[1])[:10]:
        print(f"  {disease}: {count}")
    print(f"\nStudy types:")
    for st, count in sorted(study_types.items(), key=lambda x: -x[1]):
        print(f"  {st}: {count}")
    print(f"\nAccess levels:")
    for al, count in sorted(access_levels.items(), key=lambda x: -x[1]):
        print(f"  {al}: {count}")


def main():
    parser = argparse.ArgumentParser(description="Crawl ADDI dataset catalogue")
    parser.add_argument("--token", help="Bearer token (overrides ADDI_AUTH_TOKEN env var)")
    parser.add_argument("--output", default="data/addi_datasets.json", help="Output JSON path")
    parser.add_argument("--page-size", type=int, default=PAGE_SIZE, help="Datasets per page")
    args = parser.parse_args()

    token = args.token or get_auth_token()

    print(f"ADDI Catalogue Crawler")
    print(f"API: {API_BASE}")
    print(f"Page size: {args.page_size}")
    print()

    datasets = fetch_all_datasets(token)
    if not datasets:
        print("No datasets retrieved.")
        return

    save_results(datasets, args.output)
    print_summary(datasets)


if __name__ == "__main__":
    main()
